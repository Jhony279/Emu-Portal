import asyncio
import contextlib
import json

import pytest
from app.routes import chat as chat_module
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus


def dial(portal, client, origin=None):
    token = client.cookies["ds_portal_session"]
    return connect(
        f"ws://127.0.0.1:{portal.port}/api/chat",
        origin=origin or portal.url,
        additional_headers={"cookie": f"ds_portal_session={token}"},
        proxy=None,
    )


class Player:
    """A browser's view of the chat."""

    def __init__(self, ws):
        self.ws, self.texts, self.available, self.errors, self.last = ws, {}, {}, [], None

    async def read(self):
        with contextlib.suppress(ConnectionClosed):
            async for raw in self.ws:
                data = json.loads(raw)
                if "history" in data:
                    self.texts[data["channel"]] = [m["text"] for m in data["history"]]
                    self.available[data["channel"]] = data["available"]
                elif "message" in data:
                    self.last = data["message"]
                    self.texts[self.last["channel"]].append(self.last["text"])
                else:
                    self.errors.append(data["error"])

    async def say(self, channel, text):
        await self.ws.send(json.dumps({"channel": channel, "text": text}))


@contextlib.asynccontextmanager
async def players(portal, *clients):
    async with contextlib.AsyncExitStack() as stack:
        people = [Player(await stack.enter_async_context(dial(portal, c))) for c in clients]
        tasks = [asyncio.create_task(p.read()) for p in people]
        await portal.until(lambda: all(len(p.texts) == 3 for p in people))
        try:
            yield people
        finally:
            for t in tasks:
                t.cancel()


def cartridge(path, code, body=b""):
    path.write_bytes(bytes(12) + code + bytes(16) + body)


async def test_channels(portal, settings, docker):
    settings.max_concurrent_containers = 5
    cartridge(settings.roms_dir / "kart.nds", b"AMCE")
    cartridge(settings.roms_dir / "mario.nds", b"AMCP", b"another version")  # game 2, same title
    names = ("ann", "ben", "cat")
    clients = [await portal.player(n) for n in names]
    dan = await portal.player("dan")
    async with players(portal, *clients, dan) as (ann, ben, cat, idle):
        assert idle.available == {"global": True, "game": False, "party": False}
        await portal.play(clients[0], "ann", 1)
        r = await clients[1].post("/api/sessions/play", json={"game_id": 1, "join": "ann"})
        assert r.status_code == 202
        await portal.play(clients[2], "cat", 2)
        everyone = [ann, ben, cat]
        await portal.until(lambda: all(p.available["party"] for p in everyone))

        await ann.say("global", "hello all")
        await portal.until(lambda: all(p.texts["global"] == ["hello all"] for p in (*everyone, idle)))
        await cat.say("game", "same game")
        await portal.until(lambda: all(p.texts["game"] == ["same game"] for p in everyone))
        await ben.say("party", "secret")
        await portal.until(lambda: ann.texts["party"] == ben.texts["party"] == ["secret"])
        assert (ann.last["username"], ann.last["game"]) == ("ben", "Mario Kart DS")
        await idle.say("game", "x")
        await idle.say("party", "x")
        await portal.until(lambda: len(idle.errors) == 2)
        assert cat.texts["party"] == [] and idle.texts["game"] == idle.texts["party"] == []

        # Joining a party shows it and moves later messages; leaving hides it again.
        join = lambda c, who: c.post("/api/sessions/party", json={"join": who})  # noqa: E731
        assert (await join(clients[2], "ann")).status_code == 204
        await portal.until(lambda: cat.texts["party"] == ["secret"])
        view = {s["slug"]: s for s in (await dan.get("/api/sessions")).json()["sessions"]}
        assert view["ann"]["party"] == view["cat"]["party"] and [s for s in view if view[s]["is_host"]] == ["ann"]
        assert (await join(clients[1], None)).status_code == 204
        await portal.until(lambda: ben.texts["party"] == [])
        await cat.say("party", "without ben")
        await portal.until(lambda: ann.texts["party"] == ["secret", "without ben"])
        assert ben.texts["party"] == []

        # Stopping closes both rooms, and an empty party's messages are gone.
        await clients[2].post("/api/sessions/stop")
        await clients[0].post("/api/sessions/stop")
        await portal.until(lambda: not ann.available["party"] and ann.texts["party"] == ann.texts["game"] == [])
        assert not [room for room in portal.app.state.chat.history if room.startswith("party")]
        assert (await join(clients[0], "ben")).status_code == 409  # no game running


async def test_party_rules(portal, settings):
    settings.max_concurrent_containers = 5
    ann, ben = await portal.player("ann"), await portal.player("ben")
    await portal.play(ann, "ann", 1)
    sessions = portal.sessions.sessions
    # Another game: starts normally, in its own party.
    await ben.post("/api/sessions/play", json={"game_id": 2, "join": "ann"})
    await portal.until(lambda: sessions["ben"].status == "running")
    assert sessions["ben"].party != sessions["ann"].party
    assert (await ben.post("/api/sessions/party", json={"join": "ann"})).status_code == 409
    assert (await ben.post("/api/sessions/party", json={"join": "nobody"})).status_code == 409
    # Already in the same game: joining does not restart it.
    await portal.play(ben, "ben", 1)
    await portal.until(lambda: sessions["ben"].status == "running" and sessions["ben"].game_id == 1)
    before = sessions["ben"]
    await ben.post("/api/sessions/play", json={"game_id": 1, "join": "ann"})
    assert sessions["ben"] is before and before.status == "running" and before.party == sessions["ann"].party
    assert (await portal.client().post("/api/sessions/party", json={"join": None})).status_code == 401


async def test_messages_are_cleaned(portal):
    c = await portal.login()
    async with players(portal, c) as (p,):
        await p.say("global", "  Rainbow\nRoad\x00 next? ")
        await p.say("global", "   ")
        await p.say("global", "x" * 5000)
        for bad in ("not json", "[]", '{"channel":"admins","text":"x"}', '{"channel":["party"],"text":"x"}', '{"channel":"global","text":5}'):
            await p.ws.send(bad)
        await p.say("global", "end")
        await portal.until(lambda: p.texts["global"][-1:] == ["end"])
        assert p.texts["global"] == ["Rainbow Road next?", "x" * 300, "end"]
    async with players(portal, c) as (late,):
        assert len(late.texts["global"]) == 3


async def test_chat_limits(portal):
    c = await portal.login()
    async with players(portal, c) as (p,):
        for i in range(chat_module.BURST + 1):
            await p.say("global", str(i))
        await portal.until(lambda: p.errors)
        assert len(p.texts["global"]) == chat_module.BURST


async def test_chat_access(portal, monkeypatch):
    monkeypatch.setattr(chat_module, "CHECK_INTERVAL", 0.1)
    c = await portal.login()
    with pytest.raises(InvalidStatus):
        async with dial(portal, c, origin="https://evil.example"):
            pass
    with pytest.raises(InvalidStatus):
        async with connect(f"ws://127.0.0.1:{portal.port}/api/chat", origin=portal.url, proxy=None):
            pass
    async with dial(portal, c) as ws:
        await c.post("/api/auth/logout")
        with pytest.raises(ConnectionClosed):
            while True:
                await ws.recv()
    await portal.until(lambda: not portal.app.state.chat.clients)
