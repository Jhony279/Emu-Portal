import asyncio
import io
import json
import time
import zipfile

import pytest
from app.consoles import CONSOLES
from app.models import utcnow
from app.orchestrator import OrchestratorError
from app.sessions import Stream


async def test_create_payload(portal, docker):
    c = await portal.login()
    await portal.play(c, "admin")
    [body] = docker.creates
    host = body["HostConfig"]
    assert sorted(host["Binds"]) == [
        "/HOST/ds-portal/cores:/emu-portal-cores:ro",
        "/HOST/ds-portal/users/admin/config:/config:rw",
        "/HOST/ds-portal/users/admin/window-rules:/emu-portal:ro",
        "/HOST/roms/nds:/roms:ro",
    ]
    assert not host.get("PortBindings") and not body.get("ExposedPorts") and not host.get("Privileged")
    assert host["NetworkMode"] == "emu_lan" and host["ShmSize"] == 1024**3
    assert host["Devices"][0]["PathOnHost"] == "/dev/dri"
    env = dict(e.split("=", 1) for e in body["Env"])
    assert env["SUBFOLDER"] == "/play/admin/" and env["TARGET_ROM"] == "/roms/kart.nds"
    assert env["MELONDS_LAN_FIX"] == "true" and env["MELONDS_AUTO_LAN"] == "true"
    assert (portal.app.state.settings.cores_dir / "melonds-link.so").read_bytes() == b"melonds-link"
    assert env["SELKIES_WM_MAXIMIZE"] == "true|locked" and env["SELKIES_WM_BUTTONS"] == "none"
    assert env["XDG_CONFIG_DIRS"].startswith("/emu-portal:")
    assert env["HARDEN_DESKTOP"] == "true" and env["START_DOCKER"] == "false" and "PASSWORD" not in env
    labels = body["Labels"]
    assert labels["emu-portal.managed"] == "true" and labels["emu-portal.user"] == "admin"
    assert labels["emu-portal.game"] == "kart.nds" and labels["emu-portal.started_at"]


async def test_igpu_can_be_turned_off(portal, docker, settings):
    settings.enable_igpu = False
    c = await portal.login()
    await portal.play(c, "admin")
    assert not docker.creates[0]["HostConfig"].get("Devices")


async def test_stop_saves_before_docker_stop(portal, docker):
    c = await portal.login()
    await portal.play(c, "admin")
    docker.calls.clear()
    assert (await c.post("/api/sessions/stop")).status_code == 204
    order = [x for x in docker.calls if x in ("melonds saved", "stop timeout=15") or x.startswith("DELETE")]
    assert order == ["melonds saved", "stop timeout=15", "DELETE /containers/emu-portal-user-admin"]
    assert (await c.get("/api/sessions")).json()["sessions"] == []


async def test_switching_replaces_the_container(portal, docker):
    c = await portal.login()
    await portal.play(c, "admin", 1)
    first = portal.sessions.sessions["admin"]
    await portal.play(c, "admin", 2)
    assert portal.sessions.sessions["admin"] is not first
    assert "melonds saved" in docker.calls
    assert len(docker.containers) == 1 and len(docker.creates) == 2
    await portal.play(c, "admin", 2)  # same game again: resume
    assert len(docker.creates) == 2


async def test_rapid_switching_ends_on_the_last_choice(portal, docker):
    c = await portal.login()
    for game in (1, 2, 1, 2):
        assert (await c.post("/api/sessions/play", json={"game_id": game})).status_code == 202
    await portal.until(lambda: portal.sessions.sessions["admin"].status == "running")
    assert portal.sessions.sessions["admin"].rom == "mario.nds"
    assert docker.containers["emu-portal-user-admin"]["Config"]["Labels"]["emu-portal.game"] == "mario.nds"


async def test_stop_while_starting(portal, docker):
    c = await portal.login()
    await c.post("/api/sessions/play", json={"game_id": 1})
    assert (await c.post("/api/sessions/stop")).status_code == 204
    await asyncio.sleep(0.3)
    assert not docker.containers and not portal.sessions.sessions


async def test_global_cap(portal):
    clients = {n: await portal.player(n) for n in ("ana", "bob", "cat")}
    results = await asyncio.gather(*(c.post("/api/sessions/play", json={"game_id": 1}) for c in clients.values()))
    assert sorted(r.status_code for r in results) == [202, 202, 409]
    await portal.until(lambda: all(s.status == "running" for s in portal.sessions.sessions.values()))
    # Someone already playing can still switch while the server is full.
    playing = next(iter(portal.sessions.sessions))
    await portal.play(clients[playing], playing, 2)


@pytest.mark.parametrize(("game", "status"), [(3, 409), (4, 404), (99, 404)])
async def test_unplayable_games(portal, docker, game, status):
    c = await portal.login()
    assert (await c.post("/api/sessions/play", json={"game_id": game})).status_code == status
    assert not docker.creates


async def test_failed_start_is_reported_and_cleaned(portal, docker):
    docker.fail_start = True
    c = await portal.login()
    await c.post("/api/sessions/play", json={"game_id": 1})
    await portal.until(lambda: "admin" in portal.sessions.errors)
    snap = (await c.get("/api/sessions")).json()
    assert "/dev/dri" in snap["error"] and snap["sessions"] == []
    assert not docker.containers


async def test_first_launch_pulls_the_image(portal, docker):
    docker.has_image = False
    c = await portal.login()
    await portal.play(c, "admin")
    assert "POST /images/create" in docker.calls


async def test_reaper(portal, docker, settings):
    bob = await portal.player("bob")
    await portal.play(bob, "bob")
    await portal.sessions.reap()
    assert list(portal.sessions.sessions) == ["bob"]
    docker.containers["emu-portal-user-bob"]["State"]["Status"] = "exited"  # crashed
    docker.add("emu-portal-user-old", {"emu-portal.managed": "true", "emu-portal.user": "old"})
    await portal.sessions.reap()
    assert not portal.sessions.sessions and not docker.containers
    assert portal.sessions.errors["bob"]


async def test_inactive_players(portal, docker):
    manager = portal.sessions
    ana, bob = await portal.player("ana"), await portal.player("bob")
    await portal.play(ana, "ana")
    await portal.play(bob, "bob")

    def away(slug, minutes):
        manager.sessions[slug].last_active = time.monotonic() - minutes * 60

    async def left(c, slug):
        return next(s["closes_in"] for s in (await c.get("/api/sessions")).json()["sessions"] if s["slug"] == slug)

    manager.sessions["ana"].streams.add(Stream("token"))  # an open page alone does not count
    away("ana", 12.9)
    await manager.close_inactive()
    assert await left(ana, "ana") is None
    seen = portal.app.state.hub.version
    away("ana", 14)
    await manager.close_inactive()
    assert 58 <= await left(ana, "ana") <= 60 and await left(bob, "ana") is None and portal.app.state.hub.version > seen
    assert (await ana.post("/api/sessions/active")).status_code == 204
    assert await left(ana, "ana") is None
    away("ana", 15.1)
    await manager.close_inactive()
    assert list(manager.sessions) == ["bob"] and list(docker.containers) == ["emu-portal-user-bob"]
    snap = (await ana.get("/api/sessions")).json()
    assert snap["error"] == "Your game was closed because you were inactive for 15 minutes."
    assert (await ana.post("/api/sessions/active")).status_code == 204  # late, and harmless
    assert (await portal.client().post("/api/sessions/active")).status_code == 401


async def test_admins_set_the_time(portal, settings):
    manager = portal.sessions
    c, bob = await portal.login(), await portal.player("bob")
    path = "/api/admin/idle-timeout"
    assert (await bob.put(path, json={"minutes": 5})).status_code == 403
    for wrong in (0, -1, 1441, 2.5, None):
        assert (await c.put(path, json={"minutes": wrong})).status_code == 422
    await portal.play(bob, "bob")
    manager.sessions["bob"].last_active -= 10 * 60
    assert (await c.put(path, json={"minutes": 5})).status_code == 204
    assert (await c.get("/api/admin/status")).json()["idle_timeout_minutes"] == 5
    await manager.close_inactive()  # warned first, although 10 minutes have gone
    snap = (await bob.get("/api/sessions")).json()["sessions"]
    assert 115 <= snap[0]["closes_in"] <= 120
    manager.idle_minutes = settings.idle_timeout_minutes
    await manager.load_idle()  # as after a restart
    assert manager.idle_minutes == 5


async def test_reconcile(portal, docker):
    await portal.player("ana")
    labels = {"emu-portal.managed": "true", "emu-portal.game": "kart.nds", "emu-portal.started_at": utcnow().isoformat()}
    docker.add("emu-portal-user-ana", labels | {"emu-portal.user": "ana"})
    docker.add("emu-portal-user-admin", labels | {"emu-portal.user": "admin"}, "exited")
    docker.add("emu-portal-user-ghost", labels | {"emu-portal.user": "ghost"})
    await portal.sessions.reconcile()
    assert list(docker.containers) == ["emu-portal-user-ana"]
    s = portal.sessions.sessions["ana"]
    assert s.status == "running" and s.game_name == "Mario Kart DS"


async def test_foreign_container_is_left_alone(portal, docker):
    docker.add("emu-portal-user-admin", {})
    with pytest.raises(OrchestratorError):
        portal.app.state.orchestrator.teardown("admin")
    assert docker.containers


async def test_host_path_check(portal, docker):
    check = portal.app.state.orchestrator.check_host_paths
    settings = portal.app.state.settings
    assert check() is None
    data, roms = str(settings.data_dir), str(settings.roms_dir)
    docker.self_mounts = [
        {"Destination": data, "Source": "/HOST/ds-portal"}, {"Destination": roms, "Source": "/HOST/roms/nds"},
        *(
            {"Destination": str(settings.roms_of(c)), "Source": f"/HOST/roms/{c.id}"}
            for c in CONSOLES.values() if c.id not in ("nds", "gb")
        ),
    ]
    assert check() is None
    docker.self_mounts[0]["Source"] = "/somewhere/else"
    assert "HOST_DATA_PATH" in check()


async def test_host_role_moves_on(portal):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    await portal.play(ana, "ana")
    await portal.play(bob, "bob")

    async def hosts():
        return [s["username"] for s in (await bob.get("/api/sessions")).json()["sessions"] if s["is_host"]]

    assert await hosts() == ["ana", "bob"]  # each in a party of their own
    await bob.post("/api/sessions/party", json={"join": "ana"})
    assert await hosts() == ["ana"]
    await ana.post("/api/sessions/stop")
    assert await hosts() == ["bob"]


async def test_live_events(portal):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    async with ana.stream("GET", "/api/events") as r:
        lines = r.aiter_lines()

        async def until(check):
            async for line in lines:
                if line.startswith("data: ") and check(json.loads(line[6:])):
                    return

        await asyncio.wait_for(until(lambda d: d["online"] == ["ana"]), 3)
        await portal.play(bob, "bob")
        await asyncio.wait_for(until(lambda d: d["sessions"] and d["sessions"][0]["status"] == "running"), 3)
    await portal.until(lambda: not portal.app.state.hub.online)


async def test_save_download(portal, settings):
    c = await portal.login()

    async def get(*games, **kw):
        return await c.post("/api/saves/download", json={"games": games, **kw})

    assert (await c.get("/api/saves/games")).json() == []
    assert (await get()).status_code == 422 and (await get("kart")).status_code == 404
    saves = settings.users_dir / "admin/config/saves"
    saves.mkdir(parents=True)
    (saves / "kart.sav").write_bytes(b"progress")
    (saves / "Gone é (U).sav").write_bytes(b"other")
    (saves / ".upload.tmp").write_bytes(b"half")
    (saves / "leak").symlink_to(settings.data_dir / "portal.db")
    (saves / "dir").symlink_to(settings.data_dir)
    for name in ("kart", "old"):
        (settings.users_dir / "admin/save-backups" / name).mkdir(parents=True)
        (settings.users_dir / "admin/save-backups" / name / "1.sav").write_bytes(b"before")
    listed = {s["id"]: s for s in (await c.get("/api/saves/games")).json()}
    assert set(listed) == {"kart", "Gone é (U)", "old"}
    assert listed["kart"]["game_id"] == 1 and listed["kart"]["size"] == 8 and listed["kart"]["backups"] == 1
    assert listed["Gone é (U)"]["game_id"] is None and listed["Gone é (U)"]["name"] == "Gone é (U)"
    assert listed["old"]["size"] is None

    r = await get("kart")
    assert r.content == b"progress" and r.headers["content-disposition"].endswith("''kart.sav")
    assert (await get("Gone é (U)")).headers["content-disposition"].endswith("''Gone%20%C3%A9%20%28U%29.sav")
    assert (await get("old")).content == b"before"
    for body, names in (
        ({"backups": True}, ["kart.sav", "backups/kart/1.sav"]),
        ({"extra": "Gone é (U)"}, ["kart.sav", "Gone é (U).sav"]),
    ):
        games = ["kart", *filter(None, [body.pop("extra", None)])]
        with zipfile.ZipFile(io.BytesIO((await get(*games, **body)).content)) as z:
            assert z.namelist() == names and z.read("kart.sav") == b"progress"
    for bad in ("leak", "dir", "../bios", ".upload"):
        assert (await get(bad)).status_code == 404
    assert (await portal.client().post("/api/saves/download", json={"games": ["kart"]})).status_code == 401
