import io
import random
import sqlite3
import zipfile

import pytest
import tomlkit
from app import wifi
from app.catalog import lookup
from app.db import Database
from app.library import _added, _rating
from app.models import Game, Meta
from app.savefile import SaveError, normalise
from app.seeder import LaunchOptions, Seeder
from sqlalchemy import select

DNS = "178.62.43.212"
PACKED = bytes([178, 62, 43, 212])


def cartridge(path, code, revision=0, body=b""):
    path.write_bytes(b"TITLE".ljust(12, b"\0") + code + b"01" + bytes(12) + bytes([revision, 0]) + body)


def window(settings, slug):
    path = settings.users_dir / slug / "config/.config/melonDS/melonDS.toml"
    return tomlkit.parse(path.read_text())["Instance0"]["Window0"]


def points(data, start=1536):
    return [data[start + i * 256 : start + (i + 1) * 256] for i in range(3)]


def sealed(ap):
    return wifi.crc16(ap[:0xFE]) == int.from_bytes(ap[0xFE:], "little")


# --- screen layout ---------------------------------------------------------------------


def test_layouts(settings):
    seeder = Seeder(settings)
    for layout, wanted in (("side", (2, 0)), ("stacked", (1, 0)), ("main", (2, 1))):
        seeder.prepare("ann", "ann", LaunchOptions(layout=layout))
        w = window(settings, "ann")
        assert (w["ScreenLayout"], w["ScreenSizing"], w["ScreenSwap"]) == (*wanted, False)
    seeder.prepare("ann", "ann")  # no choice: left alone
    assert window(settings, "ann")["ScreenSizing"] == 1


async def test_options_reach_the_profile(portal, settings, docker):
    cartridge(settings.roms_dir / "kart.nds", b"AMCE")
    cartridge(settings.roms_dir / "mario.nds", b"A2DE")
    c = await portal.login()
    wfc = settings.users_dir / "admin/config/.config/melonDS/wfcsettings.bin"

    async def play(game, **options):
        r = await c.post("/api/sessions/play", json={"game_id": game} | options)
        assert r.status_code == 202, r.text
        await portal.until(lambda: portal.sessions.sessions["admin"].status == "running" and portal.sessions.sessions["admin"].game_id == game)

    await play(2, layout="stacked", online=True)
    assert window(settings, "admin")["ScreenLayout"] == 1
    assert not wfc.exists()  # New Super Mario Bros. had no online play
    await play(1, layout="main", online=True)
    assert points(wfc.read_bytes())[0][0xC8:0xD0] == PACKED + bytes(4)
    await play(2)
    assert points(wfc.read_bytes())[0][0xC8:0xCC] == PACKED  # other games leave it
    await play(1, online=False)
    assert points(wfc.read_bytes())[0][0xC8:0xD0] == bytes(8)
    assert (await c.post("/api/sessions/play", json={"game_id": 1, "layout": "sideways"})).status_code == 422


# --- Wi-Fi settings --------------------------------------------------------------------


def test_default_wifi_settings():
    data = wifi.default_settings()
    assert len(data) == wifi.SETTINGS_SIZE == 2304
    first, *rest = points(data)
    assert first[0x40:0x48] == b"melonAP\0" and first[0xE7] == 0
    assert all(ap[0xE7] == 0xFF for ap in rest) and all(sealed(ap) for ap in points(data))
    assert wifi.crc16(b"123456789") == 0xBB3D  # the published CRC-16/ARC check value


def test_dns_keeps_everything_else():
    data = bytearray(wifi.default_settings())
    data[1536 + 0xF0 : 1536 + 0xF6] = b"WFC-ID"
    data = bytes(data)
    on = wifi.with_dns(data, 1536, DNS, None)
    changed = {i - 1536 for i in range(len(data)) if data[i] != on[i]}
    assert changed <= {0xC8, 0xC9, 0xCA, 0xCB, 0xFE, 0xFF} and sealed(points(on)[0])
    off = wifi.with_dns(on, 1536, None, DNS)
    assert points(off)[0][:0xFE] == points(data)[0][:0xFE]
    # DNS typed in by the player is not removed.
    assert wifi.with_dns(on, 1536, None, None) == on
    assert wifi.with_dns(on, 1536, None, "1.2.3.4") == on


def test_real_firmware(settings, tmp_path):
    settings.bios_dir.mkdir(parents=True)
    firmware = bytearray(random.Random(1).randbytes(0x40000))
    firmware[0x20:0x22] = (0x3FE00 // 8).to_bytes(2, "little")
    start = 0x3FE00 - 0x400
    home = bytearray(256)
    home[0x40:0x44] = b"HOME"
    firmware[start : start + 768] = home + wifi._empty() + wifi._empty()
    for name, data in (("bios7.bin", bytes(0x4000)), ("bios9.bin", bytes(0x1000)), ("firmware.bin", firmware)):
        (settings.bios_dir / name).write_bytes(data)
    seeder = Seeder(settings)
    seeder.prepare("ann", "ann", LaunchOptions(online=True))
    own = (settings.users_dir / "ann/config/bios/firmware.bin").read_bytes()
    a, b, c = points(own, start)
    assert a == home  # the console's own network stays
    assert b[0x40:0x47] == b"melonAP" and b[0xC8:0xCC] == PACKED and sealed(b)
    assert own[:start] == firmware[:start] and own[start + 768 :] == firmware[start + 768 :]
    assert (settings.bios_dir / "firmware.bin").read_bytes() == firmware  # shared copy untouched


def test_wfc_dns_setting(settings):
    kind = type(settings)
    assert kind(wfc_dns="off").wfc_dns == "" and kind(wfc_dns="1.2.3.4").wfc_dns == "1.2.3.4"
    for bad in ({"wfc_dns": "example.com"}, {"romm_public_url": "javascript:alert(1)"}):
        with pytest.raises(ValueError):
            kind(**bad)


# --- badges and versions ---------------------------------------------------------------


def test_catalog(tmp_path):
    rom = tmp_path / "x.nds"
    for code, multi, single, online, size in (
        (b"AMCE", 8, 8, True, 262144), (b"A2DE", 4, 4, False, 8192), (b"ASME", 1, 4, False, 8192),
        (b"ADAE", 8, 1, True, 524288), (b"AMCZ", 8, 8, True, None), (b"QQQQ", None, None, False, None),
    ):
        cartridge(rom, code, revision=5)
        info = lookup(rom)
        assert (info.multi_card, info.download_play, info.online, info.save_size) == (multi, single, online, size), code
        assert info.revision == 5 and info.code == code.decode()


async def test_library_details(portal, settings):
    settings.romm_public_url = "https://romm.example.com"
    cartridge(settings.roms_dir / "kart.nds", b"AMCE", 0, b"stock")
    cartridge(settings.roms_dir / "mario.nds", b"AMCE", 1, b"hacked")
    c = await portal.login()
    assert (await c.get("/api/games")).json()["games"][0]["crc32"] is None
    before = (await c.get("/api/sessions")).json()["library"]
    library = portal.app.state.library
    await library.update_checksums()
    assert (await c.get("/api/sessions")).json()["library"] == before + 1  # browsers reload the list
    body = (await c.get("/api/games")).json()
    games = {g["id"]: g for g in body["games"]}
    assert games[1]["revision"] == 0 and games[2]["revision"] == 1
    assert len(games[1]["crc32"]) == 8 and games[1]["crc32"] != games[2]["crc32"]
    assert games[4]["crc32"] is None  # outside the ROM folder
    assert body["bios_ready"] is False and body["online_ready"] is True
    assert body["romm_play"]["nds"] == "https://romm.example.com/rom/{id}/ejs"

    # Unchanged files are not read again; changed ones are.
    old, reads = games[1]["crc32"], []
    real = library._checksum
    library._checksum = lambda rel, known: reads.append((rel, real(rel, known) is known)) or real(rel, known)
    cartridge(settings.roms_dir / "kart.nds", b"AMCE", 0, b"another body")
    await library.update_checksums()
    assert dict(reads)["mario.nds"] is True and dict(reads)["kart.nds"] is False
    assert library.checksums["kart.nds"] != old


# --- save uploads ----------------------------------------------------------------------

RAW = bytes(range(1, 255)) * 40
RAW = RAW[:8192]
DSV = b"|<--Snip above here to create a raw sav by excluding this DeSmuME savedata footer:" + bytes(24) + b"|-DESMUME SAVE-|"


def test_save_formats():
    for data in (RAW, RAW + DSV, b"ARDS000000000001" + bytes(484) + RAW, RAW + b"\xff" * 8192, RAW + bytes(516096), RAW * 4):
        assert normalise(data, 8192) == RAW
    assert normalise(RAW, None) == RAW
    for data, expected in (
        (b"", 8192), (b"\xff" * 8192, 8192), (RAW[:512], 8192), (RAW + RAW[::-1], 8192), (RAW[:5000], None),
        (b"PK\x03\x04" + RAW, 8192), (b"MELN" + RAW, 8192), (RAW, 0), (RAW + b"|-DESMUME SAVE-|", 8192),
    ):
        with pytest.raises(SaveError):
            normalise(data, expected)


async def test_upload(portal, settings, docker):
    cartridge(settings.roms_dir / "kart.nds", b"A2DE")
    c = await portal.login()
    folder = settings.users_dir / "admin"
    target = folder / "config/saves/kart.sav"
    r = await c.put("/api/games/1/save", content=RAW + DSV)
    assert r.json()["backup"] is None and target.read_bytes() == RAW
    assert (await c.put("/api/games/1/save", content=RAW)).json()["backup"] is None  # already the same

    newer = RAW[::-1]
    backup = (await c.put("/api/games/1/save", content=newer)).json()["backup"]
    assert target.read_bytes() == newer
    assert (folder / "save-backups/kart" / backup).read_bytes() == RAW
    names = set(zipfile.ZipFile(io.BytesIO((await c.post("/api/saves/download", json={"games": ["kart"], "backups": True})).content)).namelist())
    assert names == {"kart.sav", f"backups/kart/{backup}"}

    r = await c.put("/api/games/1/save", content=RAW[:512])
    assert r.status_code == 422 and "8 KB" in r.json()["detail"]
    assert (await c.put("/api/games/1/save", content=b"x" * (18 << 20))).status_code == 413
    assert (await c.put("/api/games/99/save", content=RAW)).status_code == 404
    assert (await c.put("/api/games/3/save", content=RAW)).status_code == 404  # archived
    assert (await c.put("/api/games/1/save", content=RAW, headers={"origin": "https://evil.example"})).status_code == 403
    assert (await portal.client().put("/api/games/1/save", content=RAW)).status_code == 401
    assert target.read_bytes() == newer

    # Not while that game runs, but fine while another one does.
    await portal.play(c, "admin", 1)
    assert (await c.put("/api/games/1/save", content=RAW)).status_code == 409
    assert (await c.post("/api/sessions/stop")).status_code == 204
    await portal.play(c, "admin", 2)
    assert (await c.put("/api/games/1/save", content=RAW)).status_code == 200


async def test_upload_does_not_follow_links(portal, settings, tmp_path):
    cartridge(settings.roms_dir / "kart.nds", b"A2DE")
    c = await portal.login()
    secret = tmp_path / "secret"
    secret.write_bytes(b"secret")
    saves = settings.users_dir / "admin/config/saves"
    saves.mkdir(parents=True, exist_ok=True)
    (saves / "kart.sav").symlink_to(secret)
    assert (await c.put("/api/games/1/save", content=RAW)).status_code == 500
    (saves / "kart.sav").unlink()
    saves.rmdir()
    saves.symlink_to(tmp_path)
    assert (await c.put("/api/games/1/save", content=RAW)).status_code == 500
    assert secret.read_bytes() == b"secret" and not (tmp_path / "kart.sav").exists()


async def test_backups_are_limited(portal, settings):
    cartridge(settings.roms_dir / "kart.nds", b"A2DE")
    c = await portal.login()
    for i in range(24):
        r = await c.put("/api/games/1/save", content=bytes([i]) + RAW[1:])
        assert r.status_code == 200
    kept = sorted((settings.users_dir / "admin/save-backups/kart").glob("*.sav"))
    assert [p.read_bytes()[0] for p in kept] == list(range(3, 23))


# --- play history ----------------------------------------------------------------------


async def test_play_history(portal, settings, docker):
    settings.max_concurrent_containers = 5
    admin, ann = await portal.login(), await portal.player("ann")

    async def games(c):
        return {g["id"]: g for g in (await c.get("/api/games")).json()["games"]}

    first = (await admin.get("/api/sessions")).json()["library"]
    for c, name, game in ((admin, "admin", 1), (ann, "ann", 1), (ann, "ann", 2), (ann, "ann", 1)):
        await c.post("/api/sessions/play", json={"game_id": game})
        await portal.until(lambda: portal.sessions.sessions[name].status == "running" and portal.sessions.sessions[name].game_id == game)
    await portal.until(lambda: portal.app.state.hub.library >= first + 4)
    mine, hers = await games(admin), await games(ann)
    assert [(mine[i]["my_plays"], hers[i]["my_plays"]) for i in (1, 2)] == [(1, 2), (0, 1)]
    assert [(mine[i]["players_here"], mine[i]["plays_here"]) for i in (1, 2, 3)] == [(2, 3), (1, 1), (0, 0)]
    assert mine[2]["my_last_played"] is None and hers[1]["my_last_played"] > hers[2]["my_last_played"]

    # A launch that fails is not a play, and a deleted user's plays go with them.
    docker.fail_start = True
    await admin.post("/api/sessions/play", json={"game_id": 2})
    await portal.until(lambda: "admin" not in portal.sessions.sessions)
    assert (await games(admin))[2]["my_plays"] == 0
    users = (await admin.get("/api/admin/users")).json()
    ann_id = next(u["id"] for u in users if u["username"] == "ann")
    assert (await admin.delete(f"/api/admin/users/{ann_id}")).status_code == 200
    assert (await games(admin))[1]["players_here"] == 1


async def test_old_database(settings):
    """A library cached before ratings existed is kept, and synced again at once."""
    settings.data_dir.mkdir(parents=True)
    old = sqlite3.connect(settings.data_dir / "portal.db")
    old.executescript("""
        CREATE TABLE games (id INTEGER NOT NULL PRIMARY KEY, name TEXT NOT NULL, fs_name TEXT NOT NULL, rel_path TEXT NOT NULL,
            size INTEGER NOT NULL, status VARCHAR(16) NOT NULL, regions TEXT NOT NULL, cover_path TEXT NOT NULL);
        CREATE TABLE meta (key VARCHAR(64) NOT NULL PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO games VALUES (1, 'Kart', 'kart.nds', 'kart.nds', 3, 'ready', '', '');
        INSERT INTO meta VALUES ('last_sync', '2026-12-28T00:00:00+00:00'), ('other', 'kept');
    """)
    old.close()
    for _ in range(2):
        db = Database(settings)
        await db.create()
        async with db.session() as session:
            game = await session.get(Game, 1)
            assert (game.name, game.rating, game.added) == ("Kart", None, None)
            keys = set(await session.scalars(select(Meta.key)))
            assert keys == {"other"} or "last_sync" in keys
            await session.merge(Meta(key="last_sync", value="new"))
            await session.commit()
        await db.close()
    assert "last_sync" in keys  # only cleared the first time


def test_romm_details():
    assert _rating({"metadatum": {"average_rating": 84.5}}) == 84.5
    assert [_rating(r) for r in ({}, {"metadatum": None}, {"metadatum": {"average_rating": None}})] == [None] * 3
    assert _added({"created_at": "2026-12-01T10:00:00"}) == _added({"created_at": "2026-12-01T10:00:00+00:00"})
    assert _added({}) is None and _added({"created_at": "soon"}) is None
