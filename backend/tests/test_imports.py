"""Consoles that an admin adds from RomM."""

import asyncio
import json

import httpx
import pytest
from app import genres
from app.config import Import
from app.consoles import CONSOLES, IMPORTABLE, KNOWN, console_of
from app.main import create_app
from app.models import Game
from app.romm import RommClient, RommError
from test_library_seeder import rom

PLATFORMS = [
    {"id": 9, "slug": "nds", "fs_slug": "nds", "name": "Nintendo DS", "rom_count": 1},
    {"id": 1, "slug": "gbc", "fs_slug": "gbc", "name": "Game Boy Color", "rom_count": 2},
    {"id": 2, "slug": "neo-geo-pocket-color", "fs_slug": "ngpc", "name": "Neo Geo Pocket Color", "rom_count": 3},
    {"id": 3, "slug": "switch", "fs_slug": "switch", "name": "Nintendo Switch", "rom_count": 4},
    {"id": 4, "slug": "snes", "fs_slug": "snes", "name": "Super Nintendo", "rom_count": 5},
    {"id": 5, "slug": "gbc", "fs_slug": "color", "name": "More Color", "rom_count": 1},
]


@pytest.fixture
def romm(portal, settings, tmp_path):
    library = tmp_path / "library"
    for folder in ("gbc", "ngpc", "switch", ".hidden"):
        (library / folder).mkdir(parents=True)
    (library / "gbc" / "Blob DX (World).gbc").write_bytes(b"tetris")
    (library / "gbc" / "Wario (USA).gbc").write_bytes(b"wario")
    (library / "gbc" / "notes.txt").write_bytes(b"x")
    (library / "outside").symlink_to(tmp_path)
    settings.library_dir = library
    settings.romm_url, settings.romm_api_token = "http://romm.internal", "rmm_secret"

    class Fake:
        asked, scans, down = [], [], False

        def handle(self, request):
            if self.down:
                return httpx.Response(500)
            path = request.url.path
            if path == "/api/platforms":
                return httpx.Response(200, json=PLATFORMS)
            if path == "/api/roms":
                i = request.url.params["platform_ids"]
                self.asked.append(i)
                items = {
                    "9": [rom(1, "kart.nds")],
                    "1": [rom(50, "Blob DX (World).gbc", fs_path="roms/gbc") | {"metadatum": {"genres": ["Puzzle", "Action"]}}],
                }.get(i, [])
                return httpx.Response(200, json={"items": items, "total": len(items)})
            if path == "/api/tasks/scan":
                self.scans.append(json.loads(request.read()))
                return httpx.Response(202, json={"task_id": "abc"})
            if path == "/api/tasks/abc":
                return httpx.Response(200, json={"status": "finished", "meta": {}})
            return httpx.Response(404)

    fake = Fake()
    portal.app.state.library.romm = RommClient(settings, httpx.MockTransport(fake.handle))
    return fake


async def consoles(c):
    return (await c.get("/api/admin/consoles")).json()


async def test_what_can_be_added(portal, romm):
    c = await portal.login()
    body = await consoles(c)
    assert [x["id"] for x in body["consoles"]] == list(CONSOLES) and not any(x["imported"] for x in body["consoles"])
    assert body["folders"] == ["gbc", "ngpc", "switch"] and body["error"] is None  # no hidden ones, and none outside
    found = {p["platform"]: p for p in body["available"]}
    assert set(found) == {"gbc", "color", "ngpc", "switch"}  # not the ones that are here
    assert (found["gbc"]["folder"], found["gbc"]["problem"], found["gbc"]["extensions"]) == ("gbc", None, [".gbc"])
    assert "emulator" in found["switch"]["problem"] and found["switch"]["folder"] is None
    romm.down = True
    assert "500" in (await consoles(c))["error"]


async def test_add_play_and_remove(portal, romm, settings):
    c = await portal.login()

    async def add(platform, folder):
        return await c.post("/api/admin/consoles", json={"platform": platform, "folder": folder})

    for platform, folder, status in (
        ("switch", "switch", 409), ("nds", "gbc", 409), ("nothing", "gbc", 409), ("gbc", "../data", 422),
        ("gbc", "outside", 422), ("gbc", "ngpc", 422), ("ngpc", "gbc", 422),
    ):  # fmt: skip
        assert (await add(platform, folder)).status_code == status, (platform, folder)
    assert settings.imported == {} and romm.asked == []
    assert (await add("gbc", "gbc")).status_code == 201
    body = await consoles(c)
    added = body["consoles"][-1]
    assert (added["id"], added["games"], added["folder"], added["imported"], added["reachable"]) == ("gbc", 2, "gbc", True, True)
    assert "already added" in next(p for p in body["available"] if p["platform"] == "color")["problem"]
    assert (await add("color", "gbc")).status_code == 409

    games = {g["file"]: g for g in (await c.get("/api/games")).json()["games"]}
    tetris, wario = games["Blob DX (World).gbc"], games["Wario (USA).gbc"]  # RomM has not found the second one
    assert tetris["id"] == 50 and wario["id"] < 0 and tetris["platform"] == wario["platform"] == "gbc"
    assert tetris["genres"] == ["puzzle", "action"] and tetris["browser"] and not tetris["server"] and tetris["players"] == 1
    assert (await c.get("/api/games/50/rom/x.gbc")).content == b"tetris"
    assert (await c.post("/api/sessions/play", json={"game_id": 50})).status_code == 409
    assert (await c.post("/api/games/50/offline", json={})).status_code == 204
    assert (await c.put("/api/games/50/save?base=", content=b"\1\2" * 64)).status_code == 200
    assert (settings.users_dir / "admin/gbc/saves/Blob DX (World).srm").read_bytes() == b"\1\2" * 64

    assert (await c.delete("/api/admin/consoles/nds")).status_code == 404
    assert (await c.delete("/api/admin/consoles/gbc")).status_code == 204
    assert (await c.delete("/api/admin/consoles/gbc")).status_code == 404
    assert not [g for g in (await c.get("/api/games")).json()["games"] if g["platform"] == "gbc"]
    assert [s["id"] for s in (await c.get("/api/saves/games")).json()] == ["gbc/Blob DX (World)"]  # still there
    assert (await c.post("/api/saves/download", json={"games": ["gbc/Blob DX (World)"]})).content == b"\1\2" * 64


async def test_nothing_changes_if_romm_fails(portal, romm, settings):
    library = portal.app.state.library
    romm.down = True
    with pytest.raises(RommError):
        await library.add_console(IMPORTABLE["gbc"], Import("gbc", "gbc"))
    assert settings.imported == {}
    await library.load_imports()
    assert settings.imported == {}


async def test_kept_through_a_restart(portal, romm, settings):
    await portal.app.state.library.add_console(IMPORTABLE["gbc"], Import("gbc", "gbc"))
    settings.imported = {}
    again = create_app(settings, background=False)
    async with again.router.lifespan_context(again):
        assert settings.imported == {"gbc": Import("gbc", "gbc")}
        assert [g.platform for g in await again.state.library.games()].count("gbc") == 2


async def test_rescan_only_checks_its_own_consoles(portal, romm, settings, monkeypatch):
    monkeypatch.setattr("app.library.SCAN_POLL", 0.02)
    c = await portal.login()

    async def rescan():
        romm.asked.clear()
        romm.scans.clear()
        assert (await c.post("/api/admin/rescan")).status_code == 202
        while (state := (await c.get("/api/admin/status")).json())["rescan"]["running"]:
            await asyncio.sleep(0.02)
        return state

    # The SNES folder is there but empty, as Docker leaves it if the path is wrong.
    state = await rescan()
    assert state["rescans"] == ["Nintendo DS"] and romm.scans == [{"type": "quick", "platforms": [9]}]
    assert set(romm.asked) == {"9", "4"} and state["rescan"]["note"] is None
    await c.post("/api/admin/consoles", json={"platform": "gbc", "folder": "gbc"})
    (settings.library_dir / "gbc" / "Zelda (USA).gbc").write_bytes(b"zelda")
    (settings.library_dir / "ngpc" / "Sonic.ngc").write_bytes(b"not added")
    state = await rescan()
    assert state["rescans"] == ["Nintendo DS", "Game Boy Color"] and romm.scans[0]["platforms"] == [1, 9]
    assert set(romm.asked) == {"9", "4", "1"} and state["rescan"]["added"] == ["Zelda"]
    # With nothing to read, RomM is not asked at all: an empty list would make it scan everything.
    await c.delete("/api/admin/consoles/gbc")
    for file in settings.roms_dir.iterdir():
        file.unlink()
    state = await rescan()
    assert state["rescans"] == [] and romm.scans == [] and "cannot read any" in state["rescan"]["note"]


async def test_only_admins(portal):
    c = await portal.player("bob")
    for call in (c.get("/api/admin/consoles"), c.delete("/api/admin/consoles/gbc")):
        assert (await call).status_code == 403
    assert (await c.post("/api/admin/consoles", json={"platform": "gbc", "folder": "gbc"})).status_code == 403


async def test_games_of_a_console_that_is_gone(portal):
    """An older list can still have them until the next sync."""
    async with portal.app.state.db.session() as db:
        db.add(Game(id=70, name="Old", fs_name="old.gbc", rel_path="old.gbc", status="ready", platform="gbc"))
        await db.commit()
    c = await portal.login()
    assert (await c.get("/api/games")).status_code == 200
    assert (await c.get("/api/games/70/rom/x")).status_code == 404


def test_consoles_have_their_own_file_types():
    seen = [e for c in KNOWN.values() for e in c.extensions]
    assert len(seen) == len(set(seen))
    assert all(console_of(f"x{e}") is c for c in KNOWN.values() for e in c.extensions)
    assert all(len(c) <= 16 for c in KNOWN)  # the column's length
    folders = [f for c in KNOWN.values() for f in (c.profile, c.rules, c.backups)]
    assert len(folders) == len(set(folders)) and "slots" not in folders


def test_romm_genres():
    names = ["Role-playing (RPG)", "Hack and slash/Beat 'em up", "Card & Board Game", "Sport", "Platform", "Whatever", "Arcade"]
    assert genres.from_romm(names) == ["role-playing", "beat 'em up", "board", "sports", "platformer", "action"]
