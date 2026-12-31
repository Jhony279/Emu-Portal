"""PlayStation and Wii: games on discs, all played on the host's console."""

import os
import subprocess
import sys
import time

import pytest
from app import cartridges, discs, wii
from app.consoles import PSX, WII, console_of
from app.controllers import ports
from app.library import _main_file
from app.models import Game
from app.profiles import Preferences
from app.savefile import SaveError, current_save, install, normalise, normalise_folder, pack
from app.seeder import TEMPLATES, LaunchOptions, Seeder

MARIO = "534d4e45"  # SMNE
SAVE = {f"{MARIO}/data/wiimj2d.sav": b"stars"}


def track(serial="SLUS_005.53", raw=True):
    """The start of a data track, as far as looking up the serial number reads it."""
    data = bytearray(24 * 2048)

    def put(sector, content, at=0):
        data[sector * 2048 + at : sector * 2048 + at + len(content)] = content

    def entry(name, sector, size):
        body = bytes(1) + sector.to_bytes(4, "little") + bytes(4) + size.to_bytes(4, "little") + bytes(18)
        body += bytes([len(name)]) + name
        body += bytes((len(body) + 1) % 2)
        return bytes([len(body) + 1]) + body

    put(16, b"\x01CD001")
    put(16, entry(b"\0", 20, 2048), 156)
    put(20, entry(b"\0", 20, 2048) + entry(b"SYSTEM.CNF;1", 21, 60))
    put(21, f"BOOT = cdrom:\\{serial};1\r\nTCB = 4\r\n".encode())
    if not raw:
        return bytes(data)
    head = b"\0" + b"\xff" * 10 + b"\0" + bytes(3) + b"\x02" + bytes(8)
    return b"".join(head + data[i : i + 2048] + bytes(280) for i in range(0, len(data), 2048))


def cue(*names):
    return "".join(f'FILE "{n}" BINARY\r\n  TRACK 0{i} MODE2/2352\r\n    INDEX 01 00:00:00\r\n' for i, n in enumerate(names, 1))


def wbfs(code="SMNE01", title="NEW SUPER MARIO BROS. Wii"):
    data = bytearray(0x400)
    data[:4], data[8] = b"WBFS", 9
    data[0x200:0x206] = code.encode()
    data[0x218:0x21C] = wii.MAGIC
    data[0x220 : 0x220 + len(title)] = title.encode()
    return bytes(data)


def put_game(folder, *names, serial="SLUS_005.53"):
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / f"{name}.bin").write_bytes(track(serial))
        (folder / f"{name}.cue").write_text(cue(f"{name}.bin"))


@pytest.fixture
async def games(portal, settings):
    settings.max_concurrent_containers = 3
    psx, disc_folder = settings.psx_roms_dir, settings.wii_roms_dir
    put_game(psx / "Saga", "Saga (Disc 1)", "Saga (Disc 2)")
    put_game(psx, "Solo")
    (disc_folder / "SMNE01.wbfs").write_bytes(wbfs())
    files = {31: "Saga/Saga (Disc 1).cue", 32: "Solo.cue", 33: "SMNE01.wbfs"}
    async with portal.app.state.db.session() as db:
        for game_id, rel in files.items():
            db.add(Game(id=game_id, name=rel, fs_name=rel, rel_path=rel, platform=console_of(rel).id, status="ready", size=9))
        await db.commit()


async def play(portal, client, name, game_id, **more):
    r = await client.post("/api/sessions/play", json={"game_id": game_id, **more})
    if r.status_code == 202:
        await portal.until(lambda: name in portal.sessions.sessions and portal.sessions.sessions[name].status == "running")
    return r


def env_of(create):
    return dict(e.split("=", 1) for e in create["Env"])


# --- PlayStation discs ----------------------------------------------------------------------


def test_serials(tmp_path):
    for raw in (True, False):
        (tmp_path / "a.bin").write_bytes(track(raw=raw))
        (tmp_path / "a.cue").write_text(cue("a.bin"))
        assert discs.serial(tmp_path / "a.cue") == "SLUS-00553"
    for text, serial in ((r"NAUTS\SLPS_002.15", "SLPS-00215"), ("SLPS017.83", "SLPS-01783"), ("MAIN.EXE", "")):
        (tmp_path / "a.bin").write_bytes(track(text))
        assert discs.serial(tmp_path / "a.cue") == serial
    (tmp_path / "a.bin").write_bytes(b"")
    assert discs.serial(tmp_path / "a.cue") == "" and cartridges.lookup(tmp_path / "a.cue").players is None


def test_disc_sets(tmp_path):
    put_game(tmp_path, "Saga (Disc 1) v1", "Saga (Disc 2) v1", "Saga (Disc 1) v2", "Other")
    first, second = (tmp_path / f"Saga (Disc {n}) v1.cue" for n in (1, 2))
    assert discs.discs(first) == discs.discs(second) == [first, second]
    assert [discs.leads(p) for p in (first, second, tmp_path / "Saga (Disc 1) v2.cue", tmp_path / "Other.cue")] == [True, False, True, True]
    assert discs.size(first) == 2 * len(track())
    listing = tmp_path / "Saga.m3u"
    listing.write_text(f"#EXTM3U\n{second.name}\n\n{first.name}\ngone.cue\n")
    assert discs.discs(listing) == [second, first] and discs.leads(listing)
    # Only files beside the list count, whatever it says.
    (tmp_path.parent / "secret").write_text("x")
    (tmp_path / "link.bin").symlink_to(tmp_path.parent / "secret")
    listing.write_text("../secret\n/etc/passwd\nlink.bin\n..\n")
    assert discs.discs(listing) == []
    (tmp_path / "Other.cue").write_text(cue("../secret", "link.bin", "Other.bin"))
    assert [f.name for f in discs.files(tmp_path / "Other.cue")] == ["Other.bin"]


def test_main_file():
    files = ["F/Game (Disc 2).cue", "F/Game (Disc 1).cue", "F/Game (Disc 1) more.m3u", "F/Game.m3u"]
    assert _main_file(files, PSX) == "F/Game.m3u" and _main_file(files[:2], PSX) == "F/Game (Disc 1).cue"


async def test_sync_lists_games_not_discs(portal, settings, monkeypatch):
    put_game(settings.psx_roms_dir, "Top (Disc 1)", "Top (Disc 2)")
    put_game(settings.psx_roms_dir / "Folder", "Deep [Disc 1]", "Deep [Disc 2]")
    (settings.psx_roms_dir / "Empty").mkdir()
    big = settings.wii_roms_dir / "Big"
    big.mkdir()
    (big / "SMNE01.wbfs").write_bytes(wbfs())
    (big / "SMNE01.wbf1").write_bytes(bytes(100))
    library = portal.app.state.library
    found = {g.rel_path: g for c in (PSX, WII) for g in library._unlisted(c, set())}
    assert set(found) == {"Top (Disc 1).cue", "Folder/Deep [Disc 1].cue", "Big/SMNE01.wbfs"}
    assert found["Folder/Deep [Disc 1].cue"].size == 2 * len(track())
    assert found["Big/SMNE01.wbfs"].size == len(wbfs()) + 100
    assert not library._unlisted(PSX, {"Top (Disc 1).cue", "Folder/Deep [Disc 1].cue"})
    assert library._disc_name(big / "SMNE01.wbfs", "SMNE01.wbfs", "SMNE01") == "New Super Mario Bros. Wii"
    assert library._disc_name(big / "SMNE01.wbfs", "SMNE01.wbfs", "My name") == "My name"


async def test_psx_on_the_server(portal, docker, settings, games):
    settings.bios_dir.mkdir(parents=True, exist_ok=True)
    (settings.bios_dir / "SCPH1001.bin").write_bytes(bytes(0x80000))
    (settings.bios_dir / "scph5501.bin").write_bytes(b"cut off")
    ana, bob = await portal.player("ana"), await portal.player("bob")
    assert (await play(portal, ana, "ana", 31)).status_code == 202
    env, user = env_of(docker.creates[-1]), settings.users_dir / "ana"
    assert env["TARGET_ROM"] == "/emu-portal/Saga (Disc 1).m3u" and env["TOGETHER"] == "shared"
    assert env["CORE"] == "pcsx_rearmed_libretro.so" and (settings.cores_dir / env["CORE"]).exists()
    assert docker.creates[-1]["Labels"]["emu-portal.game"] == "Saga/Saga (Disc 1).cue"
    listing = (user / "psx-rules/Saga (Disc 1).m3u").read_text()
    assert listing == "/roms/Saga/Saga (Disc 1).cue\n/roms/Saga/Saga (Disc 2).cue\n"
    config = (user / "psx-rules/retroarch.cfg").read_text()
    assert 'input_libretro_device_p1 = "517"' in config and 'input_player1_l2 = "num1"' in config
    assert [f.name for f in (user / "psx/bios").iterdir()] == ["scph1001.bin"]

    # Only the host changes discs, and only to those that there are.
    control = user / "psx/.emu-portal"
    await play(portal, bob, "bob", 31, join="ana")
    assert (control / "controllers").read_text().split() == ["517", "0", "0", "0"]
    for client, disc, status in ((bob, 2, 409), (ana, 3, 409), (ana, 0, 422), (ana, 2, 204)):
        assert (await client.post("/api/sessions/disc", json={"disc": disc})).status_code == status
    assert (control / "disc").read_text() == "2\n"
    seen = next(s for s in (await ana.get("/api/sessions")).json()["sessions"] if s["slug"] == "ana")
    assert (seen["disc"], seen["discs"]) == (2, 2)
    portal.sessions.sessions.clear()
    await portal.sessions.reconcile()
    assert (portal.sessions.sessions["ana"].disc, portal.sessions.sessions["ana"].options.discs) == (2, 2)

    # Another game starts with its first disc, without the old list.
    await play(portal, ana, "ana", 32)
    assert not (control / "disc").exists()
    assert [f.name for f in (user / "psx-rules").glob("*.m3u")] == ["Solo.m3u"]


def test_ports():
    assert ports(PSX, {2, 4}, False, None) == (517, 0, 517)
    assert ports(WII, {3}, False, None) == (0, 1, 0)


async def test_psx_offline(portal, settings, games):
    c = await portal.login()
    listed = (await c.get("/api/games/31/discs")).json()
    assert [d["files"] for d in listed] == [[{"name": f"disc{n}-1.bin", "size": len(track())}] for n in (1, 2)]
    assert 'FILE "disc2-1.bin" BINARY' in listed[1]["cue"] and "Saga" not in listed[1]["cue"]
    assert (await c.get("/api/games/31/discs/2/1")).content == track()
    for path in ("31/discs/3/1", "31/discs/1/2", "31/discs/0/1", "31/discs/1/0", "33/discs", "33/discs/1/1", "1/discs"):
        assert (await c.get(f"/api/games/{path}")).status_code == 404, path
    assert (await portal.client().get("/api/games/31/discs/1/1")).status_code == 401
    assert (await c.post("/api/games/31/offline", json={})).status_code == 204
    settings.offline_psx_max_mb = 0  # goes by the tracks, not by the small .cue
    assert (await c.post("/api/games/31/offline", json={})).status_code == 413


def test_memory_cards():
    card = b"MC" + bytes(range(256)) * 511 + bytes(254)
    assert len(card) == 128 * 1024
    for data in (card, b"123-456-STD" + bytes(3904 - 11) + card, b"\0PMV" + bytes(0x80 - 4) + card):
        assert normalise(data, None, PSX) == card
    with pytest.raises(SaveError):
        normalise(card[:8192], None, PSX)


# --- Wii ---------------------------------------------------------------------------------------


def test_wii_discs(tmp_path):
    path = tmp_path / "a.wbfs"
    path.write_bytes(wbfs())
    info = cartridges.lookup(path)
    assert (info.title, info.players, info.controls[0], info.title_id) == ("New Super Mario Bros. Wii", 4, "sideways", f"00010000{MARIO}")
    path.write_bytes(wbfs("ZZZE99", "A HACK"))
    info = cartridges.lookup(path)
    assert info.title == "A HACK" and info.controls == wii.STYLES and info.players is None
    header = wbfs()[0x200:0x300]
    for data in (header, b"RVZ\x01" + bytes(0x54) + header, b"CISO" + bytes(0x7FFC) + header):
        path.write_bytes(data)
        assert wii.disc(path).id == "SMNE01"
    path.write_bytes(b"WBFS")
    assert wii.disc(path) is None


async def test_wii_on_the_server(portal, docker, settings, games):
    ana, bob = await portal.player("ana"), await portal.player("bob")
    offered = {g["id"]: g for g in (await ana.get("/api/games")).json()["games"]}
    assert (offered[33]["server"], offered[33]["browser"], offered[33]["controls"][0]) == (True, False, "sideways")
    assert (await ana.post("/api/games/33/offline", json={})).status_code == 413
    assert (await ana.post("/api/sessions/play", json={"game_id": 33, "remote": "hat"})).status_code == 422
    await play(portal, ana, "ana", 33)
    assert docker.creates[-1]["Image"] == settings.dolphin_image
    assert env_of(docker.creates[-1])["SELKIES_ENABLE_PLAYER4"] == "true"
    profile = settings.users_dir / "ana/wii"
    remotes = (profile / "dolphin/Config/WiimoteNew.ini").read_text()
    assert remotes.count("Options/Sideways Wiimote = True") == 4 and remotes.count("Source = 1\n") == 1
    await play(portal, bob, "bob", 33, join="ana")
    assert (profile / ".emu-portal/controllers").read_text().split() == ["1", "0", "0", "0"]
    assert (await ana.post("/api/sessions/reset")).status_code == 204
    await play(portal, ana, "ana", 32)
    await play(portal, ana, "ana", 33, remote="nunchuk")
    assert "Extension = Nunchuk" in (profile / "dolphin/Config/WiimoteNew.ini").read_text()
    # A way that this game does not know.
    await play(portal, ana, "ana", 32)
    await play(portal, ana, "ana", 33, remote="classic")
    assert "Extension = Classic" not in (profile / "dolphin/Config/WiimoteNew.ini").read_text()


async def test_wii_saves(portal, settings, games):
    save = pack(SAVE)
    assert normalise_folder(save, MARIO, WII) == save
    with pytest.raises(SaveError, match="Dolphin"):
        normalise_folder(save, "00000000", WII)
    seeder = Seeder(settings)
    saves, backups = seeder.saves_dir("admin", WII), seeder.backups_dir("admin", WII)
    assert install(saves, backups, MARIO, WII, save) is None
    assert current_save(saves, MARIO, WII) == save
    c = await portal.login()
    listed = (await c.get("/api/saves/games")).json()
    assert [(s["id"], s["game_id"]) for s in listed] == [(f"wii/{MARIO}", 33)]
    assert (await c.post("/api/saves/download", json={"games": [f"wii/{MARIO}"]})).content == save
    assert (await c.put("/api/games/33/save", content=pack(SAVE | {f"{MARIO}/data/wiimj2d.sav": b"more"}))).json()["backup"]


FAKE_DOLPHIN = """#!{python}
import os, signal, sys, time
def end(*_):
    open({log!r}, "a").write("saved\\n")
    sys.exit()
signal.signal(signal.SIGTERM, end)
source = open({ini!r}).read().split("Source = ")[1:]
open({log!r}, "a").write(" ".join(sys.argv[1:]) + " | " + " ".join(s[0] for s in source) + " | " + os.environ["LD_PRELOAD"] + "\\n")
while True: time.sleep(0.05)
"""


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
def test_wii_autostart(tmp_path, shell):
    ctl, home, log, link = (tmp_path / n for n in ("ctl", "home", "log", "link.so"))
    program = tmp_path / "bin/dolphin"
    for folder in (ctl, home / "Config", program.parent):
        folder.mkdir(parents=True)
    ini = home / "Config/WiimoteNew.ini"
    ini.write_text(wii.wiimotes("sideways"))
    program.write_text(FAKE_DOLPHIN.format(python=sys.executable, log=str(log), ini=str(ini)))
    program.chmod(0o755)
    (ctl / "controllers").write_text("1 0 1 5\n")
    (ctl / "language").write_text("3")
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "DOLPHIN_BIN": str(program), "DOLPHIN_LINK": str(link), "DOLPHIN_HOME": str(home), "TARGET_ROM": "/roms/My Game.wbfs"}
    p = subprocess.Popen([shell, str(TEMPLATES / "wii.sh")], env=env, start_new_session=True)

    def lines(count):
        end = time.monotonic() + 8
        while not log.exists() or len(log.read_text().splitlines()) < count:
            assert time.monotonic() < end
            time.sleep(0.05)
        return log.read_text().splitlines()

    try:
        first = lines(1)[0]
        assert first.startswith(f"-u {home} -C SYSCONF.IPL.LNG=3 -b -e /roms/My Game.wbfs | 1 1 0 1 0 | ")
        (ctl / "controllers").write_text("0 1 0 5\n")
        time.sleep(0.6)
        assert len(lines(1)) == 1  # the helper does that while the game runs
        (ctl / "language").write_text("\n")
        (ctl / "controllers").write_text("0 1 0 6\n")
        again = lines(3)
        assert again[1] == "saved" and again[2].startswith(f"-u {home} -b -e /roms/My Game.wbfs | 1 0 1 0 0 | ")
        (ctl / "stop").touch()
        p.wait(8)
        assert log.read_text().splitlines()[3:] == ["saved"] and (ctl / "stopped").exists()
    finally:
        subprocess.run(["pkill", "-KILL", "-s", str(p.pid)], check=False)


def test_wii_profile(settings):
    seeder = Seeder(settings)
    seeder.seed("ana", "ana", "/roms/a.wbfs", LaunchOptions(remote="classic", prefs=Preferences(language=3, volume=40)), WII)
    config = seeder.config_dir("ana", WII)
    assert (config / ".emu-portal/language").read_text().strip() == "2"  # German
    assert "Volume = 40" in (config / "dolphin/Config/Dolphin.ini").read_text()
