"""WebRTC streams: who may do what is written into the signaling, and WebSockets take over when it fails."""

import asyncio
import json
import stat

import httpx
import pytest
from app.config import Settings
from app.rtc import GuestSignaling, home_address, reveal
from pydantic import ValidationError
from test_new_consoles import env_of, games, play  # noqa: F401
from test_rooms import room, seats, views, watch  # noqa: F401
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

LOGIN = {"turn_username": "emu", "turn_credential": "s3cret-turn"}
HELLO = {
    "client_type": "controller", "client_slot": 1, "client_strict_viewer": False, "client_token": "x", "server_token": "y",
    "display_id": "display2", "page_size": [10, 10], "client_tab_id": "tab", "fullcolor_codecs": ["h264"], "resume_key": "a" * 32,
}  # fmt: skip


@pytest.fixture
def settings(settings):
    settings.turn_url = "turn:turn.example.com:3478,turns:turn.example.com:443?transport=tcp"
    settings.turn_username, settings.turn_credential = LOGIN["turn_username"], LOGIN["turn_credential"]
    return settings


@pytest.fixture
def container(portal):
    """What the containers answer to the portal itself."""

    class Container:
        mode = "webrtc"
        broken = False
        switched = []

    def answer(request):
        if request.url.path.endswith("/api/switch"):
            Container.switched.append((request.url.path, json.loads(request.content)))
            if Container.broken:
                return httpx.Response(400)
            Container.mode = json.loads(request.content)["mode"]
        return httpx.Response(200, json={"current_mode": Container.mode})

    Container.switched = []
    portal.sessions._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return Container


@pytest.fixture
async def rtc_room(container, room):  # noqa: F811
    return room


def signaling(portal, client, name, path="api/webrtc/signaling/"):
    cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
    return connect(f"ws://127.0.0.1:{portal.port}/play/{name}/{path}", origin=portal.url, additional_headers={"Cookie": cookie}, proxy=None)


async def introduce(ws):
    await ws.send("HELLO client " + json.dumps(HELLO))
    kind, who, text = (await asyncio.wait_for(ws.recv(), 5)).split(" ", 2)
    assert (kind, who) == ("HELLO", "client")
    return json.loads(text)


def test_settings():
    def make(**values):
        return Settings(_env_file=None, **values)

    assert make().ice_servers == [] and make(stun_url="stun:a.example").ice_servers == []
    found = make(turn_url=" turn:a.example:3478?transport=udp , turns:a.example ", **LOGIN)
    assert found.ice_servers == [
        {"urls": ["stun:stun.l.google.com:19302"]},
        {"urls": ["turn:a.example:3478?transport=udp", "turns:a.example"], "username": "emu", "credential": "s3cret-turn"},
    ]
    assert make(turn_url="turn:[fd00::1]:3478", stun_url="off", **LOGIN).ice_servers[0]["urls"] == ["turn:[fd00::1]:3478"]
    for bad in ("a.example:3478", "http://a.example", "turn://a.example", "turn:a.example?transport=tls", "stun:a.example"):
        with pytest.raises(ValidationError) as error:
            make(turn_url=bad, **LOGIN)
        assert "s3cret" not in str(error.value)
    with pytest.raises(ValidationError) as error:
        make(turn_url="turn:a.example", turn_credential="s3cret-turn")
    assert "TURN_USERNAME" in str(error.value) and "s3cret" not in str(error.value)


def test_a_guest_cannot_choose_who_they_are():
    for slot in (0, 3):
        guest = GuestSignaling(slot)
        assert guest.allow("SESSION server") is None  # not before the introduction
        for bad in ("HELLO server {}", "HELLO client", "HELLO client []", "HELLO client {", "hello client {}"):
            assert guest.allow(bad) is None
        hello = json.loads(guest.allow("HELLO client " + json.dumps(HELLO)).removeprefix("HELLO client "))
        key = hello.pop("resume_key")
        assert key.isalnum() and len(key) == 32 and key != HELLO["resume_key"]
        assert hello == {
            "client_type": "viewer", "client_slot": slot or -1, "client_strict_viewer": slot == 0, "display_id": "primary",
            "client_tab_id": "tab", "fullcolor_codecs": ["h264"],
        }  # fmt: skip
        assert guest.allow("SESSION server") == "SESSION server"
        assert guest.allow('server-1 {"ice":{}}') == 'server-1 {"ice":{}}'
        for bad in ("HELLO client " + json.dumps(HELLO), "ROOM x", "SESSION client-2", "server-1 kd,65", "SESSION", ""):
            assert guest.allow(bad) is None, bad
    # The connection of one seat cannot be carried on from another.
    keys = {GuestSignaling(n).allow("HELLO client " + json.dumps(HELLO)) for n in (2, 2, 3)}
    assert len(keys) == 2


async def test_ports_for_players_at_home(portal, docker, settings, games, container):  # noqa: F811
    async def start(name):
        c = await portal.player(name)
        await play(portal, c, name, 21)
        body = docker.creates[-1]
        env = env_of(body)
        return c, body["HostConfig"].get("PortBindings") or {}, env.get("SELKIES_WEBRTC_UDP_MUX_PORT"), env.get("SELKIES_WEBRTC_PUBLIC_IP")

    ana, ports, *env = await start("ana")
    assert not ports and env == [None, None]  # not without the setting
    settings.lan_address, settings.max_concurrent_containers = "192.168.1.10", 4
    docker.taken_ports = {"59001"}
    bob, ports, *env = await start("bob")
    assert ports == {"59000/udp": [{"HostIp": "", "HostPort": "59000"}]} and env == ["59000", "192.168.1.10"]
    _, ports, *env = await start("cat")  # one is a player's, and one another program's
    assert list(ports) == ["59002/udp"] and env[0] == "59002"
    assert {c["State"]["Status"] for c in docker.containers.values()} == {"running"}
    await bob.post("/api/sessions/stop")
    assert (await start("dan"))[2] == "59000"  # free again
    docker.taken_ports |= {"59003"}
    await ana.post("/api/sessions/stop")
    _, ports, *env = await start("eve")
    assert not ports and env[0] is None  # none left: the game starts all the same
    settings.turn_url = ""
    await ana.post("/api/sessions/stop")
    assert not (await start("eve2"))[1]


def test_the_home_address_setting():
    assert Settings(admin_password="password1", lan_address=" 192.168.1.10 ", _env_file=None).lan_address == "192.168.1.10"
    assert Settings(admin_password="password1", lan_address="off", _env_file=None).lan_address == ""
    with pytest.raises(ValidationError):
        Settings(admin_password="password1", lan_address="play.example.com", _env_file=None)


def test_home_addresses():
    for client, address in {
        "192.168.1.20": "192.168.1.20", "10.0.0.5": "10.0.0.5", "::ffff:192.168.1.20": "192.168.1.20", "100.101.2.3": "100.101.2.3",
        "127.0.0.1": None, "8.8.8.8": None, "fd00::1": None, "testclient": None, "": None, None: None,
    }.items():  # fmt: skip
        assert home_address(client) == address, client
    name = "00591be6-b8c5-4496-bdb5-c583a6d67fcc.local"
    line = 'server-1 {"ice": {"candidate": "candidate:1 1 udp 2113937151 %s 59152 typ host"}}'
    assert reveal(line % name, "192.168.1.20") == line % "192.168.1.20"
    assert reveal(line % name, None) == line % name
    for other in ("203.0.113.9", "printer.local", f"x.{name}", f"{name}.example"):
        assert reveal(line % other, "192.168.1.20") == line % other


@pytest.mark.parametrize("who", ["ana", "bob"])
async def test_players_at_home_are_reached_directly(portal, rtc_room, selkies, who):  # noqa: F811
    """Behind a reverse proxy too, which tells the player's address."""
    headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in rtc_room[who].cookies.items()), "X-Forwarded-For": "192.168.1.20"}
    ice = 'server-1 {"ice": {"candidate": "candidate:1 1 udp 1 %s 5 typ host"}}'
    url = f"ws://127.0.0.1:{portal.port}/play/{who}/api/webrtc/signaling/"
    async with connect(url, origin=portal.url, additional_headers=headers, proxy=None) as ws:
        await ws.send("HELLO client " + json.dumps(HELLO))
        await asyncio.wait_for(ws.recv(), 5)
        await ws.send(ice % "00591be6-b8c5-4496-bdb5-c583a6d67fcc.local")
        assert await asyncio.wait_for(ws.recv(), 5) == ice % "192.168.1.20"


async def test_containers_without_turn_stay_on_websockets(portal, docker, settings, games, container):  # noqa: F811
    settings.turn_url = ""
    container.mode = "websockets"
    ana = await portal.player("ana")
    await play(portal, ana, "ana", 21)
    env = env_of(docker.creates[-1])
    assert (env["SELKIES_MODE"], env["SELKIES_ENABLE_DUAL_MODE"]) == ("websockets", "false")
    assert not any("TURN" in key or "RTC" in key for key in env)
    assert not list(settings.users_dir.rglob("rtc.json")) and (await views(ana))["ana"]["transport"] == "websockets"


async def test_containers_get_the_servers(portal, docker, settings, games, container):  # noqa: F811
    ana = await portal.player("ana")
    for game in (21, 23, 26, 1):  # N64, GBA, 3DS and DS
        await play(portal, ana, "ana", game)
        env = env_of(docker.creates[-1])
        assert (env["SELKIES_MODE"], env["SELKIES_RTC_CONFIG_JSON"]) == ("webrtc", "/emu-portal/rtc.json")
        assert env["SELKIES_TURN_HOST"] == env["SELKIES_TURN_SHARED_SECRET"] == ""
        assert "s3cret-turn" not in json.dumps(docker.creates[-1])
        file = portal.app.state.orchestrator.seeder.rules_dir("ana", portal.sessions.sessions["ana"].console) / "rtc.json"
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        assert json.loads(file.read_text())["iceServers"] == settings.ice_servers
    seen = (await ana.get("/api/sessions")).text
    assert '"transport":"webrtc"' in seen and "s3cret-turn" not in seen
    # Taken away again with the setting.
    settings.turn_url = ""
    await ana.post("/api/sessions/stop")
    await play(portal, ana, "ana", 1)
    assert not file.exists()


async def test_guests_get_their_seat(portal, rtc_room, selkies):
    async with signaling(portal, rtc_room["bob"], "bob") as bob, signaling(portal, rtc_room["cat"], "cat", "api/ws") as cat:
        assert (await introduce(bob))["client_slot"] == 2
        said = await introduce(cat)
        assert (said["client_type"], said["client_slot"], said["client_strict_viewer"]) == ("viewer", -1, True)
        assert {r.path for r in selkies.requests if r.headers.get("Upgrade")} == {"/play/ana/api/webrtc/signaling"}
        await cat.send(b"binary")
        await cat.send("ROOM x")
        await cat.send('server {"sdp":1}')
        assert await asyncio.wait_for(cat.recv(), 5) == 'server {"sdp":1}'
        # A seat that changes ends the connection in the container too, and properly: a broken one could be resumed.
        assert (await rtc_room["bob"].post("/api/sessions/seat", json={"play": False})).status_code == 204
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(bob.recv(), 5)
        await portal.until(lambda: selkies.sockets == 1)
        assert selkies.last_close == 1012
    async with signaling(portal, rtc_room["bob"], "bob") as bob:
        assert (await introduce(bob))["client_slot"] == -1
    # The host is not touched.
    async with signaling(portal, rtc_room["ana"], "ana") as ana:
        assert await introduce(ana) == HELLO


async def test_what_guests_and_hosts_may_open(portal, rtc_room):
    bob, ana = rtc_room["bob"], rtc_room["ana"]
    assert (await bob.get("/play/bob/api/turn")).text == "stream page /play/ana/api/turn"
    for path in ("api/switch", "api//switch", "api/session", "api"):
        assert (await bob.get(f"/play/bob/{path}")).status_code == 403, path
    for path in ("api/switch", "api//switch/"):  # only the portal, which has to know
        assert (await ana.post(f"/play/ana/{path}", json={"mode": "websockets"}, headers={"Origin": portal.url})).status_code == 403


async def test_falling_back(portal, rtc_room, container, docker):
    assert {n: s["transport"] for n, s in (await views(rtc_room["dan"])).items()} == dict.fromkeys(("ana", "bob", "cat"), "webrtc")
    assert (await rtc_room["dan"].post("/api/sessions/fallback")).status_code == 409
    container.broken = True
    assert (await rtc_room["bob"].post("/api/sessions/fallback")).status_code == 502
    assert (await views(rtc_room["bob"]))["bob"]["transport"] == "webrtc"
    container.broken = False
    container.switched.clear()
    answers = await asyncio.gather(*(rtc_room[n].post("/api/sessions/fallback") for n in ("bob", "cat", "ana")))
    assert [r.status_code for r in answers] == [204] * 3
    assert container.switched == [("/play/ana/api/switch", {"mode": "websockets"})]  # once, for everyone
    assert {s["transport"] for s in (await views(rtc_room["ana"])).values()} == {"websockets"}
    # Whoever could not be reached starts with WebSockets for a while. The others do not.
    container.mode = "webrtc"
    modes = {}
    failed = [n for n in ("bob", "cat", "ana") if n in portal.sessions._unreachable]
    for name in ("ana", "bob"):
        await play(portal, rtc_room[name], name, 23)
        modes[name] = env_of(docker.creates[-1])["SELKIES_MODE"]
    assert modes["bob"] == "websockets" and "bob" in failed
    assert modes["ana"] == ("websockets" if "ana" in failed else "webrtc")
    bob = portal.sessions.sessions["bob"]
    bob.relay = True  # asking for the relay tries again
    assert portal.sessions._try_webrtc(bob)
    bob.relay = False
    assert not portal.sessions._try_webrtc(bob)
    portal.sessions._unreachable["bob"] -= 10**5
    assert portal.sessions._try_webrtc(bob)


async def test_restarted_portal_asks_the_container(portal, settings, games, container):  # noqa: F811
    ana = await portal.player("ana")
    await play(portal, ana, "ana", 21)
    for mode in ("websockets", "webrtc"):
        container.mode = mode
        portal.sessions.sessions.clear()
        await portal.sessions.reconcile()
        assert portal.sessions.sessions["ana"].transport == mode


async def test_choosing_the_relay(portal, settings, games, container, monkeypatch):  # noqa: F811
    """Each player for their own stream, also on a shared console."""
    ana, bob, cat = [await portal.player(n) for n in ("ana", "bob", "cat")]
    config = {"iceServers": settings.ice_servers, "iceTransportPolicy": "all"}

    async def policy(client, name):
        r = await client.get(f"/play/{name}/api/turn")
        assert r.status_code == 200 and r.json()["iceServers"] == settings.ice_servers
        return r.json()["iceTransportPolicy"]

    def answer(request):
        assert request.url.path == "/play/ana/api/turn"
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(config).encode()))

    await play(portal, ana, "ana", 21)
    assert (await bob.post("/api/sessions/play", json={"game_id": 21, "join": "ana", "relay": True})).status_code == 202
    assert (await watch(portal, cat, "cat", "ana")).status_code == 204
    await portal.until(lambda: portal.sessions.sessions["bob"].status == "running")
    monkeypatch.setattr(portal.app.state, "proxy_client", httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    assert [await policy(c, n) for c, n in ((ana, "ana"), (bob, "bob"), (cat, "cat"))] == ["all", "relay", "all"]
    # It is nobody else's business, and can be changed by joining again.
    assert (await views(bob))["bob"]["relay"] and not (await views(ana))["bob"]["relay"]
    before = portal.sessions.sessions["bob"]
    await bob.post("/api/sessions/play", json={"game_id": 21, "join": "ana"})
    await cat.post("/api/sessions/watch", json={"player": "ana", "relay": True})
    assert portal.sessions.sessions["bob"] is before
    assert [await policy(c, n) for c, n in ((bob, "bob"), (cat, "cat"))] == ["all", "relay"]
    assert (await ana.get("/api/sessions")).json()["relay"] is True
    settings.turn_url = ""
    assert (await ana.get("/api/sessions")).json()["relay"] is False
