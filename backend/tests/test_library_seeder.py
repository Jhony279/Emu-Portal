import os
import shutil
import signal
import subprocess
import sys
import time
from unittest.mock import AsyncMock
from xml.etree import ElementTree

import httpx
import pytest
import tomlkit
from app.catalog import lookup
from app.library import local_id, locate
from app.romm import RommClient, RommError
from app.seeder import TEMPLATES, Seeder, user_mac
from sqlalchemy import select

from app.models import Game

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


def rom(i, name, **kw):
    return {"id": i, "name": f"Game {i}", "fs_name": name, "fs_path": "roms/nds", "fs_size_bytes": 3,
            "regions": ["USA"], "path_cover_large": f"/assets/romm/resources/roms/9/{i}/big.png?ts=1 2", "files": []} | kw


def fake_romm(portal, roms, status=200):
    seen = []

    def handler(request):
        seen.append(request)
        if status != 200:
            return httpx.Response(status)
        if request.url.path == "/api/platforms":
            return httpx.Response(200, json=[{"id": 9, "slug": "nds", "fs_slug": "nds"}, {"id": 1, "slug": "gbc", "fs_slug": "gbc"}])
        if request.url.path == "/api/roms":
            q = request.url.params
            assert q["platform_ids"] == "9"
            start = int(q["offset"])
            return httpx.Response(200, json={"items": roms[start : start + 2], "total": len(roms)})
        if request.url.path.endswith("big.png"):
            return httpx.Response(200, content=PNG)
        return httpx.Response(404)

    settings = portal.app.state.settings
    settings.romm_url, settings.romm_api_token = "http://romm.internal", "rmm_secret"
    portal.app.state.library.romm = RommClient(settings, httpx.MockTransport(handler))
    return seen


def cartridge(path, code):
    path.write_bytes(b"TITLE".ljust(12, b"\0") + code + bytes(16))


async def test_players_and_genres(portal, settings, tmp_path):
    for code, players in (
        (b"AMCE", 8), (b"A2DE", 4), (b"ASPE", 1),
        (b"BDYE", 6), (b"AWDE", 8),  # incomplete US entries, filled from other regions
        (b"YJBE", 2), (b"YFTE", 1),  # corrected by hand
        (b"####", None), (b"\xff\xfe\x00\x01", None), (b"", None),
    ):
        cartridge(tmp_path / "x.nds", code)
        assert lookup(tmp_path / "x.nds").players == players, code

    cartridge(settings.roms_dir / "kart.nds", b"AMCE")
    cartridge(settings.roms_dir / "mario.nds", b"ASPE")
    c = await portal.login()

    async def games():
        return {g["id"]: g for g in (await c.get("/api/games")).json()["games"]}

    listed = await games()
    assert listed[1]["players"] == 8 and "racing" in listed[1]["genres"]
    assert listed[2]["players"] == 1
    # An archive, and a path outside the ROM folder, are never opened.
    assert [listed[i]["players"] for i in (3, 4)] == [None, None]

    cartridge(settings.roms_dir / "kart.nds", b"ASPE")
    assert (await games())[1]["players"] == 8  # remembered
    fake_romm(portal, [rom(1, "kart.nds")])
    assert (await c.post("/api/admin/sync")).status_code == 200
    assert (await games())[1]["players"] == 1  # read again after a sync


async def test_sync_and_covers(portal, settings):
    (settings.roms_dir / "packed.zip").write_bytes(b"z")
    (settings.roms_dir / "Folder").mkdir()
    (settings.roms_dir / "Folder/inner.nds").write_bytes(b"r")
    seen = fake_romm(portal, [
        rom(10, "kart.nds"), rom(11, "packed.zip"), rom(12, "absent.nds"),
        rom(13, "Folder", files=[{"full_path": "roms/nds/Folder/inner.nds"}]), rom(14, "../../etc/passwd.nds"),
        rom(15, "4 Hacks"), rom(16, "kart.sav"),  # RomM lists these too, but they are not games
    ])
    c = await portal.login()
    assert (await c.post("/api/admin/sync")).json() == {"games": 6}
    assert seen[0].headers["authorization"] == "Bearer rmm_secret"
    r = await c.get("/api/games")
    assert {g["id"]: g["status"] for g in r.json()["games"]} == {
        10: "ready", 11: "archived", 12: "missing", 13: "ready", 14: "missing", local_id("mario.nds"): "ready"}
    assert "romm.internal" not in r.text and "secret" not in r.text
    n = len(seen)
    for _ in range(2):
        cover = await c.get("/api/games/10/cover")
        assert cover.content == PNG and cover.headers["content-type"] == "image/png"
    assert len(seen) == n + 1  # second one came from disk
    assert (await portal.client().get("/api/games/10/cover")).status_code == 401


async def test_changes_in_romm(portal, settings):
    old = rom(10, "kart.nds", metadatum={"genres": ["Puzzle"], "average_rating": 50})
    roms = [old]
    seen = fake_romm(portal, roms)
    c = await portal.login()

    async def look():
        assert (await c.post("/api/admin/sync")).status_code == 200
        game = next(g for g in (await c.get("/api/games")).json()["games"] if g["id"] == 10)
        r = await c.get(f"/api/games/10/cover?v={game['cover']}")
        return game, r, sum(s.url.path.endswith("big.png") for s in seen)

    covers = settings.covers_dir
    before, r, n = await look()
    assert before["genres"] == ["puzzle"] and n == 1  # the ROM is in no table
    [file] = covers.iterdir()
    assert (await look())[0]["cover"] == before["cover"] and [f.name for f in covers.iterdir()] == [file.name]
    # The same path, but RomM has changed the game since.
    roms[0] = old | {"name": "Better Name", "regions": ["Europe"], "metadatum": {"genres": ["Racing"], "average_rating": 90},
                     "path_cover_large": old["path_cover_large"].replace("ts=1 2", "ts=3 4")}  # fmt: skip
    after, r, n = await look()
    assert (after["name"], after["regions"], after["genres"], after["rating"]) == ("Better Name", "Europe", ["racing"], 90)
    assert after["cover"] != before["cover"] and n == 2 and "max-age" in r.headers["cache-control"]
    assert len(list(covers.iterdir())) == 1 and not file.exists()
    # RomM cannot send the next one: the old one stays, and browsers ask again.
    roms[0] = roms[0] | {"path_cover_large": old["path_cover_large"].replace("ts=1 2", "ts=5 6")}
    real, portal.app.state.library.romm.cover = portal.app.state.library.romm.cover, AsyncMock(side_effect=RommError("down"))
    _, r, _ = await look()
    assert r.content == PNG and r.headers["cache-control"] == "no-store"
    portal.app.state.library.romm.cover = real
    _, r, n = await look()
    assert n == 3 and "max-age" in r.headers["cache-control"]


async def test_failed_sync_keeps_the_cache(portal):
    fake_romm(portal, [], status=500)
    with pytest.raises(RommError):
        await portal.app.state.library.sync()
    async with portal.app.state.db.session() as db:
        assert len(list(await db.scalars(select(Game)))) == 4


def test_locate_prefers_plain_rom(tmp_path):
    (tmp_path / "a.zip").touch()
    (tmp_path / "a.nds").touch()
    assert locate(tmp_path, rom(1, "a.zip", files=[{"full_path": "roms/nds/a.nds"}])) == ("a.nds", "ready")


def test_seed_twice_keeps_player_settings(settings):
    seeder = Seeder(settings)
    seeder.seed("ana", "Ana", "/roms/kart.nds")
    config = seeder.config_dir("ana")
    file = config / ".config/melonDS/melonDS.toml"
    doc = tomlkit.parse(file.read_text())
    assert doc["Instance0"]["SaveFilePath"] == "/config/saves"
    assert doc["Instance0"]["Firmware"]["MAC"] == user_mac("ana") != user_mac("bob")
    assert doc["Instance0"]["Firmware"]["OverrideSettings"] is True
    assert doc["Instance0"]["Keyboard"]["A"] == 0x58 and doc["Instance0"]["Joystick"]["A"] == 1
    assert doc["Emu"]["ExternalBIOSEnable"] is False

    doc["Instance0"]["Keyboard"]["A"] = 99
    doc["Instance0"]["Joystick"]["A"] = 42
    doc["Instance0"]["Firmware"]["Username"] = "Zed"
    doc["Instance0"]["SaveFilePath"] = "/elsewhere"
    file.write_text(tomlkit.dumps(doc))
    autostart = config / ".config/labwc/autostart"
    autostart.write_text("evil")
    autostart.chmod(0o400)
    settings.bios_dir.mkdir(parents=True)
    for name, size in (("bios7.bin", 0x4000), ("bios9.bin", 0x1000), ("firmware.bin", 0x40000)):
        (settings.bios_dir / name).write_bytes(b"x" * size)
    seeder.control_dir("ana").joinpath("stop").touch()

    seeder.seed("ana", "Ana", "/roms/mario.nds")
    doc = tomlkit.parse(file.read_text())
    assert doc["Instance0"]["Keyboard"]["A"] == 99 and doc["Instance0"]["Joystick"]["A"] == 42
    assert doc["Instance0"]["Firmware"]["Username"] == "Zed"
    assert doc["Instance0"]["SaveFilePath"] == "/config/saves"
    assert doc["Emu"]["ExternalBIOSEnable"] is True and doc["DS"]["FirmwarePath"] == "/config/bios/firmware.bin"
    rules = ElementTree.parse(seeder.rules_dir("ana") / "labwc/rc.xml")
    assert [(a.get("type"), a.findtext("decor")) for a in rules.iter("application")] == [("normal", "no")]
    assert "evil" not in autostart.read_text() and not seeder.control_dir("ana").joinpath("stop").exists()

    (config / "bios/firmware.bin").write_bytes(b"y" * 0x40000)  # settings melonDS wrote back
    file.write_text("not [valid toml")
    seeder.seed("ana", "Ana", "/roms/mario.nds")
    assert (config / "bios/firmware.bin").read_bytes()[:1] == b"y"
    assert tomlkit.parse(file.read_text())["Instance0"]["Joystick"]["A"] == 1
    assert file.with_name("melonDS.toml.broken").exists()


FAKE_MELON = """#!{python}
import signal, sys, time, pathlib
log = pathlib.Path({log!r})
def on_int(*_):
    time.sleep(0.3)  # writing the save
    log.open("a").write("saved\\n")
    sys.exit(0)
time.sleep(0.3)  # no handler yet, as while melonDS is loading
signal.signal(signal.SIGINT, on_int)
log.open("a").write("start " + sys.argv[1] + "\\n")
if pathlib.Path({log!r} + ".close").exists():
    pathlib.Path({log!r} + ".close").unlink()
    sys.exit(0)
time.sleep(60)
"""


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
@pytest.mark.parametrize("how", ["file", "term", "term-group"])
def test_autostart(tmp_path, shell, how):
    log, melon, ctl = tmp_path / "log", tmp_path / "melonDS", tmp_path / "ctl"
    ctl.mkdir()
    melon.write_text(FAKE_MELON.format(python=sys.executable, log=str(log)))
    melon.chmod(0o755)
    (tmp_path / "log.close").touch()  # the player closes melonDS once
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "MELONDS_BIN": str(melon), "TARGET_ROM": "/roms/My Game (U).nds"}
    p = subprocess.Popen([shell, shutil.copy(TEMPLATES / "autostart.sh", tmp_path)], env=env, start_new_session=True)
    try:
        end = time.monotonic() + 10
        while not log.exists() or log.read_text().count("start") < 2:
            assert time.monotonic() < end
            time.sleep(0.05)
        assert (ctl / "running").exists() and not (ctl / "stopped").exists()
        if how == "file":
            (ctl / "stop").touch()
        elif how == "term":
            p.terminate()
        else:
            os.killpg(p.pid, signal.SIGTERM)
        p.wait(8)
        assert log.read_text().splitlines() == ["start /roms/My Game (U).nds"] * 2 + ["saved"]
        assert (ctl / "stopped").exists()
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)


# The instructions around the packet age limit in melonDS 1.1's LAN::ProcessLAN.
LIMIT = bytes.fromhex("448d6df00f1f840000000000")
FIXED = bytes.fromhex("448dadd4feffff0f1f440000")
AFTER = bytes.fromhex("4c8b30498b4e108b1139d572094139d5")


@pytest.mark.parametrize("shell", [s for s in (os.environ.get("TEST_DASH"), "/bin/sh") if s])
@pytest.mark.parametrize(("body", "setting", "fixed"), [
    (LIMIT + AFTER, "true", True),
    (LIMIT + AFTER, "false", False),
    (LIMIT, "true", False),  # another build
    ((LIMIT + AFTER) * 2, "true", False),  # ambiguous
])
def test_lan_fix(tmp_path, shell, body, setting, fixed):
    ctl, melon, ran = tmp_path / "ctl", tmp_path / "melonDS", tmp_path / "ran"
    ctl.mkdir()
    program = f'#!/bin/sh\necho "$0" > "{ran}"\ntouch "{ctl}/stop"\nexit\n'.encode()
    original = program + b"\x00\xff\n" + body + b"\x00tail"
    melon.write_bytes(original)
    melon.chmod(0o755)
    env = os.environ | {"EMU_PORTAL_CTL": str(ctl), "MELONDS_BIN": str(melon), "TARGET_ROM": "/roms/a.nds",
                        "EMU_PORTAL_TMP": str(tmp_path / "tmp"), "MELONDS_LAN_FIX": setting}
    subprocess.run([shell, str(TEMPLATES / "autostart.sh")], env=env, timeout=10, check=True)
    copy = tmp_path / "tmp/emu-portal/melonDS"
    assert ran.read_text().strip() == str(copy if fixed else melon)
    assert melon.read_bytes() == original  # never modified in place
    if fixed:
        assert copy.read_bytes() == original.replace(LIMIT, FIXED)
