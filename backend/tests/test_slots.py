"""Several saves for one game."""

import asyncio
import os

import pytest
from app import n3ds, slots
from app.consoles import N3DS, NDS
from app.savefile import SaveChanged, SaveError, version
from app.slots import NEW, NoSuchSave, Slots
from test_new_consoles import games, play  # noqa: F401

JPEG = b"\xff\xd8\xff\xc0\x00\x11\x08\x00\x78\x00\xa0\x03" + bytes(12)
A, B, C = (bytes([n]) * 8191 + b"\5" for n in (1, 2, 3))


@pytest.fixture
def one(tmp_path):
    (tmp_path / "config/saves").mkdir(parents=True)
    return Slots(tmp_path / "slots", tmp_path / "config/saves", tmp_path / "backups", "kart", NDS)


def names(s):
    return [(x["name"], x["active"], x["modified"] is not None) for x in s.list()]


def test_switching(one):
    file = one.saves / "kart.sav"
    assert one.list() == []
    file.write_bytes(A)
    os.utime(file, (1e9, 1e9))
    assert names(one) == [("Save 1", True, True)]  # the save from before there were several
    first = one.active()
    second = one.select(NEW)
    assert not file.exists() and names(one) == [("Save 2", True, False), ("Save 1", False, True)]
    file.write_bytes(B)
    assert one.select(first) == first and file.read_bytes() == A and file.stat().st_mtime == 1e9
    assert one.read(second) == B and one.read(first) == A
    assert one.select(None) == first  # the one used last
    # A new one that was never saved in goes away by itself.
    one.select(NEW)
    one.select(second)
    assert file.read_bytes() == B and [n for n, *_ in names(one)] == ["Save 2", "Save 1"]
    with pytest.raises(NoSuchSave):
        one.select("nothing")
    assert file.read_bytes() == B
    assert not list(one.backups.glob("**/*")) and not list(one.folder.glob(".*"))


@pytest.mark.parametrize("fails", ["install", "_store", "unlink"])
def test_a_switch_that_was_cut_off(one, monkeypatch, fails):
    """Wherever the portal stops, both saves are there afterwards and belong to the right name."""
    file = one.saves / "kart.sav"
    file.write_bytes(A)
    first = one.active()
    second = one.add(B, "Second")
    calls = 0

    def broken(*args, **kw):
        nonlocal calls
        calls += 1
        if fails == "_store" and calls == 1:
            return real(one, *args)
        raise KeyboardInterrupt

    if fails == "install":
        monkeypatch.setattr(slots, "install", broken)
    elif fails == "_store":
        real = Slots._store
        monkeypatch.setattr(one, "_store", broken)
    else:
        monkeypatch.setattr(slots.Path, "unlink", broken)
    with pytest.raises(KeyboardInterrupt):
        one.select(second)
    monkeypatch.undo()
    assert {x["name"]: one.read(x["id"]) for x in one.list()} == {"Save 1": A, "Second": B}
    one.select(first)
    assert file.read_bytes() == A
    one.select(second)
    assert file.read_bytes() == B


def test_folders(tmp_path):
    saves = tmp_path / "3ds" / n3ds.SAVES
    (saves / "00030800/data").mkdir(parents=True)
    s = Slots(tmp_path / "slots", saves, tmp_path / "backups", "00030800", N3DS)
    meta, data = saves / "00030800/data/00000001.metadata", saves / "00030800/data/00000001/save.bin"
    meta.write_bytes(b"m")
    assert s.list() == []  # only started so far
    data.parent.mkdir()
    data.write_bytes(A)
    first = s.active()
    assert s.list()[0]["size"] == len(A) + 1
    s.select(NEW)
    assert not (saves / "00030800/data").exists() and s.list()[0]["modified"] is None
    data.parent.mkdir(parents=True)
    data.write_bytes(B)
    meta.write_bytes(b"n")
    s.select(first)
    assert data.read_bytes() == A and meta.read_bytes() == b"m"


def test_write_delete_and_limit(one, monkeypatch):
    file = one.saves / "kart.sav"
    one.write(None, A, None, True)
    first = one.active()
    second = one.add(B, "")
    one.write(second, C, version(B), True)  # going on offline with one that is not active any more
    assert one.read(second) == C and file.read_bytes() == A
    with pytest.raises(SaveChanged):
        one.write(second, A, version(B), True)
    one.set_picture(second, JPEG)
    one.delete(second)
    assert not one.picture(second).exists() and len(list((one.backups / "kart").iterdir())) == 2
    one.delete(first)
    assert not file.exists() and one.list() == []
    with pytest.raises(NoSuchSave):
        one.write(first, A, None, True)
    monkeypatch.setattr(slots, "LIMIT", 2)
    one.write(None, A, None, True)
    one.add(B, "")
    with pytest.raises(SaveError):
        one.select(NEW)
    assert file.read_bytes() == A and len(one.list()) == 2


async def saves(c, game=1):
    r = await c.get(f"/api/games/{game}/saves")
    assert r.status_code == 200, r.text
    return r.json()["saves"]


async def test_on_the_server(portal, settings, docker):
    c = await portal.login()
    file = settings.users_dir / "admin/config/saves/kart.sav"

    async def play(save=None):
        r = await c.post("/api/sessions/play", json={"game_id": 1, "save": save})
        assert r.status_code == 202, r.text
        await portal.until(lambda: "admin" in portal.sessions.sessions and portal.sessions.sessions["admin"].status == "running")
        return (await c.get("/api/sessions")).json()["sessions"][0]["save"]

    first = await play()
    file.write_bytes(A)
    started = len(docker.creates)
    assert await play(first) == first and len(docker.creates) == started  # goes on
    # It is in use, so it cannot be deleted. Others can be added.
    assert (await c.delete(f"/api/games/1/saves/{first}")).status_code == 409
    second = await play(NEW)
    assert second != first and len(docker.creates) == started + 1 and not file.exists()
    file.write_bytes(B)
    assert (await c.post("/api/sessions/stop")).status_code == 204
    listed = {g["id"]: g["my_saves"] for g in (await c.get("/api/games")).json()["games"]}
    assert listed[1] == 2 and listed[2] == 0
    assert await play(first) == first and file.read_bytes() == A
    # After a restart of the portal, the game still knows its save.
    portal.sessions.sessions.clear()
    await portal.sessions.reconcile()
    assert portal.sessions.sessions["admin"].save == first
    await c.post("/api/sessions/stop")
    await c.post("/api/sessions/play", json={"game_id": 1, "save": "gone"})
    await portal.until(lambda: "admin" not in portal.sessions.sessions)
    assert (await c.get("/api/sessions")).json()["error"] == "That save is no longer there." and file.read_bytes() == A


async def test_in_the_browser(portal, settings):
    c = await portal.login()

    async def start(save=None):
        return await c.post("/api/games/1/offline", json={"save": save})

    async def put(data, slot, base):
        return await c.put(f"/api/games/1/save?slot={slot}&base={base}", content=data)

    r = await start()
    first = r.headers["x-save-slot"]
    assert r.status_code == 204 and (await put(A, first, "")).status_code == 200
    r = await start(NEW)
    second = r.headers["x-save-slot"]
    assert r.status_code == 204 and second != first
    assert (await put(B, second, "")).status_code == 200
    # Another tab that still has the first one open saves into that one.
    assert (await put(C, first, version(A))).status_code == 200
    assert (await start(second)).content == B and (await start(first)).content == C
    assert (await put(A, second, "wrong")).status_code == 412
    assert (await start("gone")).status_code == 404
    # An upload next to them.
    assert (await c.put("/api/games/1/save?add=%20From%20%0A my card%20", content=A)).status_code == 200
    assert {s["name"] for s in await saves(c)} == {"Save 1", "Save 2", "From my card"}
    assert (await start()).content == C


async def test_names_pictures_and_files(portal, settings):
    c, bob = await portal.login(), await portal.player("bob")
    await c.put("/api/games/1/save", content=A)
    slot = (await saves(c))[0]["id"]
    url = f"/api/games/1/saves/{slot}"
    assert (await c.patch(url, json={"name": "  All\tstars " + "x" * 60})).status_code == 204
    assert (await c.patch(url, json={"name": " \n "})).status_code == 422
    assert (await c.put(f"{url}/picture", content=b"<svg/>")).status_code == 422
    assert (await c.put(f"{url}/picture", content=JPEG + bytes(400_000))).status_code == 413
    assert (await c.get(f"{url}/picture")).status_code == 404
    assert (await c.put(f"{url}/picture", content=JPEG)).status_code == 204
    r = await c.get(f"{url}/picture")
    assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    entry = (await saves(c))[0]
    assert entry["name"].startswith("All")
    assert len(entry["name"]) <= 40 and entry["picture"] and entry["size"] == len(A)
    assert (await c.get(f"{url}/file")).content == A
    # Nobody else's, and nothing but saves.
    assert await saves(bob) == [] and (await bob.get(f"{url}/file")).status_code == 404
    assert (await bob.get(f"{url}/picture")).status_code == 404
    for wrong in ("slots", "nothing"):
        assert (await c.get(f"/api/games/1/saves/{wrong}/picture")).status_code == 404
        assert (await c.put(f"/api/games/1/saves/{wrong}/picture", content=JPEG)).status_code == 404
    assert (await c.delete(url)).status_code == 204 and await saves(c) == []
    kept = (await c.get("/api/saves/games")).json()
    assert kept[0]["size"] is None and kept[0]["backups"] == 1
    assert (await portal.client().get("/api/games/1/saves")).status_code == 401


async def test_two_requests_at_once(portal):
    c = await portal.login()
    await c.put("/api/games/1/save", content=A)
    answers = await asyncio.gather(*(c.put("/api/games/1/save?add=x", content=B) for _ in range(5)), saves(c))
    assert all(r.status_code == 200 for r in answers[:5]) and len(await saves(c)) == 6


async def test_a_friends_console_uses_no_save(portal, settings, docker):
    """On the SNES the host's save counts, so a friend's own stays as it is."""
    from app.models import Game

    (settings.snes_roms_dir / "kart.sfc").write_bytes(bytes(0x8000))
    async with portal.app.state.db.session() as db:
        db.add(Game(id=9, name="Kart", fs_name="kart.sfc", rel_path="kart.sfc", status="ready", platform="snes"))
        await db.commit()
    host, bob = await portal.login(), await portal.player("bob")
    await portal.play(host, "admin", 9)
    r = await bob.post("/api/sessions/play", json={"game_id": 9, "join": "admin"})
    assert r.status_code == 202, r.text
    await portal.until(lambda: portal.sessions.sessions["bob"].status == "running")
    assert portal.sessions.sessions["bob"].save is None and portal.sessions.sessions["admin"].save
    assert await saves(bob, 9) == [] and not (settings.users_dir / "bob/slots").exists()


async def test_joining_with_another_save(portal, settings, games):  # noqa: F811
    """GBA: everyone has a console and a save of their own."""
    ana, bob = await portal.player("ana"), await portal.player("bob")
    await play(portal, ana, "ana", 23)
    r = await bob.post("/api/sessions/play", json={"game_id": 23, "join": "ana", "save": "new"})
    assert r.status_code == 202, r.text
    await portal.until(lambda: portal.sessions.sessions["bob"].status == "running")
    first = portal.sessions.sessions["bob"]
    assert first.host == "ana" and first.save not in (None, "new")
    await bob.post("/api/sessions/play", json={"game_id": 23, "join": "ana", "save": "new"})
    await portal.until(lambda: portal.sessions.sessions["bob"] is not first and portal.sessions.sessions["bob"].status == "running")
    second = portal.sessions.sessions["bob"]
    assert second.host == "ana" and second.save not in (None, "new", first.save)
