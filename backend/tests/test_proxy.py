import asyncio
import statistics
import time

import pytest
from app.security import COOKIE
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus


def ws(portal, client, user, path="api/websockets", **kw):
    headers = {"Cookie": f"{COOKIE}={client.cookies.get(COOKIE)}; other=1"} if client else {}
    kw.setdefault("origin", portal.url)
    return connect(
        f"ws://127.0.0.1:{portal.port}/play/{user}/{path}",
        additional_headers=headers, max_size=None, proxy=None, **kw,
    )


async def test_http_passthrough(portal, selkies):
    c = await portal.player("ana")
    assert (await c.get("/play/ana/")).status_code == 404  # nothing running
    await portal.play(c, "ana")
    r = await c.get("/play/ana/a%20b/x.js?v=1&w=%2F", headers={"cookie": f"{COOKIE}={c.cookies[COOKIE]}; other=1"})
    assert r.status_code == 200 and r.text == "stream page /play/ana/a%20b/x.js?v=1&w=%2F"
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'" and "x-frame-options" not in r.headers
    assert r.headers.get_list("set-cookie") == ["a=1; Path=/", "b=2; Path=/"]
    assert selkies.requests[-1].headers["Cookie"] == "other=1"
    assert (await c.get("/play/ana/gone")).status_code == 404


async def test_only_your_own_stream(portal):
    ana, bob, admin = await portal.player("ana"), await portal.player("bob"), await portal.login()
    await portal.play(ana, "ana")
    assert (await ana.get("/play/ana/")).status_code == 200
    assert (await bob.get("/play/ana/")).status_code == 403
    assert (await admin.get("/play/ana/")).status_code == 403
    assert (await portal.client().get("/play/ana/")).status_code == 401
    assert (await bob.get("/play/bob/%2e%2e/ana/")).status_code in (400, 403, 404)
    for client, origin in ((bob, portal.url), (admin, portal.url), (None, portal.url), (ana, "https://evil.example"), (ana, None)):
        with pytest.raises(InvalidStatus) as e:
            async with ws(portal, client, "ana", origin=origin):
                pass
        assert e.value.response.status_code == 403


async def test_websocket_relay(portal, selkies):
    c = await portal.player("ana")
    await portal.play(c, "ana")
    session = portal.sessions.sessions["ana"]
    async with ws(portal, c, "ana", "api/websockets?role=x", subprotocols=["selkies"]) as s:
        assert s.subprotocol == "selkies"
        assert not s.response.headers.get("Sec-WebSocket-Extensions")
        request = selkies.requests[-1]
        assert request.path == "/play/ana/api/websockets?role=x"
        assert request.headers["Origin"] == portal.url and request.headers["Cookie"] == "other=1"
        assert len(session.streams) == 1
        for message in (b"\x00\xff" * 50, "text é", b"", "", b"z" * 5_000_000):
            await s.send(message)
            assert await s.recv() == message
        await s.send("send 20000000")
        assert len(await s.recv()) == 20_000_000
    await portal.until(lambda: not session.streams and not selkies.sockets)
    assert session.idle_seconds < 5


async def test_close_code_reaches_the_browser(portal):
    c = await portal.player("ana")
    await portal.play(c, "ana")
    async with ws(portal, c, "ana") as s:
        await s.send("close-4001")
        with pytest.raises(ConnectionClosed) as e:
            await s.recv()
        assert e.value.rcvd.code == 4001


async def test_vanished_browser_is_noticed(portal, selkies):
    c = await portal.player("ana")
    await portal.play(c, "ana")
    s = await ws(portal, c, "ana")
    s.transport.abort()
    await portal.until(lambda: not portal.sessions.sessions["ana"].streams and not selkies.sockets)


async def test_logout_cuts_only_that_device(portal):
    a = await portal.player("ana")
    b = await portal.login("ana")
    await portal.play(a, "ana")
    async with ws(portal, a, "ana") as sa, ws(portal, b, "ana") as sb:
        await a.post("/api/auth/logout")
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(sa.recv(), 3)
        await sb.send("still here")
        assert await sb.recv() == "still here"


async def test_latency(portal, selkies):
    """Round trip of a typical video frame, through the portal and straight to the server."""
    c = await portal.player("ana")
    await portal.play(c, "ana")

    async def measure(socket):
        frame, times = b"v" * 40_000, []
        for _ in range(300):
            t = time.perf_counter()
            await socket.send(frame)
            await socket.recv()
            times.append((time.perf_counter() - t) * 1000)
        return statistics.median(times), sorted(times)[-4]

    async with connect(f"ws://127.0.0.1:{selkies.port}/x", compression=None, proxy=None) as s:
        direct = await measure(s)
    async with ws(portal, c, "ana") as s:
        proxied = await measure(s)
    print(f"\nround trip ms (median, p99): direct {direct[0]:.2f}, {direct[1]:.2f}; portal {proxied[0]:.2f}, {proxied[1]:.2f}")
    assert proxied[0] - direct[0] < 5
