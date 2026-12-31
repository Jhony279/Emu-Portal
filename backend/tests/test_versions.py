import asyncio

import httpx
import pytest
from app import library as library_module
from app import versions
from app.catalog import Info
from app.library import local_id
from app.models import Game
from app.romm import RommClient
from test_library_seeder import rom


def game(i, platform, name, file, status="ready"):
    return Game(id=i, platform=platform, name=name, fs_name=file, rel_path=file, status=status)


def groups(games, info=None, checksums=None):
    found = versions.group(games, info or {}, checksums or {})
    result = {}
    for g in sorted(games, key=lambda g: found[g.id]["rank"]):
        result.setdefault(found[g.id]["group"], []).append(g.id)
    return sorted(result.values())


def test_same_title_is_one_game():
    assert groups([
        game(1, "gb", "x", "Dr. Mario (World).gb"), game(2, "gb", "y", "Dr. Mario (World) (Rev 1).gb"),
        game(3, "n64", "x", "Dr. Mario (USA).z64"),  # another console
        game(4, "snes", "x", "Legend of Zelda, The - A Link (USA).sfc"), game(5, "snes", "y", "The Legend of Zelda - A Link (J).smc"),
        game(6, "nds", "x", "0168 - Mario Kart DS (U)(SCZ).nds"), game(7, "nds", "y", "Mario Kart DS (E).nds"),
        game(8, "snes", "x", "Super Mario World (USA).sfc"), game(9, "snes", "y", "Super Mario World (USA) - Other Levels.sfc"),
        game(10, "n64", "x", "1080 Snowboarding (USA).z64"),
    ]) == [[2, 1], [3], [4, 5], [6, 7], [8], [9], [10]]  # the latest revision and the USA come first


def test_romm_names_alone_do_not_group():
    # As RomM really names them.
    assert groups([
        game(1, "snes", "Super Street Fighter II", "Street Fighter III - Super Version.smc"),
        game(2, "snes", "Super Street Fighter II", "Super Street Fighter II (USA) (Rev 1).sfc"),
    ]) == [[1], [2]]
    pair = [game(1, "n64", "GoldenEye 007", "007 - GoldenEye (USA).n64"), game(2, "n64", "GoldenEye 007", "GoldenEye 007 (USA).z64")]
    assert groups(pair, {1: Info(cartridge="NGE"), 2: Info(cartridge="NGE")}) == [[1, 2]]
    assert groups(pair, {1: Info(cartridge="NGE"), 2: Info(cartridge="NXX")}) == [[1], [2]]
    # Homebrew that shares a header is not the same game, but identical files are.
    pair = [game(1, "n64", "a", "Doom 2.z64"), game(2, "n64", "b", "Doom TNT.z64")]
    assert groups(pair, {1: Info(content="60D6"), 2: Info(content="60D6")}) == [[1], [2]]
    assert groups(pair, {}, {"Doom 2.z64": "AA", "Doom TNT.z64": "AA"}) == [[1, 2]]


def test_deleted_files_and_shared_names():
    games = [
        game(1, "n64", "GoldenEye 007", "007 - GoldenEye (USA).n64", "missing"), game(2, "n64", "GoldenEye 007", "GoldenEye 007 (USA).z64"),
        game(3, "gb", "Mortal Kombat II", "Mortal Kombat & Mortal Kombat II (USA).gb"), game(4, "gb", "Mortal Kombat II", "Mortal Kombat II (USA).gb"),
        # Gone, and named like two different games: does not make them one.
        game(5, "gb", "Mortal Kombat II", "Tetris (USA).gb", "missing"), game(6, "gb", "Tetris", "Tetris (World).gb"),
        game(7, "gb", "Gone", "Gone (USA).gb", "missing"),
    ]
    assert groups(games) == [[2, 1], [3], [4], [6, 5], [7]]
    names = {i: g["name"] for i, g in versions.group(games, {}, {}).items()}
    assert names[3] == "Mortal Kombat & Mortal Kombat II" and names[4] == "Mortal Kombat II" and names[2] == "GoldenEye 007"


def test_a_playable_finished_rom_comes_first():
    assert groups([
        game(1, "gb", "x", "Tetris (World) (Rev 1).gb", "missing"), game(2, "gb", "x", "Tetris (USA) (Beta).gb"),
        game(3, "gb", "x", "Tetris (Japan).gb"), game(4, "gb", "x", "Tetris (Europe).gb"),
    ]) == [[4, 3, 2, 1]]


def test_names_from_files():
    assert versions.title("Bug's Life, A (USA).z64") == "A Bug's Life"
    assert versions.title("Legend of Zelda, The - Majora's Mask (USA) (Rev 1).n64") == "The Legend of Zelda - Majora's Mask"
    assert versions.title("Mario Kart 7 (USA)-decrypted.cci") == "Mario Kart 7"
    assert versions.title("(untitled).gb") == "(untitled)"
    assert versions.tags("Doom 64 (USA) (Rev 1).z64") == ["USA", "Rev 1"]
    assert versions.tags("Star Fox (U) (V1.2) [!].smc") == ["USA", "V1.2"]


class Romm:
    """RomM with a scan: files only become ROMs once it has run."""

    def __init__(self, portal, settings, status=202):
        self.status, self.busy, self.scans, self.polls, self.listed = status, 0, [], 0, [rom(1, "kart.nds")]
        settings.romm_url, settings.romm_api_token = "http://romm.internal", "rmm_secret"
        portal.app.state.library.romm = RommClient(settings, httpx.MockTransport(self.handle))

    def handle(self, request):
        path = request.url.path
        if path == "/api/platforms":
            return httpx.Response(200, json=[{"id": 9, "slug": "nds", "fs_slug": "nds"}, {"id": 1, "slug": "gbc", "fs_slug": "gbc"}])
        if path == "/api/roms":
            return httpx.Response(200, json={"items": self.listed, "total": len(self.listed)})
        if path == "/api/tasks/scan":
            assert request.method == "POST"
            if self.busy:
                self.busy -= 1
                return httpx.Response(409, json={"detail": "in flight"})
            self.scans.append(request.read())
            return httpx.Response(self.status, json={"task_id": "abc", "status": "queued"})
        if path == "/api/tasks/abc":
            self.polls += 1
            if self.polls == 2:
                return httpx.Response(502)  # one failure is not the end
            if self.polls < 4:
                return httpx.Response(200, json={"status": "started", "meta": {"scan_stats": {"scanned_roms": 1, "total_roms": 2}}})
            self.listed = [rom(1, "kart.nds"), rom(77, "New Game (USA).nds") | {"name": "New: The Game"}]
            return httpx.Response(200, json={"status": "finished", "meta": {"scan_stats": None}})
        return httpx.Response(404)


async def rescan(client):
    assert (await client.post("/api/admin/rescan")).status_code == 202
    assert (await client.post("/api/admin/rescan")).status_code == 409
    steps = set()
    for _ in range(400):
        state = (await client.get("/api/admin/status")).json()["rescan"]
        if not state["running"]:
            return state, steps
        steps.add(state["step"])
        await asyncio.sleep(0.02)
    raise AssertionError(state)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(library_module, "SCAN_POLL", 0.08)


async def games(client):
    return {g["id"]: g for g in (await client.get("/api/games")).json()["games"]}


async def test_rescan_with_romm(portal, settings, quick):
    romm = Romm(portal, settings)
    romm.busy = 2
    c = await portal.login()
    await c.post("/api/admin/sync")
    (settings.roms_dir / "New Game (USA).nds").write_bytes(b"new")
    old = local_id("New Game (USA).nds")
    task = asyncio.create_task(rescan(c))
    while old not in await games(c):
        await asyncio.sleep(0.02)
    # Playable before RomM is done, and by that id after it is.
    await portal.play(c, "admin", old)
    state, steps = await task
    assert state["added"] == ["New: The Game"] and state["error"] is None and state["note"] is None
    assert {"RomM is scanning (1 of 2 files)", "Waiting for a scan that RomM is already running"} <= steps
    assert len(romm.scans) == 1 and b'"platforms":[9]' in romm.scans[0] and b'"quick"' in romm.scans[0]
    listed = await games(c)
    assert old not in listed and listed[77]["version"] == "USA"
    assert (await c.get(f"/api/games/{old}/rom/x.nds")).content == b"new"
    assert (await c.get("/api/games/-5/rom/x.nds")).status_code == 404
    assert (await c.get("/api/sessions")).json()["sessions"][0]["game_id"] == 77


@pytest.mark.parametrize(("status", "why"), [(403, "tasks.run"), (404, "version"), (503, "worker")])
async def test_rescan_without_romms_help(portal, settings, quick, status, why):
    Romm(portal, settings, status)
    c = await portal.login()
    await c.post("/api/admin/sync")
    (settings.roms_dir / "Mario, The (USA).nds").write_bytes(b"new")
    (settings.roms_dir / "kart.sav").write_bytes(b"not a game")
    state, _ = await rescan(c)
    assert state["added"] == ["The Mario"] and why in state["note"] and state["error"] is None
    (settings.roms_dir / "Mario, The (USA).nds").unlink()
    state, _ = await rescan(c)
    assert state["added"] == [] and local_id("Mario, The (USA).nds") not in await games(c)


async def test_only_admins_rescan(portal):
    c = await portal.player("bob")
    assert (await c.post("/api/admin/rescan")).status_code == 403
