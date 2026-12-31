"""Saves that are kept in step with a player's RomM account."""

import asyncio
import hashlib
import logging
import re
import stat
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from app import romm_saves
from app.models import RommKey
from sqlalchemy import select

KEY, OTHER = "rmm_" + "a1" * 20, "rmm_" + "b2" * 20
A, B, C, D = (bytes([n]) * 8191 + b"\5" for n in (1, 2, 3, 4))
SYNC = "/api/profile/romm-sync"


class FakeRomm:
    """The saves of RomM 5.4.1: versions by slot, and the same contents only once in each."""

    def __init__(self):
        self.keys = {KEY: 7, OTHER: 8}
        self.scopes = {"me.read", "assets.read", "assets.write"}
        self.rows, self.files, self.posts, self.requests = [], {}, [], 0
        self.down, self.clock = False, datetime(2026, 1, 1, tzinfo=UTC)
        self.on_list = None

    def put(self, data, slot=None, user=7, emulator="mgba", rom=1):
        self.clock += timedelta(minutes=1)
        digest = hashlib.md5(data).hexdigest()
        row = next((r for r in self.rows if slot and (r["slot"], r["content_hash"], r["user"]) == (slot, digest, user)), None)
        if row is None:
            row = {"id": len(self.rows) + 1, "rom_id": rom, "user": user, "slot": slot, "emulator": emulator, "content_hash": digest,
                   "file_size_bytes": len(data), "missing_from_fs": False}  # fmt: skip
            self.rows.append(row)
            self.files[row["id"]] = data
        row["updated_at"] = self.clock.isoformat()
        return row

    def head(self, slot, user=7):
        rows = [r for r in self.rows if r["slot"] == slot and r["user"] == user]
        return self.files[max(rows, key=lambda r: r["updated_at"])["id"]] if rows else None

    async def handle(self, request):
        self.requests += 1
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        assert "cookie" not in request.headers
        user = self.keys.get(request.headers["authorization"].removeprefix("Bearer "))
        if user is None:
            return httpx.Response(401, json={"detail": "Invalid token"})
        path, method = request.url.path, request.method
        needs = "me.read" if path == "/api/users/me" else "assets.write" if method == "POST" else "assets.read"
        if needs not in self.scopes:
            return httpx.Response(403, json={"detail": "Forbidden"})
        if path == "/api/users/me":
            return httpx.Response(200, json={"id": user, "username": f"romm{user}"})
        if path == "/api/saves/identifiers":
            return httpx.Response(200, json=[])
        q = request.url.params
        if path == "/api/saves" and method == "GET":
            if self.on_list:
                await self.on_list()
            return httpx.Response(200, json=[r for r in self.rows if r["user"] == user and r["rom_id"] == int(q["rom_id"])])
        if path == "/api/saves":
            if int(q["rom_id"]) > 100:
                return httpx.Response(404, json={"detail": "no such rom"})
            body = await request.aread()
            boundary = re.search(r"boundary=(\S+)", request.headers["content-type"])[1].encode()
            part = next(p for p in body.split(b"--" + boundary) if b'name="saveFile"' in p)
            data = part.split(b"\r\n\r\n", 1)[1].removesuffix(b"\r\n")
            self.posts.append((q["slot"], data, dict(q)))
            return httpx.Response(200, json=self.put(data, q["slot"], user, q["emulator"], int(q["rom_id"])))
        return httpx.Response(200, content=self.files[int(path.split("/")[3])])


@pytest.fixture
def romm(portal, settings, monkeypatch):
    fake = FakeRomm()
    portal.app.state.settings.romm_url = "http://romm.internal"
    portal.app.state.romm_saves.transport = httpx.MockTransport(fake.handle)
    monkeypatch.setattr(romm_saves, "QUIET", 0.1)
    monkeypatch.setattr(romm_saves, "PAUSE", 0)
    return fake


@pytest.fixture
def file(settings):
    path = settings.users_dir / "admin/config/saves/kart.sav"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


async def connect(c, key=KEY):
    r = await c.put(SYNC, json={"key": key})
    assert r.status_code == 200, r.text
    return r.json()


async def saves(c):
    r = await c.get("/api/games/1/saves")
    assert r.status_code == 200, r.text
    return r.json()


async def contents(c):
    found = {}
    for s in (await saves(c))["saves"]:
        found[s["name"]] = (await c.get(f"/api/games/1/saves/{s['id']}/file")).content
    return found


async def test_key(portal, romm, settings, caplog):
    caplog.set_level(logging.INFO)  # as the portal runs
    c = await portal.login()
    assert (await c.get(SYNC)).json() == {"available": True, "connected": False, "username": None, "error": None, "synced": None}
    for key, words in (("rmm_wrongwrong", "does not know"), ("no\nkey at all", "not a RomM API key")):
        r = await c.put(SYNC, json={"key": key})
        assert r.status_code == 422 and words in r.json()["detail"]
    for scopes in ({"me.read", "assets.read"}, {"me.read", "assets.write"}):
        romm.scopes = scopes
        r = await c.put(SYNC, json={"key": KEY})
        assert r.status_code == 422 and "assets.write" in r.json()["detail"]
    assert not (await c.get(SYNC)).json()["connected"]
    romm.scopes = {"assets.read", "assets.write"}  # enough, the name is only for display
    assert (await connect(c))["username"] is None
    romm.scopes.add("me.read")
    r = await c.put(SYNC, json={"key": f" {KEY} "})
    assert r.json()["username"] == "romm7" and KEY not in r.text
    assert KEY not in (await c.get("/api/profile")).text + (await c.get(SYNC)).text + (await c.get("/api/auth/me")).text
    assert KEY not in caplog.text
    assert not romm.rows
    assert stat.S_IMODE((settings.data_dir / "portal.db").stat().st_mode) == 0o600
    anna = await portal.player("anna")
    assert not (await anna.get(SYNC)).json()["connected"]
    assert not (await c.delete(SYNC)).json()["connected"]
    async with portal.app.state.db.session() as db:
        assert not (await db.scalars(select(RommKey))).all()
    romm.down = True
    r = await c.put(SYNC, json={"key": KEY})
    assert r.status_code == 422 and "cannot be reached" in r.json()["detail"]


async def test_off(portal, romm, file):
    c = await portal.login()
    file.write_bytes(A)
    romm.put(B, "autosave")
    assert await contents(c) == {"Save 1": A} and romm.requests == 0


async def test_back_and_forth(portal, romm, file, settings):
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    await portal.play(c, "admin", 1)
    assert romm.head("Save 1") == A  # it was there before the first sync
    file.write_bytes(B)
    posts = len(romm.posts)
    assert (await saves(c))["romm"] is None and len(romm.posts) == posts  # the game has it open
    await portal.sessions.stop("admin")
    await portal.until(lambda: romm.head("Save 1") == B)
    assert romm.posts[-1][2]["autocleanup"] == "true"
    await saves(c)
    count = len(romm.posts)
    await saves(c)
    assert len(romm.posts) == count  # nothing new
    # Played on in RomM.
    romm.put(C, "Save 1")
    await portal.play(c, "admin", 1)
    assert file.read_bytes() == C and len(romm.posts) == count
    assert B in [p.read_bytes() for p in (settings.users_dir / "admin/save-backups/kart").iterdir()]
    await portal.sessions.stop("admin")


async def test_both_changed(portal, romm, file):
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    await saves(c)
    file.write_bytes(B)
    romm.put(C, "Save 1")
    found = await contents(c)
    assert found == {"Save 1": B, "Save 1 (RomM)": C} and file.read_bytes() == B
    assert romm.head("Save 1") == C and romm.head("Save 1 (2)") == B
    # They stay two.
    rows = len(romm.rows)
    assert await contents(c) == found and len(romm.rows) == rows
    # The same change in both places is none.
    file.write_bytes(D)
    romm.put(D, "Save 1 (2)")
    assert len(await contents(c)) == 2 and len(romm.rows) == rows + 1


async def test_first_time(portal, romm, file):
    c = await portal.login()
    file.write_bytes(A)
    romm.put(B)
    romm.put(C)  # the newest without a slot
    romm.put(D, "autosave")
    romm.put(A, "mine")  # the same as here
    romm.put(b"not a save", "junk")
    await connect(c)
    assert await contents(c) == {"Save 1": A, "From RomM": C, "RomM autosave": D}
    assert not romm.posts  # all of it is there already
    # A save that came without a slot goes back in one, and the original stays.
    wanted = {s["name"]: s["id"] for s in (await saves(c))["saves"]}
    r = await c.put(f"/api/games/1/save?slot={wanted['From RomM']}", content=B)
    assert r.status_code == 200, r.text
    await portal.until(lambda: romm.head("From RomM") == B)
    assert romm.head(None) == C
    # Deleted here: it does not come back, and stays in RomM.
    assert (await c.delete(f"/api/games/1/saves/{wanted['RomM autosave']}")).status_code < 300
    assert "RomM autosave" not in await contents(c) and romm.head("autosave") == D
    romm.put(B[::-1], "autosave")
    assert (await contents(c))["RomM autosave"] == B[::-1]


async def test_offline_play(portal, romm, file):
    c = await portal.login()
    await connect(c)
    romm.put(A, "autosave")
    r = await c.post("/api/games/1/offline", json={})
    assert r.status_code == 200 and r.content == A
    r = await c.put("/api/games/1/save", params={"base": hashlib.sha256(A).hexdigest(), "backup": "true"}, content=B)
    assert r.status_code == 200, r.text
    await portal.until(lambda: romm.head("autosave") == B)


async def test_romm_is_down(portal, romm, file):
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    romm.down = True
    assert "cannot be reached" in (await saves(c))["romm"]
    await portal.play(c, "admin", 1)
    file.write_bytes(B)
    await portal.sessions.stop("admin")
    assert "cannot be reached" in (await c.get(SYNC)).json()["error"]
    romm.down = False
    assert (await saves(c))["romm"] is None and romm.head("Save 1") == B
    view = (await c.get(SYNC)).json()
    assert view["error"] is None and view["synced"]
    romm.keys.clear()  # revoked
    assert "no longer accepts" in (await saves(c))["romm"]


async def test_another_account(portal, romm, file):
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    await saves(c)
    romm.put(C, "Save 1", user=8)
    await connect(c, OTHER)
    # The slot has the same name but nothing to do with the save here.
    assert await contents(c) == {"Save 1": A, "Save 1 (RomM)": C}
    assert romm.head("Save 1", 8) == C and romm.head("Save 1 (2)", 8) == A and romm.head("Save 1", 7) == A


async def test_a_game_starts_meanwhile(portal, romm, file):
    """A list that was asked for before the start does not touch the save the game has opened."""
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    await saves(c)
    romm.put(C, "Save 1")
    waiting, go = asyncio.Event(), asyncio.Event()

    async def hold():
        romm.on_list = None
        waiting.set()
        await go.wait()

    romm.on_list = hold
    listing = asyncio.create_task(c.get("/api/games/1/saves"))
    await waiting.wait()
    start = asyncio.create_task(portal.play(c, "admin", 1))
    await asyncio.sleep(0.2)
    go.set()
    r = await listing
    await start
    assert r.json()["romm"] is None and file.read_bytes() == C
    await portal.sessions.stop("admin")


async def test_too_many(portal, romm, file, monkeypatch):
    monkeypatch.setattr("app.slots.LIMIT", 1)
    c = await portal.login()
    await connect(c)
    file.write_bytes(A)
    await saves(c)
    file.write_bytes(B)
    romm.put(C, "Save 1")
    assert await contents(c) == {"Save 1": B} and romm.head("Save 1") == C  # nothing is lost on either side
