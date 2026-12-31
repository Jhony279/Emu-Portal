import os
import signal
import socket
import subprocess
import sys
import threading
import time
import zlib

import httpx
import pytest
from app import snes
from app.consoles import NDS, SNES, console_of
from app.db import upgrade
from app.library import local_id
from app.models import Game
from app.savefile import SaveError, normalise
from app.seeder import TEMPLATES
from sqlalchemy import create_engine, text
from test_library_seeder import fake_romm, rom

SAVE = bytes(range(1, 255)) * 9
SAVE = SAVE[:2048]


def image(sram=1, size=0x10000):
    data = bytearray(size)
    data[0x7FD8] = sram
    data[0x7FDC:0x7FE0] = b"\x34\x12\xcb\xed"  # checksum and its complement
    return bytes(data)


@pytest.fixture
async def games(portal, settings):
    settings.max_concurrent_containers = 6
    for name in ("world.sfc", "bomber.sfc"):
        (settings.snes_roms_dir / name).write_bytes(image())
    async with portal.app.state.db.session() as db:
        db.add_all(
            [
                Game(id=11, name="World", fs_name="world.sfc", rel_path="world.sfc", platform="snes", status="ready"),
                Game(id=12, name="Bomber", fs_name="bomber.sfc", rel_path="bomber.sfc", platform="snes", status="ready"),
                Game(id=13, name="Zip", fs_name="z.zip", rel_path="z.zip", platform="snes", status="archived"),
            ]
        )
        await db.commit()


async def join(portal, client, name, friend, game_id=11):
    r = await client.post("/api/sessions/play", json={"game_id": game_id, "join": friend})
    if r.status_code == 202:
        await portal.until(lambda: portal.sessions.sessions[name].status == "running")
    return r


async def view(client):
    return {s["username"]: s for s in (await client.get("/api/sessions")).json()["sessions"]}


def test_consoles():
    assert console_of("a/Game (U).SMC") is SNES and console_of("a.nds") is NDS and console_of("") is NDS


def test_lookup(tmp_path, monkeypatch):
    path, data = tmp_path / "x.sfc", image(3)
    crc = f"{zlib.crc32(data):08X}"
    monkeypatch.setitem(snes._table(), crc, snes.Info(multi_card=2, genres=("racing",)))
    for content in (data, bytes(512) + data):  # without and with a copier header
        path.write_bytes(content)
        info = snes.lookup(path)
        assert (info.players, info.genres, info.save_size) == (2, ("racing",), 8192)
    path.write_bytes(image(0))
    assert snes.lookup(path).save_size is None and snes.lookup(path).players is None
    path.write_bytes(b"")
    assert snes.lookup(path).save_size is None
    table = snes._table()
    assert table["28AC5863"].players == 2 and table["EC8A48F6"].players == 2 and table["87653732"].players == 1


async def test_sync_and_list(portal, settings):
    fake_romm(portal, [])
    (settings.snes_roms_dir / "world.sfc").write_bytes(image())
    old = portal.app.state.library.romm

    def handler(request):
        path, q = request.url.path, request.url.params
        if path == "/api/platforms":
            return httpx.Response(200, json=[{"id": 9, "slug": "nds"}, {"id": 4, "slug": "snes"}, {"id": 5, "slug": "gbc"}])
        if path == "/api/streaming/config":
            return httpx.Response(200, json={"enabled": True, "containers": [{"platform": "snes"}]})
        items = {"9": [rom(1, "kart.nds")], "4": [rom(2, "world.sfc"), rom(3, "kart.nds")]}[q["platform_ids"]]
        return httpx.Response(200, json={"items": items, "total": len(items)})

    portal.app.state.library.romm = type(old)(settings, httpx.MockTransport(handler))
    await old.close()
    settings.romm_public_url = "https://romm.example.com"
    assert await portal.app.state.library.sync() == 3
    body = (await (await portal.login()).get("/api/games")).json()
    assert {g["id"]: (g["platform"], g["status"]) for g in body["games"]} == {
        1: ("nds", "ready"), 2: ("snes", "ready"), local_id("mario.nds"): ("nds", "ready"),
    }  # fmt: skip
    assert {c: body["romm_play"][c] for c in ("nds", "snes")} == {
        "nds": "https://romm.example.com/rom/{id}/ejs", "snes": "https://romm.example.com/rom/{id}/stream",
    }  # fmt: skip


async def test_launch(portal, docker, settings, games):
    c = await portal.login()
    await portal.play(c, "admin", 11)
    body = docker.creates[-1]
    assert body["Image"] == settings.retroarch_image
    assert sorted(body["HostConfig"]["Binds"]) == [
        "/HOST/ds-portal/cores:/emu-portal-cores:ro",
        "/HOST/ds-portal/users/admin/snes-rules:/emu-portal:ro",
        "/HOST/ds-portal/users/admin/snes:/config:rw",
        "/HOST/roms/snes:/roms:ro",
    ]
    assert not body["HostConfig"].get("PortBindings") and body["HostConfig"]["NetworkMode"] == "emu_lan"
    env = dict(e.split("=", 1) for e in body["Env"])
    assert env["TARGET_ROM"] == "/roms/world.sfc" and env["NETPLAY_NICK"] == "admin"
    assert "NETPLAY_HOST" not in env and "MELONDS_LAN_FIX" not in env and env["HARDEN_DESKTOP"] == "true"
    user = settings.users_dir / "admin"
    assert (settings.cores_dir / "snes9x_libretro.so").exists()
    assert (user / "snes-rules/labwc/rc.xml").exists() and (user / "snes/saves").is_dir()
    assert "device_p2" not in (user / "snes-rules/retroarch.cfg").read_text()
    assert (user / "snes/.config/labwc/autostart").read_text() == (TEMPLATES / "retroarch.sh").read_text()

    # Switching between consoles saves and ends the old game, and leaves the other profile alone.
    await portal.play(c, "admin", 1)
    assert "melonds saved" in docker.calls and docker.creates[-1]["Image"] == settings.melonds_image
    assert (await c.post("/api/sessions/stop")).status_code == 204 and not docker.containers
    r = await c.post("/api/sessions/play", json={"game_id": 13})
    assert r.status_code == 409 and ".nds" not in r.json()["detail"]


async def test_joining(portal, docker, games):
    ana, bob, cat = [await portal.player(n) for n in ("ana", "bob", "cat")]
    await portal.play(ana, "ana", 11)
    assert (await join(portal, bob, "bob", "ana")).status_code == 202
    env = dict(e.split("=", 1) for e in docker.creates[-1]["Env"])
    assert env["NETPLAY_HOST"] == "emu-portal-user-ana"
    assert docker.creates[-1]["Labels"]["emu-portal.host"] == "ana"
    seen = await view(ana)
    assert seen["ana"]["party"] == seen["bob"]["party"]
    assert [seen[n][k] for n in ("ana", "bob") for k in ("is_host", "guest", "host_left")] == [True, False, False, False, True, False]

    # Pressing Join twice does not restart anything. Two players are enough for this game.
    count = len(docker.creates)
    await join(portal, bob, "bob", "ana")
    assert len(docker.creates) == count
    r = await join(portal, cat, "cat", "bob")
    assert r.status_code == 409 and "full" in r.json()["detail"]
    assert "already" in (await join(portal, ana, "ana", "bob")).json()["detail"]
    assert (await join(portal, cat, "cat", "ana", 12)).status_code == 409  # another game

    # The host leaves.
    await ana.post("/api/sessions/stop")
    assert (await view(bob))["bob"]["host_left"]
    assert "left" in (await join(portal, cat, "cat", "bob")).json()["detail"]
    # Coming back is a new game, which the old guest is not part of.
    await portal.play(ana, "ana", 11)
    seen = await view(bob)
    assert seen["bob"]["host_left"] and seen["ana"]["party"] != seen["bob"]["party"]
    # Starting the same game without a host gives the guest their own.
    await portal.play(bob, "bob", 11)
    await portal.until(lambda: portal.sessions.sessions["bob"].host is None)
    assert not (await view(bob))["bob"]["guest"]


async def test_party_restarts_the_console(portal, docker, games):
    ana, bob = [await portal.player(n) for n in ("ana", "bob")]
    await portal.play(ana, "ana", 11)
    await portal.play(bob, "bob", 11)

    async def move(client, to):
        r = await client.post("/api/sessions/party", json={"join": to})
        await portal.until(lambda: all(s.status == "running" for s in portal.sessions.sessions.values()))
        return r

    count = len(docker.creates)
    assert (await move(bob, "ana")).status_code == 204 and len(docker.creates) == count + 1
    assert (await view(bob))["bob"]["guest"]
    assert (await move(bob, "ana")).status_code == 204 and len(docker.creates) == count + 1
    assert (await move(ana, None)).status_code == 204 and len(docker.creates) == count + 1  # hosts stay
    assert (await move(bob, None)).status_code == 204 and len(docker.creates) == count + 2
    assert not (await view(bob))["bob"]["guest"]
    own = (await bob.get("/api/games")).json()["games"]
    assert next(g for g in own if g["id"] == 11)["my_plays"] == 1  # moving is not playing again


async def test_more_players_get_a_multitap(portal, docker, settings, games):
    portal.app.state.library._info["bomber.sfc"] = snes.Info(multi_card=3)
    clients = {n: await portal.player(n) for n in ("ana", "bob", "cat", "dan")}
    await portal.play(clients["ana"], "ana", 12)
    assert 'input_libretro_device_p2 = "257"' in (settings.users_dir / "ana/snes-rules/retroarch.cfg").read_text()

    def port2(name):
        return (settings.users_dir / name / "snes/.emu-portal/controllers").read_text().split()[0]

    assert port2("ana") == "0"  # the game sees nobody else yet
    assert (await join(portal, clients["bob"], "bob", "ana", 12)).status_code == 202
    assert (await join(portal, clients["cat"], "cat", "bob", 12)).status_code == 202  # through another guest
    assert portal.sessions.sessions["cat"].host == "ana"
    assert [port2(n) for n in ("ana", "bob", "cat")] == ["257"] * 3  # the same on every console
    await clients["bob"].post("/api/sessions/stop")
    assert port2("ana") == port2("cat") == "257"
    assert (await join(portal, clients["bob"], "bob", "ana", 12)).status_code == 202
    await clients["ana"].post("/api/sessions/stop")
    assert port2("bob") == "0"
    assert (await join(portal, clients["dan"], "dan", "ana", 12)).status_code == 409


async def test_portal_restart_keeps_the_link(portal, docker, games):
    ana, bob = [await portal.player(n) for n in ("ana", "bob")]
    await portal.play(ana, "ana", 11)
    await join(portal, bob, "bob", "ana")
    portal.sessions.sessions.clear()
    await portal.sessions.reconcile()
    seen = await view(bob)
    assert seen["bob"]["party"] == seen["ana"]["party"] and seen["bob"]["guest"] and not seen["bob"]["host_left"]


async def test_saves(portal, settings, games):
    c = await portal.login()
    r = await c.put("/api/games/11/save", content=SAVE)
    assert r.status_code == 200 and (settings.users_dir / "admin/snes/saves/world.srm").read_bytes() == SAVE
    ds = settings.users_dir / "admin/config/saves"
    ds.mkdir(parents=True, exist_ok=True)
    (ds / "world.sav").write_bytes(b"ds")  # the same name on the other console
    newer = SAVE[::-1]
    assert (await c.put("/api/games/11/save", content=newer)).json()["backup"].endswith(".srm")
    listed = {s["id"]: s for s in (await c.get("/api/saves/games")).json()}
    assert set(listed) == {"world", "snes/world"}
    assert listed["snes/world"]["name"] == "World" and listed["snes/world"]["backups"] == 1
    r = await c.post("/api/saves/download", json={"games": ["snes/world"]})
    assert r.content == newer and "world.srm" in r.headers["content-disposition"]
    for bad in ("gbc/world", "snes/../world", "snes/none"):
        assert (await c.post("/api/saves/download", json={"games": [bad]})).status_code == 404

    r = await c.post("/api/games/11/offline", json={})
    assert r.content == newer and (await c.get("/api/games/11/rom/x.sfc")).content == image()
    r = await c.put(f"/api/games/11/save?base={r.headers['x-save-version']}&backup=false", content=SAVE)
    assert r.status_code == 200
    assert (await c.put("/api/games/11/save", content=b"#!s9xsnp:0011")).status_code == 422


def test_save_sizes():
    assert normalise(SAVE, None, SNES) == SAVE and normalise(SAVE + bytes(6144), 2048, SNES) == SAVE
    with pytest.raises(SaveError):
        normalise(SAVE + b"x", None, SNES)


async def test_old_containers_are_saved_and_removed(portal, docker, settings):
    control = settings.users_dir / "admin/config/.ds-portal"
    control.mkdir(parents=True)
    (control / "running").touch()
    docker.add("ds-portal-user-admin", {"ds-portal.managed": "true", "ds-portal.user": "admin"})
    docker.add("ds-portal-user-x", {})  # not ours

    def melon():
        while not (control / "stop").exists():
            time.sleep(0.02)
        docker.calls.append("old game saved")
        (control / "stopped").touch()

    threading.Thread(target=melon, daemon=True).start()
    portal.app.state.orchestrator.remove_old()
    assert list(docker.containers) == ["ds-portal-user-x"]
    assert docker.calls.index("old game saved") < docker.calls.index("stop timeout=15")


def test_database_upgrade(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        for sql in (
            "CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(32), auth_source VARCHAR(16), romm_user_id INTEGER, storage_slug VARCHAR(32))",
            "CREATE TABLE games (id INTEGER PRIMARY KEY, name TEXT, rating FLOAT, added DATETIME)",
            "CREATE TABLE meta (key VARCHAR(64) PRIMARY KEY, value TEXT)",
            "INSERT INTO games (id, name) VALUES (1, 'Kart')",
            "INSERT INTO meta VALUES ('last_sync', 'x'), ('other', 'y')",
        ):
            conn.execute(text(sql))
        upgrade(conn)
        upgrade(conn)
        assert conn.execute(text("SELECT platform FROM games")).scalar() == "nds"
        assert [r[0] for r in conn.execute(text("SELECT key FROM meta"))] == ["other"]  # syncs right away


FAKE_RETROARCH = """#!{python}
import signal, sys, time
def note(x): open({log!r}, "a").write(x + "\\n")
def quit(*_):
    note("saved"); sys.exit()
signal.signal(signal.SIGINT, quit)
note("start " + " ".join(sys.argv[1:]))
while True: time.sleep(0.05)
"""


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
@pytest.mark.parametrize("host,together", [(None, "netplay"), ("127.0.0.1", "netplay"), ("127.0.0.1", "link"), (None, "shared")])
def test_autostart(tmp_path, shell, host, together):
    log, program, ctl = tmp_path / "log", tmp_path / "retroarch", tmp_path / "ctl"
    ctl.mkdir()
    program.write_text(FAKE_RETROARCH.format(python=sys.executable, log=str(log)))
    program.chmod(0o755)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    script = tmp_path / "retroarch.sh"
    script.write_text((TEMPLATES / "retroarch.sh").read_text().replace("PORT=55435", f"PORT={port}"))
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "RETROARCH_BIN": str(program), "TARGET_ROM": "/roms/My Game (U).sfc", "NETPLAY_NICK": "ana", "CORE": "snes9x_libretro.so", "TOGETHER": together}
    if host:
        env["NETPLAY_HOST"] = host
    p = subprocess.Popen([shell, str(script)], env=env, start_new_session=True)
    try:
        if host:
            time.sleep(1)
            assert not log.exists()  # the host is not there yet
            listener.listen()
        end = time.monotonic() + 8
        while not log.exists() or not log.read_text():
            assert time.monotonic() < end
            time.sleep(0.05)
        assert (ctl / "running").exists()
        (ctl / "stop").touch()
        p.wait(8)
        start, saved = log.read_text().splitlines()
        assert saved == "saved" and (ctl / "stopped").exists()
        assert start.endswith("/roms/My Game (U).sfc") and "-L /emu-portal-cores/snes9x_libretro.so" in start
        assert (f"--port {port} --nick ana" in start) is (together != "shared")
        assert ("--connect 127.0.0.1" in start) is bool(host)
        assert ("--sram-mode=noload-nosave" in start) is (bool(host) and together == "netplay")
        assert ("--host" in start) is (not host and together == "netplay")
    finally:
        listener.close()
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
