"""Chat in three channels. Kept in memory only, and gone after a restart.

global  everyone who is signed in
game    everyone playing the same game, whatever its version
party   the players who joined each other through the portal
"""

import asyncio
import json
import time
from collections import deque
from dataclasses import dataclass, field

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..models import User, utcnow
from ..security import COOKIE, same_origin, user_for_token
from ..sessions import SessionManager

router = APIRouter(prefix="/api", tags=["chat"])

CHANNELS = ("global", "game", "party")
HISTORY = 50
MAX_TEXT = 300
BURST, WINDOW = 8, 10.0  # messages per user, seconds
CHECK_INTERVAL = 15  # how often an idle connection is checked for a sign-out


@dataclass(eq=False)
class Client:
    slug: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=100))
    rooms: dict[str, str | None] = field(default_factory=dict)  # by channel


class Chat:
    def __init__(self, sessions: SessionManager) -> None:
        self.sessions = sessions
        self.history: dict[str, deque[dict]] = {}  # by room
        self.clients: set[Client] = set()
        self._recent: dict[str, deque[float]] = {}
        self._id = 0

    def rooms(self, slug: str) -> dict[str, str | None]:
        session = self.sessions.sessions.get(slug)
        return {
            "global": "global",
            "game": f"game:{session.title}" if session else None,
            "party": f"party:{session.party}" if session else None,
        }

    def speakers(self) -> set[str]:
        """Everyone with a message that all can read."""
        return {m["slug"] for m in self.history.get("global", ())}

    def allowed(self, slug: str) -> bool:
        now = time.monotonic()
        recent = self._recent.setdefault(slug, deque(maxlen=BURST))
        if len(recent) == BURST and now - recent[0] < WINDOW:
            return False
        recent.append(now)
        return True

    def _put(self, client: Client, item: dict) -> None:
        try:
            client.queue.put_nowait(item)
        except asyncio.QueueFull:
            self.clients.discard(client)  # its sender notices and closes

    def refresh(self) -> None:
        """Follow players who started, stopped or joined something since the last call."""
        live = {room for slug in self.sessions.sessions for room in self.rooms(slug).values()} | {"global"}
        for room in self.history.keys() - live:
            del self.history[room]  # everyone left
        for client in list(self.clients):
            rooms = self.rooms(client.slug)
            for channel, room in rooms.items():
                if channel not in client.rooms or client.rooms[channel] != room:
                    messages = list(self.history.get(room, ())) if room else []
                    self._put(client, {"channel": channel, "available": room is not None, "history": messages})
            client.rooms = rooms

    def post(self, user: User, channel: str, text: str) -> bool:
        """False if the user has no such room right now."""
        self.refresh()
        room = self.rooms(user.storage_slug)[channel]
        if room is None:
            return False
        session = self.sessions.sessions.get(user.storage_slug)
        self._id += 1
        message = {
            "id": self._id,
            "channel": channel,
            "slug": user.storage_slug,
            "username": user.username,
            "game": session.game_name if session else "",
            "text": text,
            "at": utcnow().isoformat(),
        }
        self.history.setdefault(room, deque(maxlen=HISTORY)).append(message)
        for client in list(self.clients):
            if client.rooms.get(channel) == room:
                self._put(client, {"message": message})
        return True


def clean(raw: str) -> str:
    """One line of printable text."""
    return "".join(c for c in " ".join(raw.split()) if c.isprintable())[:MAX_TEXT].strip()


def parse(raw: str) -> tuple[str, str] | None:
    try:
        data = json.loads(raw)
        channel, text = data["channel"], data["text"]
    except (ValueError, KeyError, TypeError):
        return None
    return (channel, clean(text)) if channel in CHANNELS and isinstance(text, str) else None


@router.websocket("/chat")
async def chat(ws: WebSocket):
    state = ws.app.state
    room: Chat = state.chat
    token = ws.cookies.get(COOKIE)

    async def signed_in() -> User | None:
        async with state.db.session() as db:
            return await user_for_token(db, token)

    user = await signed_in()
    if user is None or not same_origin(ws, require=True):
        await ws.close(1008)
        return
    await ws.accept()
    client = Client(user.storage_slug)
    room.clients.add(client)
    room.refresh()

    async def send():
        while client in room.clients or not client.queue.empty():
            try:
                item = await asyncio.wait_for(client.queue.get(), CHECK_INTERVAL)
            except TimeoutError:
                item = None
            if await signed_in() is None:
                return
            if item is not None:
                await ws.send_text(json.dumps(item))

    async def receive():
        while True:
            raw = await ws.receive_text()
            user = await signed_in()
            if user is None:
                return
            parsed = parse(raw) if len(raw) < 10_000 else None
            if parsed is None or not parsed[1]:
                continue
            if not room.allowed(user.storage_slug):
                room._put(client, {"error": "Slow down a little. That message was not sent."})
            elif not room.post(user, *parsed):
                room._put(client, {"error": "You are not in a game, so that message was not sent."})

    async def follow():
        seen = -1
        while True:
            seen = await state.hub.wait(seen, 60)
            room.refresh()

    tasks = [asyncio.create_task(job()) for job in (send, receive, follow)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        room.clients.discard(client)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await ws.close(1008)
        except (RuntimeError, WebSocketDisconnect):
            pass  # the browser had already gone
