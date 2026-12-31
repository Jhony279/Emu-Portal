import asyncio
import io
import os
import subprocess
import sys
import time
import zipfile

import pytest
from app import cartridges, n3ds
from app.consoles import GB, GBA, N3DS, N64, console_of
from app.models import Game
from app.savefile import SaveError, current_save, install, normalise, normalise_folder, pack
from app.seeder import TEMPLATES, LaunchOptions, Seeder
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

TITLE = "00030800"
SAVE_3DS = {
    f"{TITLE}/data/00000001/": None,
    f"{TITLE}/data/00000001/sys.dat": b"system",
    f"{TITLE}/data/00000001.metadata": b"meta",
}


def n64_image(crc="0123456789ABCDEF"):
    data = bytearray(0x1000)
    data[:4] = b"\x80\x37\x12\x40"
    data[0x10:0x18] = bytes.fromhex(crc)
    return bytes(data)


def gba_image(code):
    data = bytearray(0x1000)
    data[0xAC:0xB0] = code.encode()
    return bytes(data)


def ncsd_image(title=0x0004000000030800, code="CTR-P-AMKE"):
    data = bytearray(0x5000)
    data[0x100:0x104] = b"NCSD"
    data[0x120:0x124] = (0x4000 // 0x200).to_bytes(4, "little")
    data[0x4100:0x4104] = b"NCCH"
    data[0x4118:0x4120] = title.to_bytes(8, "little")
    data[0x4150 : 0x4150 + len(code)] = code.encode()
    return bytes(data)


@pytest.fixture
async def games(portal, settings):
    settings.max_concurrent_containers = 3
    files = {
        21: (settings.n64_roms_dir, "race.z64", n64_image()),
        22: (settings.gb_roms_dir, "blocks.gb", bytes(0x8000)),
        23: (settings.gba_roms_dir, "red.gba", gba_image("BPRE")),
        24: (settings.gba_roms_dir, "green.gba", gba_image("BPGE")),
        25: (settings.gba_roms_dir, "solo.gba", gba_image("ZZZE")),
        26: (settings.n3ds_roms_dir, "kart7.cci", ncsd_image()),
    }
    async with portal.app.state.db.session() as db:
        for game_id, (folder, name, data) in files.items():
            (folder / name).write_bytes(data)
            platform = console_of(name).id
            db.add(Game(id=game_id, name=name, fs_name=name, rel_path=name, platform=platform, status="ready", size=len(data)))
        await db.commit()


async def play(portal, client, name, game_id, join=None):
    r = await client.post("/api/sessions/play", json={"game_id": game_id, "join": join})
    if r.status_code == 202:
        await portal.until(lambda: name in portal.sessions.sessions and portal.sessions.sessions[name].status == "running")
    return r


def env_of(create):
    return dict(e.split("=", 1) for e in create["Env"])


# --- looking games up ------------------------------------------------------------------


def test_consoles():
    found = [console_of(n) for n in ("a.Z64", "a.n64", "b.gb", "c.gba", "d.cci", "d.3ds")]
    assert found == [N64, N64, GB, GBA, N3DS, N3DS]


def test_lookups(tmp_path, monkeypatch):
    monkeypatch.setitem(cartridges._table("n64_games.tsv"), "0123456789ABCDEF", ["4", "racing"])
    image, path = n64_image(), tmp_path / "a.n64"
    swapped = b"".join(image[i : i + 2][::-1] for i in range(0, len(image), 2))
    little = b"".join(image[i : i + 4][::-1] for i in range(0, len(image), 4))
    for data in (image, swapped, little):
        path.write_bytes(data)
        info = cartridges.lookup(path)
        assert (info.players, info.genres) == (4, ("racing",))
    path.write_bytes(b"")
    assert cartridges.lookup(path).players is None

    gba = tmp_path / "a.gba"
    gba.write_bytes(gba_image("BPRE"))
    assert cartridges.lookup(gba).server and cartridges.lookup(gba).players == 5
    gba.write_bytes(gba_image("ZZZE"))
    assert not cartridges.lookup(gba).server and cartridges.lookup(gba).players == 1
    gba.write_bytes(gba_image("BR6E"))
    assert cartridges.lookup(gba).players == 2  # a link game always has a second player

    card = tmp_path / "a.cci"
    card.write_bytes(ncsd_image())
    info = cartridges.lookup(card)
    assert (info.code, info.players, info.title_id) == ("AMKE", 8, "0004000000030800")
    card.write_bytes(b"junk")
    assert cartridges.lookup(card).title_id == ""


async def test_where_games_can_be_played(portal, settings, games):
    c = await portal.login()
    settings.offline_3ds_max_mb = 0
    found = {g["id"]: g for g in (await c.get("/api/games")).json()["games"]}
    assert [(found[i]["server"], found[i]["browser"]) for i in (21, 22, 23, 25, 26)] == [
        (True, True), (False, True), (True, True), (False, True), (True, False),
    ]  # fmt: skip
    for solo in (22, 25):
        assert (await play(portal, c, "admin", solo)).status_code == 409
        assert (await c.post(f"/api/games/{solo}/offline", json={})).status_code == 204
    assert (await c.post("/api/games/26/offline", json={})).status_code == 413


# --- GBA: a console and a save each ------------------------------------------------------


async def test_gba_link(portal, docker, settings, games):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    assert (await play(portal, ana, "ana", 23)).status_code == 202
    env = env_of(docker.creates[-1])
    assert (env["CORE"], env["TOGETHER"]) == ("gpsp_libretro.so", "link") and "SELKIES_ENABLE_PLAYER2" not in env
    assert (await play(portal, bob, "bob", 25, "ana")).status_code == 409
    assert (await play(portal, bob, "bob", 24, "ana")).status_code == 202  # another game of the same family
    env = env_of(docker.creates[-1])
    assert env["NETPLAY_HOST"] == "emu-portal-user-ana" and env["TARGET_ROM"] == "/roms/green.gba"
    assert (settings.cores_dir / "gpsp_libretro.so").exists()


# --- N64: friends on the host's console ----------------------------------------------------


async def test_shared_console(portal, docker, settings, games, selkies):
    settings.max_concurrent_containers = 1
    ana, bob, cat, dan, eve = [await portal.player(n) for n in ("ana", "bob", "cat", "dan", "eve")]
    assert (await play(portal, ana, "ana", 21)).status_code == 202
    env = env_of(docker.creates[-1])
    assert env["TOGETHER"] == env["SELKIES_ENABLE_SHARED"].replace("true", "shared") == "shared"
    assert env["SELKIES_ENABLE_PLAYER2"] == env["SELKIES_ENABLE_PLAYER4"] == "true"
    config = (settings.users_dir / "ana/n64-rules/retroarch.cfg").read_text()
    assert config.count("input_player1_l_x_plus") == 1 and 'input_joypad_driver = "udev"' in config

    creates = len(docker.creates)
    for name, client in (("bob", bob), ("cat", cat), ("dan", dan)):
        assert (await play(portal, client, name, 21, "ana")).status_code == 202  # beyond the limit of consoles
    assert len(docker.creates) == creates
    sessions = portal.sessions.sessions
    assert [sessions[n].slot for n in ("ana", "bob", "cat", "dan")] == [1, 2, 3, 4]
    assert "full" in (await play(portal, eve, "eve", 21, "ana")).json()["detail"]
    assert (await play(portal, eve, "eve", 21)).status_code == 409  # a console of their own needs a place

    # A free controller is given out again.
    assert (await cat.post("/api/sessions/stop")).status_code == 204
    assert (await play(portal, eve, "eve", 21, "bob")).status_code == 202 and sessions["eve"].slot == 3
    await portal.sessions.reap()  # none of them has a container, which is as it should be
    assert set(sessions) == {"ana", "bob", "dan", "eve"}

    # Stopping the host's game ends it for everyone.
    assert (await ana.post("/api/sessions/stop")).status_code == 204
    assert not sessions
    assert (await bob.get("/api/sessions")).json()["error"] == "ana has ended the game."


async def test_controllers_come_and_go_with_friends(portal, settings, games):
    ana, bob, cat = [await portal.player(n) for n in ("ana", "bob", "cat")]
    file = settings.users_dir / "ana/n64/.emu-portal/controllers"

    def read():
        return file.read_text().split()

    assert (await play(portal, ana, "ana", 21)).status_code == 202
    assert read() == ["0", "0", "0", "0"]
    await play(portal, bob, "bob", 21, "ana")
    await play(portal, cat, "cat", 21, "ana")
    assert read() == ["1", "1", "0", "0"]
    assert (await bob.post("/api/sessions/stop")).status_code == 204
    assert read() == ["0", "1", "0", "0"]
    # Only the host has a reset button, and the controllers stay plugged in.
    assert (await cat.post("/api/sessions/reset")).status_code == 409
    assert (await ana.post("/api/sessions/reset")).status_code == 204
    pressed = read()
    assert pressed[:3] == ["0", "1", "0"] and int(pressed[3]) > 1_000_000_000
    await cat.post("/api/sessions/stop")
    assert read() == ["0", "0", "0", pressed[3]]  # another number would reset the console again
    # Friends without a console are gone after a restart of the portal, but nothing is reset.
    portal.sessions.sessions.clear()
    file.write_text("1 0 0 7\n")
    await portal.sessions.reconcile()
    assert read() == ["0", "0", "0", "7"]


async def test_guests_only_get_a_controller(portal, games, selkies):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    await play(portal, ana, "ana", 21)
    await play(portal, bob, "bob", 21, "ana")
    # The host's container answers, but the address stays the friend's own.
    r = await bob.get("/play/bob/lib/x.js?v=1")
    assert r.text == "stream page /play/ana/lib/x.js?v=1"
    assert (await bob.get("/play/ana/")).status_code == 403
    assert (await bob.get("/play/bob/api/health")).status_code == 200
    asked = len(selkies.requests)
    for path in ("api/files", "/api/files", "api//files", "api/health/x", "%61pi/tokens", "api"):
        assert (await bob.get(f"/play/bob/{path}")).status_code == 403, path
    assert (await bob.post("/play/bob/", headers={"Origin": portal.url})).status_code == 403
    assert len(selkies.requests) == asked

    cookie = "; ".join(f"{k}={v}" for k, v in bob.cookies.items())
    url = f"ws://127.0.0.1:{portal.port}/play/bob/api/other?role=controller&slot=1"
    async with connect(url, origin=portal.url, additional_headers={"Cookie": cookie}, proxy=None) as ws:
        assert selkies.requests[-1].path == "/play/ana/api/websockets?role=viewer&slot=2"
        await ws.send("hello")
        assert await ws.recv() == "hello"
        # A friend who plays keeps the console running, even if the host has closed the page.
        portal.sessions.sessions["ana"].last_active = time.monotonic() - 10**6
        await portal.sessions.close_inactive()
        assert set(portal.sessions.sessions) == {"ana", "bob"}
        # And is cut off with it.
        assert (await ana.post("/api/sessions/stop")).status_code == 204
        with pytest.raises(Exception):  # noqa: B017
            while True:
                await asyncio.wait_for(ws.recv(), 5)
    with pytest.raises(InvalidStatus):
        await connect(url, origin=portal.url, additional_headers={"Cookie": cookie}, proxy=None)


async def test_joining_ends_the_own_console(portal, docker, games):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    await play(portal, ana, "ana", 21)
    await play(portal, bob, "bob", 21)
    assert set(docker.containers) == {"emu-portal-user-ana", "emu-portal-user-bob"}
    r = await bob.post("/api/sessions/party", json={"join": "ana"})
    assert r.status_code == 204
    await portal.until(lambda: portal.sessions.sessions["bob"].status == "running")
    assert set(docker.containers) == {"emu-portal-user-ana"} and portal.sessions.sessions["bob"].shares
    # The host turns to another game: the friend is told, and nobody is left behind.
    assert (await play(portal, ana, "ana", 23)).status_code == 202
    assert set(portal.sessions.sessions) == {"ana"} and "bob" in portal.sessions.errors


async def test_host_that_fails_to_start(portal, docker, games):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    docker.fail_start = True
    assert (await ana.post("/api/sessions/play", json={"game_id": 21})).status_code == 202
    await bob.post("/api/sessions/play", json={"game_id": 21, "join": "ana"})
    await portal.until(lambda: not portal.sessions.sessions)
    assert portal.sessions.errors["ana"]


# --- 3DS -------------------------------------------------------------------------------------


def test_nicknames():
    assert n3ds.nickname("marie", "marie") == "marie"
    names = {n3ds.nickname(n, n) for n in ("bo", "bo-", "alexander-one", "alexander-two", "é", "ü")}
    assert len(names) == 6 and all(4 <= len(n) <= 10 for n in names)


def test_3ds_profile(settings):
    seeder = Seeder(settings)
    seeder.seed("ana", "ana", '/roms/My "Game".cci', LaunchOptions(layout="side"), N3DS)
    config = seeder.config_dir("ana", N3DS)
    text = (config / n3ds.CONFIG).read_text()
    assert r'Paths\inserted_cartridge="/roms/My \"Game\".cci"' in text and "layout_option=3" in text
    assert r"profiles\1\button_a=" in text
    number, mac = (config / n3ds.SYSTEM).read_bytes(), (config / n3ds.MAC).read_text()
    # What the player changes stays, and so does their console.
    (config / n3ds.CONFIG).write_text(text.replace("[Layout]", "[Layout]\nswap_screen=true"))
    seeder.seed("ana", "ana", "/roms/b.cci", LaunchOptions(), N3DS)
    text = (config / n3ds.CONFIG).read_text()
    assert "swap_screen=true" in text and "layout_option=3" in text and text.count("inserted_cartridge=") == 1
    assert (config / n3ds.SYSTEM).read_bytes() == number and (config / n3ds.MAC).read_text() == mac
    seeder.seed("bob", "bob", "/roms/b.cci", LaunchOptions(), N3DS)
    assert (seeder.config_dir("bob", N3DS) / n3ds.MAC).read_text() != mac


def test_3ds_saves(settings):
    seeder = Seeder(settings)
    saves, backups = seeder.saves_dir("ana", N3DS), seeder.backups_dir("ana", N3DS)
    save = pack(SAVE_3DS)
    assert current_save(saves, TITLE, N3DS) is None
    assert install(saves, backups, TITLE, N3DS, save) is None
    assert (saves / TITLE / "data/00000001/sys.dat").read_bytes() == b"system"
    assert current_save(saves, TITLE, N3DS) == save  # the same bytes after a round trip
    newer = pack(SAVE_3DS | {f"{TITLE}/data/00000001/sys.dat": b"newer"})
    kept = install(saves, backups, TITLE, N3DS, newer)
    assert (backups / TITLE / kept).read_bytes() == save and current_save(saves, TITLE, N3DS) == newer
    assert not [p for p in (saves / TITLE).iterdir() if p.name != "data"]
    # A game that was only started has nothing saved.
    (saves / TITLE / "data/00000001/sys.dat").unlink()
    assert current_save(saves, TITLE, N3DS) is None
    # Links planted by a game container are not followed.
    (saves / TITLE / "data/00000001/x").symlink_to("/etc/passwd")
    assert current_save(saves, TITLE, N3DS) is None
    title = saves.parent
    title.rename(title.with_name("moved"))
    title.symlink_to("/tmp")
    with pytest.raises(OSError):
        install(saves, backups, TITLE, N3DS, save)


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def test_3ds_uploads():
    save = pack(SAVE_3DS)
    assert normalise_folder(save, TITLE, N3DS) == save
    files = {f"sdmc/title/00040000/{name}": data for name, data in SAVE_3DS.items() if data is not None}
    assert b"system" in normalise_folder(archive(files), TITLE, N3DS)
    for bad, words in (
        (b"nonsense", "zip"),
        (archive({"other/data/x": b"1"}), "no save of this game"),
        (archive({f"{TITLE}/data/00000001/x": b"1"}), "metadata"),
        (archive({f"{TITLE}/data/../../x": b"1"}), "cannot be used"),
        (archive({f"{TITLE}/data/x": bytes(18 * 1024 * 1024)}), "too large"),
    ):
        with pytest.raises(SaveError, match=words):
            normalise_folder(bad, TITLE, N3DS)


async def test_3ds_saves_over_http(portal, settings, games):
    c = await portal.login()
    save = pack(SAVE_3DS)
    r = await c.put("/api/games/26/save", content=save)
    assert r.status_code == 200
    r2 = await c.post("/api/games/26/offline", json={})
    assert r2.content == save and r2.headers["X-Save-Version"] == r.json()["version"]
    listed = (await c.get("/api/saves/games")).json()
    assert [(s["id"], s["name"], s["platform"]) for s in listed] == [(f"3ds/{TITLE}", "kart7.cci", "3ds")]
    r = await c.post("/api/saves/download", json={"games": [f"3ds/{TITLE}"]})
    assert r.content == save and f"{TITLE}.zip" in r.headers["Content-Disposition"]


async def test_3ds_players_are_connected(portal, docker, settings, games):
    from app.lan import LanLink

    ana, bob = await portal.player("ana"), await portal.player("bob")
    await play(portal, ana, "ana", 26)
    await play(portal, bob, "bob", 26, "ana")
    assert docker.creates[-1]["Image"] == settings.azahar_image
    ctl = {n: portal.app.state.orchestrator.seeder.control_dir(n, N3DS) for n in ("ana", "bob")}
    link = LanLink(portal.sessions)
    await link.step()
    (ctl["ana"] / "lan-status").write_text((ctl["ana"] / "lan").read_text().strip() + "\nhost 1\n")
    await link.step()
    lines = [(ctl[n] / "lan").read_text().split() for n in ("ana", "bob")]
    assert lines[0][0] == "host" and lines[1][0] == "join" and lines[1][2] == "emu-portal-user-ana"


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
@pytest.mark.parametrize("helper", [True, False])
def test_3ds_autostart(tmp_path, shell, helper):
    ctl, log, link = tmp_path / "ctl", tmp_path / "log", tmp_path / "azahar-link.so"
    ctl.mkdir()
    program = tmp_path / "usr/bin/azahar"
    program.parent.mkdir(parents=True)
    # Without the helper nothing closes the emulator, so it is ended after a while.
    program.write_text(
        f"#!{sys.executable}\nimport os, sys, time\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + ' ' + os.environ.get('LD_LIBRARY_PATH', '') + '\\n')\n"
        f"while '--room' in sys.argv or {not helper} or not os.path.exists({str(ctl / 'stop')!r}): time.sleep(0.05)\n"
    )
    program.chmod(0o755)
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "AZAHAR_BIN": str(program), "AZAHAR_LINK": str(link), "TARGET_ROM": "/roms/My Game.cci"}
    script = tmp_path / "3ds.sh"
    script.write_text((TEMPLATES / "3ds.sh").read_text().replace('"$ticks" -ge 50', '"$ticks" -ge 5'))
    p = subprocess.Popen([shell, str(script)], env=env, start_new_session=True)
    try:
        end = time.monotonic() + 8
        while not log.exists() or len(log.read_text().splitlines()) < 2:
            assert time.monotonic() < end
            time.sleep(0.05)
        lines = sorted(log.read_text().splitlines())
        assert lines[0].startswith("--room --room-name Emu-Portal --preferred-app any")
        assert lines[1].startswith("-f /roms/My Game.cci") and str(tmp_path / "usr/lib") in lines[1]
        (ctl / "stop").touch()
        p.wait(8)
        assert (ctl / "stopped").exists()
    finally:
        subprocess.run(["pkill", "-KILL", "-s", str(p.pid)], check=False)


def test_save_sizes():
    data = bytes(range(1, 255)) * 1200
    assert len(normalise(data[:296960], None, N64)) == 296960 and normalise(data[:32768], None, GB)
    for console, size in ((N64, 32768), (GB, 4096), (GBA, 2048)):
        with pytest.raises(SaveError):
            normalise(data[:size], None, console)


async def test_new_consoles_are_synced_at_once(portal, settings):
    from app.models import Meta, utcnow

    library = portal.app.state.library
    synced = []

    async def sync():
        synced.append(1)
        async with library.db.session() as db:
            await db.merge(Meta(key="consoles", value=library._consoles()))
            await db.commit()

    library.sync = sync
    async with library.db.session() as db:
        await db.merge(Meta(key="last_sync", value=utcnow().isoformat()))  # as an older version left it
        await db.commit()
    for expected in (1, 1):  # the second start has nothing new
        task = asyncio.create_task(library.run())
        await asyncio.sleep(0.4)
        task.cancel()
        assert len(synced) == expected
