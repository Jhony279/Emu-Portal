"""Players, spectators and how they swap."""

import asyncio
import json

import pytest
from app.proxy import _may_send
from test_new_consoles import env_of, games, play  # noqa: F401
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed


@pytest.fixture
async def room(portal, settings, games):  # noqa: F811
    """ana's N64 with bob as player 2 and cat watching."""
    people = {n: await portal.player(n) for n in ("ana", "bob", "cat", "dan")}
    await play(portal, people["ana"], "ana", 21)
    await play(portal, people["bob"], "bob", 21, "ana")
    assert (await watch(portal, people["cat"], "cat", "ana")).status_code == 204
    return people


async def watch(portal, client, name, player):
    r = await client.post("/api/sessions/watch", json={"player": player})
    if r.status_code == 204:
        await portal.until(lambda: name in portal.sessions.sessions and portal.sessions.sessions[name].status == "running")
    return r


def stream(portal, client, name):
    cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
    url = f"ws://127.0.0.1:{portal.port}/play/{name}/api/websockets?role=controller&slot=1"
    return connect(url, origin=portal.url, additional_headers={"Cookie": cookie}, proxy=None)


async def views(client):
    return {s["slug"]: s for s in (await client.get("/api/sessions")).json()["sessions"]}


def seats(portal):
    return {n: s.slot for n, s in portal.sessions.sessions.items()}


async def test_spectators_take_no_place(portal, docker, settings, room):
    file = settings.users_dir / "ana/n64/.emu-portal/controllers"
    assert seats(portal) == {"ana": 1, "bob": 2, "cat": 0}
    assert file.read_text().split() == ["1", "0", "0", "0"] and set(docker.containers) == {"emu-portal-user-ana"}
    seen = await views(room["dan"])
    assert seen["cat"]["spectator"] and seen["cat"]["host"] == "ana" and seen["cat"]["party"] == seen["ana"]["party"]
    assert seen["ana"]["seats"] == 4 and seen["bob"]["seats"] is None and not seen["bob"]["spectator"]
    # It is not a game they played.
    assert [g["my_plays"] for g in (await room["cat"].get("/api/games")).json()["games"] if g["id"] == 21] == [0]
    # Watching someone on the same console is the same, and the host cannot watch themselves.
    assert (await room["cat"].post("/api/sessions/watch", json={"player": "bob"})).status_code == 204
    for who, player in (("ana", "bob"), ("ana", "ana"), ("bob", "ana"), ("dan", "nobody")):
        assert (await room[who].post("/api/sessions/watch", json={"player": player})).status_code == 409, who
    # Nobody plays any more: a spectator does not keep the console running.
    for name in ("ana", "bob"):
        portal.sessions.sessions[name].last_active -= 10**6
    await portal.sessions.close_inactive()
    assert not portal.sessions.sessions and portal.sessions.errors["cat"] == "ana has ended the game."


async def test_input_is_only_taken_from_players(portal, room, selkies):
    async with stream(portal, room["cat"], "cat") as cat, stream(portal, room["bob"], "bob") as bob:
        paths = {r.path for r in selkies.requests}
        assert {"/play/ana/api/websockets?role=viewer", "/play/ana/api/websockets?role=viewer&slot=2"} <= paths
        for ws, own in ((cat, []), (bob, ["js,b,1,0,1"])):
            for message in ("js,b,0,0,1", "js,b,1,0,1", "js,b,2,0,1", "js,b", "js", "kd,65", "m,1,1,1,0", "cmd,ls", "co,end,x", "SETTINGS,{}"):
                await ws.send(message)
            got = [await asyncio.wait_for(ws.recv(), 5)]
            while got[-1] != "SETTINGS,{}":
                got.append(await asyncio.wait_for(ws.recv(), 5))
            assert got[:-1] == own
        assert (await views(room["ana"]))["cat"]["connected"]
        # The page is told its controller, whatever its address says.
        for ws, slot in ((cat, None), (bob, 2)):
            await ws.send("MODE websockets")
            assert await ws.recv() == "MODE websockets"
            told = [json.loads((await ws.recv()).removeprefix("ROLE_UPDATE,")) for _ in range(2)]
            assert told == [{"role": "viewer", "slot": None}, {"role": "viewer", "slot": slot}]
    assert not _may_send("js,b,0", 0) and not _may_send("js ,b,1,0", 0) and _may_send("js,a,3,0,1", 4)


async def test_taking_and_leaving_a_controller(portal, room, docker, settings):
    file = settings.users_dir / "ana/n64/.emu-portal/controllers"
    creates = len(docker.creates)
    host = portal.sessions.sessions["ana"]
    async with stream(portal, room["ana"], "ana") as ana, stream(portal, room["cat"], "cat") as cat:
        assert (await room["cat"].post("/api/sessions/seat", json={"play": True})).status_code == 204
        assert seats(portal) == {"ana": 1, "bob": 2, "cat": 3} and file.read_text().split()[:3] == ["1", "1", "0"]
        with pytest.raises(ConnectionClosed) as closed:
            await asyncio.wait_for(cat.recv(), 5)
        assert closed.value.rcvd.code == 1012
        await ana.send("still here")  # the host's stream and game go on
        assert await ana.recv() == "still here"
    async with stream(portal, room["cat"], "cat") as cat:
        await cat.send("js,b,2,0,1")
        assert await cat.recv() == "js,b,2,0,1"
    assert (await room["bob"].post("/api/sessions/seat", json={"play": False})).status_code == 204
    assert seats(portal) == {"ana": 1, "bob": 0, "cat": 3} and file.read_text().split()[:3] == ["0", "1", "0"]
    assert (await room["ana"].post("/api/sessions/seat", json={"play": False})).status_code == 409  # it is their console
    assert portal.sessions.sessions["ana"] is host and len(docker.creates) == creates


async def test_swapping(portal, room):
    host = portal.sessions.sessions["ana"]
    host.options = type(host.options)(players=2)
    cat, bob, dan = room["cat"], room["bob"], room["dan"]
    assert "Ask" in (await cat.post("/api/sessions/seat", json={"play": True})).json()["detail"]
    assert "full" in (await play(portal, dan, "dan", 21, "ana")).json()["detail"]
    assert (await watch(portal, dan, "dan", "bob")).status_code == 204
    for player in ("ana", "dan", "nobody"):  # the host's controller stays with the host
        assert (await cat.post("/api/sessions/swap", json={"player": player})).status_code == 409, player
    assert (await bob.post("/api/sessions/swap", json={"player": "bob"})).status_code == 409

    async def ask(client, player):
        assert (await client.post("/api/sessions/swap", json={"player": player})).status_code == 204

    async def answer(client, player, accept):
        return (await client.post("/api/sessions/swap/answer", json={"player": player, "accept": accept})).status_code

    await ask(cat, "bob")
    assert (await views(bob))["cat"]["wants"] == "bob"
    assert await answer(dan, "cat", True) == 409  # only the one who was asked
    assert await answer(bob, "cat", False) == 204 and (await views(bob))["cat"]["wants"] is None
    assert await answer(bob, "cat", True) == 409
    await ask(cat, "bob")
    await ask(cat, None)
    assert await answer(bob, "cat", True) == 409
    await ask(cat, "bob")
    await ask(dan, "bob")
    assert sorted(await asyncio.gather(answer(bob, "cat", True), answer(bob, "dan", True))) == [204, 409]
    playing = [n for n, slot in seats(portal).items() if slot == 2]
    assert len(playing) == 1 and playing != ["bob"] and seats(portal)["bob"] == 0
    # A question ends with the controller it was about.
    assert all(s["wants"] is None for s in (await views(bob)).values())


async def test_watching_someone_with_their_own_console(portal, docker, room, selkies):
    """GBA and DS: spectators open that player's stream, and need a console to play."""
    ana, bob, cat, dan = room.values()
    await play(portal, ana, "ana", 23)
    assert "cat" not in portal.sessions.sessions
    assert env_of(docker.creates[-1])["SELKIES_ENABLE_SHARED"] == "true"
    await play(portal, bob, "bob", 24, "ana")
    assert (await watch(portal, cat, "cat", "bob")).status_code == 204
    s = portal.sessions.sessions["cat"]
    assert (s.stream_slug, s.slot, s.keeps_save, s.save) == ("bob", 0, False, None)
    assert (await cat.get("/play/cat/x.js")).text == "stream page /play/bob/x.js"
    assert (await cat.post("/api/sessions/seat", json={"play": True})).status_code == 409
    assert (await cat.post("/api/sessions/party", json={"join": None})).status_code == 409
    # From watching to playing.
    assert (await play(portal, cat, "cat", 24, "bob")).status_code == 202
    assert not portal.sessions.sessions["cat"].spectator and portal.sessions.sessions["cat"].host == "ana"
    # And back, which ends their own console.
    assert (await watch(portal, cat, "cat", "ana")).status_code == 204
    assert "emu-portal-user-cat" not in docker.containers


async def test_lan_parties_do_not_count_spectators(portal, settings, games):  # noqa: F811
    from app.lan import LanLink

    ana, bob, cat = [await portal.player(n) for n in ("ana", "bob", "cat")]
    await play(portal, ana, "ana", 26)
    await play(portal, bob, "bob", 26)
    await watch(portal, cat, "cat", "ana")
    manager = portal.sessions
    await LanLink(manager).step()
    assert manager.sessions["ana"].link is None and manager.sessions["cat"].link is None
    assert (await ana.post("/api/sessions/party", json={"join": "bob"})).status_code == 204
    assert len({s.party for s in manager.sessions.values()}) == 1  # cat has moved along
    assert set(manager.party_hosts().values()) == {"bob"}
    assert (await ana.post("/api/sessions/stop")).status_code == 204
    assert set(manager.sessions) == {"bob"}


async def test_limit_of_spectators(portal, room, monkeypatch):
    monkeypatch.setattr("app.sessions.MAX_SPECTATORS", 1)
    assert "watching" in (await room["dan"].post("/api/sessions/watch", json={"player": "ana"})).json()["detail"]
