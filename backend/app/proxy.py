"""Authenticated relay between a browser and that user's own Selkies stream.

SUBFOLDER makes Selkies serve everything under /play/<slug>/, so paths go
through byte for byte. Media travels over one WebSocket as opaque frames: nothing
is parsed, compressed or queued here, and a slow side slows the other through
normal flow control, which Selkies uses to adapt its bitrate.

A friend on a shared console (N64), and every spectator, opens their own /play/<slug>/ like everyone else, and it is
answered by the host's container. There, they may only watch and hold their controller: they
get the page and one WebSocket whose role is set here, whatever the browser asks for. Input that does not
belong to their controller is dropped here as well as in Selkies.

With WebRTC, that WebSocket only carries the signaling, see rtc.py.
"""

import asyncio
import json
import logging
from collections.abc import Callable

import httpx
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from starlette.requests import HTTPConnection
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .rtc import SIGNALING, GuestSignaling, home_address, reveal
from .security import COOKIE, hash_token, same_origin, user_for_token
from .sessions import PlaySession, Stream

log = logging.getLogger("emu-portal.proxy")
router = APIRouter()

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
# Everything else under api/ can control the desktop or read its files.
GUEST_API = {"api/health", "api/status", "api/turn", *SIGNALING}
# Decided by the portal, which has to know it: SessionManager.fall_back.
PORTAL_API = {"api/switch"}
# What a guest never may send: keys, the pointer, touches, text, the clipboard and commands.
DESKTOP_INPUT = {
    "kd", "ku", "kh", "kr", "m", "m2", "pn", "sf", "sfe", "co", "cmd", "apps",
    "cw", "cb", "cws", "cbs", "cwd", "cbd", "cwe", "cbe", "cr", "REQUEST_CLIPBOARD",
}  # fmt: skip
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(10, read=None, write=60),
        limits=httpx.Limits(max_connections=None, max_keepalive_connections=20),
        follow_redirects=False,
        trust_env=False,
    )


def _target(conn: HTTPConnection) -> str:
    """The original path and query, still percent-encoded."""
    raw = conn.scope.get("raw_path") or conn.scope["path"].encode()
    query = conn.scope.get("query_string", b"")
    return raw.split(b"?", 1)[0].decode("latin-1") + (f"?{query.decode('latin-1')}" if query else "")


def _guest_target(conn: HTTPConnection, session: PlaySession) -> str:
    """The same path in the host's container."""
    raw, query = conn.scope.get("raw_path") or conn.scope["path"].encode(), conn.scope.get("query_string", b"")
    rest = raw.split(b"?", 1)[0].decode("latin-1").removeprefix(f"/play/{session.slug}")
    return f"/play/{session.stream_slug}{rest}" + (f"?{query.decode('latin-1')}" if query else "")


def _plain(path: str) -> str:
    return "/".join(part for part in path.split("/") if part)


def _forbidden(path: str) -> bool:
    path = _plain(path)
    return (path == "api" or path.startswith("api/")) and path not in GUEST_API


def _escapes(conn: HTTPConnection) -> bool:
    return any(part in (".", "..") for part in conn.scope["path"].split("/"))


def _cookies(conn: HTTPConnection) -> str:
    """The browser's cookies without the portal's own session."""
    pairs = (p.strip() for p in conn.headers.get("cookie", "").split(";"))
    return "; ".join(p for p in pairs if p and p.split("=", 1)[0].strip() != COOKIE)


def _forwarded(conn: HTTPConnection) -> dict[str, str]:
    return {
        "x-forwarded-for": conn.client.host if conn.client else "",
        "x-forwarded-host": conn.headers.get("host", ""),
        "x-forwarded-proto": "https" if conn.url.scheme in ("https", "wss") else "http",
    }


async def _relay_only(upstream: httpx.Response) -> Response:
    """The STUN and TURN servers for a player who chose the relay: their browser then tries nothing else."""
    try:
        config = json.loads(await upstream.aread())
        return JSONResponse(config | {"iceTransportPolicy": "relay"}, headers={"cache-control": "no-store"})
    except (httpx.HTTPError, ValueError, TypeError):
        return PlainTextResponse("The game is not responding", 502)
    finally:
        await upstream.aclose()


@router.api_route("/play/{slug}", methods=METHODS, include_in_schema=False)
@router.api_route("/play/{slug}/{path:path}", methods=METHODS, include_in_schema=False)
async def proxy_http(request: Request, slug: str, path: str = ""):
    state = request.app.state
    async with state.db.session() as db:
        user = await user_for_token(db, request.cookies.get(COOKIE))
    if user is None:
        return PlainTextResponse("Not signed in", 401)
    if user.storage_slug != slug:
        return PlainTextResponse("This stream belongs to another player", 403)
    if _escapes(request):
        return PlainTextResponse("Bad path", 400)
    if request.method not in ("GET", "HEAD") and not same_origin(request):
        return PlainTextResponse("Cross-site request refused", 403)
    session = state.sessions.sessions.get(slug)
    if session is None or session.status != "running":
        return PlainTextResponse("No game is running", 404)

    if _plain(path) in PORTAL_API:
        return PlainTextResponse("The portal does this", 403)
    target = _target(request)
    if session.shares:
        if request.method not in ("GET", "HEAD") or _forbidden(path):
            return PlainTextResponse("Only the host can do this", 403)
        target = _guest_target(request, session)

    skip = HOP_BY_HOP | {"host", "cookie", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto"}
    skip |= {h.strip().lower() for h in request.headers.get("connection", "").split(",")}
    headers = [(k, v) for k, v in request.headers.items() if k not in skip]
    headers += list(_forwarded(request).items())
    if cookies := _cookies(request):
        headers.append(("cookie", cookies))
    has_body = "content-length" in request.headers or "transfer-encoding" in request.headers

    client: httpx.AsyncClient = state.proxy_client
    upstream_request = client.build_request(
        request.method,
        f"http://{state.orchestrator.upstream(session.stream_slug)}{target}",
        headers=headers,
        content=request.stream() if has_body else None,
    )
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError as e:
        log.warning("%s: stream unreachable: %s", slug, type(e).__name__)
        return PlainTextResponse("The game is not responding", 502)

    if _plain(path) == "api/turn" and session.relay and upstream.status_code == 200:
        return await _relay_only(upstream)

    async def body():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()

    response = StreamingResponse(body(), status_code=upstream.status_code)
    drop = HOP_BY_HOP | {h.strip().lower() for h in upstream.headers.get("connection", "").split(",")}
    response.raw_headers = [(k.lower(), v) for k, v in upstream.headers.raw if k.lower().decode("latin-1") not in drop]
    # See SecurityHeaders: without this, the portal's page could not show the stream.
    response.headers["cross-origin-embedder-policy"] = "require-corp"
    response.headers["cross-origin-resource-policy"] = "same-origin"
    if session.shares and (location := response.headers.get("location")):
        response.headers["location"] = location.replace(f"/play/{session.stream_slug}/", f"/play/{slug}/")
    return response


def _close_code(code: int | None) -> int:
    """A code that may be sent in a close frame; 1005 and 1006 only describe one."""
    if code is None or code == 1005:
        return 1000
    if code in (1004, 1006, 1015) or not 1000 <= code < 5000:
        return 1011
    return code


def _may_send(message: str, slot: int) -> bool:
    """Whether a guest with this controller, or with none (0), may send it. A gamepad's messages are "js,KIND,INDEX,..."."""
    words = message.split(",", 3)
    if words[0].split(" ", 1)[0] in DESKTOP_INPUT:
        return False
    if words[0].strip() != "js":
        return True
    return slot > 0 and len(words) > 2 and words[2].strip() == str(slot - 1)


# What to pass on of a guest's message, if anything.
Filter = Callable[[str | bytes], str | bytes | None]


def _revealing(allow: Filter | None, address: str) -> Filter:
    def passed(data: str | bytes) -> str | bytes | None:
        data = allow(data) if allow else data
        return reveal(data, address) if isinstance(data, str) else data

    return passed


def _guest_filter(slot: int, signaling: bool) -> Filter:
    if signaling:
        allow = GuestSignaling(slot).allow
        return lambda data: allow(data) if isinstance(data, str) else None
    return lambda data: data if isinstance(data, bytes) or _may_send(data, slot) else None


async def _browser_to_game(ws: WebSocket, upstream: ClientConnection, stream: Stream, allow: Filter | None) -> int:
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return _close_code(message.get("code"))
        data = message["bytes"] if message.get("bytes") is not None else message["text"]
        if allow:
            data = None if stream.closed.is_set() else allow(data)
        if data is not None:
            await upstream.send(data)


async def _game_to_browser(ws: WebSocket, upstream: ClientConnection, stream: Stream, guest: bool) -> int:
    try:
        while True:
            data = await upstream.recv()
            if isinstance(data, str):
                await ws.send_text(data)
                if guest and data == "MODE websockets":
                    # Selkies' page takes its controller from the address it was opened with, which can
                    # be an old one by now. Without the first message, it would not listen to a gamepad
                    # again after having watched.
                    for slot in (None, stream.slot or None):
                        await ws.send_text("ROLE_UPDATE," + json.dumps({"role": "viewer", "slot": slot}))
            else:
                await ws.send_bytes(data)
    except ConnectionClosed as e:
        return _close_code(e.rcvd.code if e.rcvd else 1006)


@router.websocket("/play/{slug}/{path:path}")
async def proxy_ws(ws: WebSocket, slug: str, path: str):
    state = ws.app.state
    token = ws.cookies.get(COOKIE)
    async with state.db.session() as db:
        user = await user_for_token(db, token)
    # Closing before accepting answers the handshake with 403.
    if user is None or user.storage_slug != slug or not same_origin(ws, require=True) or _escapes(ws):
        await ws.close(1008)
        return
    opened = state.sessions.open_stream(slug, hash_token(token))
    if opened is None:
        await ws.close(1013)
        return

    session, stream = opened
    target, allow, guest = _target(ws), None, session.shares
    signaling = _plain(path) in SIGNALING
    if guest:
        allow = _guest_filter(stream.slot, signaling)
    if signaling and (address := home_address(ws.client.host if ws.client else None)):
        allow = _revealing(allow, address)
    if guest and signaling:
        target = f"/play/{session.stream_slug}/api/webrtc/signaling"
    elif guest:
        target = f"/play/{session.stream_slug}/api/websockets?role=viewer" + (f"&slot={stream.slot}" if stream.slot else "")
    try:
        await _relay(ws, session.stream_slug, target, stream, allow, guest)
    finally:
        state.sessions.close_stream(session, stream)


async def _relay(ws: WebSocket, slug: str, target: str, stream: Stream, allow: Filter | None, guest: bool) -> None:
    headers = _forwarded(ws)
    if cookies := _cookies(ws):
        headers["cookie"] = cookies
    try:
        upstream = await connect(
            f"ws://{ws.app.state.orchestrator.upstream(slug)}{target}",
            origin=ws.headers.get("origin"),
            subprotocols=ws.scope.get("subprotocols") or None,
            additional_headers=headers,
            user_agent_header=ws.headers.get("user-agent"),
            compression=None,
            max_size=None,
            ping_interval=None,  # the browser side is pinged by uvicorn; Selkies has its own checks
            close_timeout=2,
            proxy=None,
        )
    except (OSError, InvalidHandshake, TimeoutError) as e:
        log.warning("%s: stream refused the connection: %s", slug, type(e).__name__)
        await ws.close(1013)
        return

    code = 1011
    tasks: list[asyncio.Task] = []
    try:
        await ws.accept(subprotocol=upstream.subprotocol)
        tasks = [
            asyncio.create_task(_browser_to_game(ws, upstream, stream, allow)),
            asyncio.create_task(_game_to_browser(ws, upstream, stream, guest)),
            asyncio.create_task(stream.closed.wait()),
        ]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if tasks[2] in done:
            code = stream.code
        else:
            finished = next(t for t in tasks[:2] if t in done)
            if finished.exception() is None:
                code = finished.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await upstream.close(code)
        try:
            await ws.close(code)
        except (RuntimeError, WebSocketDisconnect):
            pass  # the browser had already gone
