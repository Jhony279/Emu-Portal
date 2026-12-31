"""Games that run in the player's browser and only keep their save here."""

import hashlib

from app.orchestrator import OrchestratorError

SAVE = (bytes(range(1, 255)) * 40)[:8192]
NEWER, NEWEST = SAVE[::-1], SAVE[1:] + b"!"
START = "/api/games/1/offline"
VERSION = "x-save-version"


def sha(data):
    return hashlib.sha256(data).hexdigest()


async def put(client, data, base, backup=False, game=1):
    params = {"base": base, "backup": str(backup).lower()}
    return await client.put(f"/api/games/{game}/save", params=params, content=data)


async def test_rom(portal, settings):
    c = await portal.login()
    r = await c.get("/api/games/1/rom/abc-1.nds")
    assert r.content == b"rom" and r.headers["cache-control"] == "no-store"
    r = await c.head("/api/games/1/rom/abc-1.nds")
    assert r.status_code == 200 and r.headers["content-length"] == "3" and not r.content
    for game in (3, 4, 99):  # archived, outside the ROM folder, unknown
        assert (await c.get(f"/api/games/{game}/rom/x.nds")).status_code == 404
    assert (await portal.client().get("/api/games/1/rom/x.nds")).status_code == 401
    assert (await portal.client().head("/api/games/1/rom/x.nds")).status_code == 401


async def test_start_and_sync(portal, settings, docker):
    c = await portal.login()
    folder = settings.users_dir / "admin"
    target = folder / "config/saves/kart.sav"
    backups = folder / "save-backups/kart"

    r = await c.post(START, json={})
    assert r.status_code == 204 and r.headers[VERSION] == ""
    assert not docker.creates  # nothing runs on the server
    [game] = [g for g in (await c.get("/api/games")).json()["games"] if g["id"] == 1]
    assert game["my_plays"] == 1 and game["plays_here"] == 1

    r = await put(c, SAVE, "", True)
    assert r.json() == {"backup": None, "version": sha(SAVE)} and target.read_bytes() == SAVE
    r = await c.post(START, json={})
    assert r.status_code == 200 and r.content == SAVE and r.headers[VERSION] == sha(SAVE)

    # Only the first save of a sitting makes a backup.
    assert (await put(c, NEWER, sha(SAVE), True)).json()["backup"]
    assert (await put(c, NEWEST, sha(NEWER))).json() == {"backup": None, "version": sha(NEWEST)}
    assert [p.read_bytes() for p in backups.iterdir()] == [SAVE]
    # An answer that got lost: the same save again, from an old version.
    assert (await put(c, NEWEST, sha(NEWER))).json()["version"] == sha(NEWEST)

    # Someone else's save is not overwritten, unless the player decides so.
    r = await put(c, SAVE, sha(NEWER))
    assert r.status_code == 412 and r.headers[VERSION] == sha(NEWEST) and target.read_bytes() == NEWEST
    assert (await put(c, SAVE, "")).status_code == 412
    assert (await put(c, SAVE, r.headers[VERSION], True)).json()["backup"]
    assert target.read_bytes() == SAVE and sorted(p.read_bytes() for p in backups.iterdir()) == sorted([SAVE, NEWEST])

    other = await portal.player("anna")
    assert (await other.post(START, json={})).status_code == 204  # not admin's save


async def test_running_game(portal, docker):
    c = await portal.login()
    await portal.play(c, "admin", 2)
    r = await c.post(START, json={})
    assert r.status_code == 409 and "New Super Mario Bros." in r.json()["detail"]
    assert "admin" in portal.sessions.sessions
    assert (await c.post(START, json={"stop": True})).status_code == 204
    assert not portal.sessions.sessions and not docker.containers

    # The same game on the server and here: the server's copy has the save.
    await portal.play(c, "admin", 1)
    assert (await put(c, SAVE, "")).status_code == 409


async def test_refusals(portal, settings, monkeypatch):
    c = await portal.login()
    assert (await c.post("/api/games/99/offline", json={})).status_code == 404
    assert (await c.post("/api/games/3/offline", json={})).status_code == 404
    assert (await c.post("/api/games/4/offline", json={})).status_code == 404
    assert (await portal.client().post(START, json={})).status_code == 401
    assert (await c.post(START, json={}, headers={"origin": "https://evil.example"})).status_code == 403

    # Not before we know which games survived a restart of the portal.
    portal.sessions.reconciled = False
    assert (await c.post(START, json={})).status_code == 503
    assert (await put(c, SAVE, "")).status_code == 503
    portal.sessions.reconciled = True

    secret = settings.data_dir / "secret"
    secret.write_bytes(SAVE)
    saves = settings.users_dir / "admin/config/saves"
    saves.mkdir(parents=True)
    (saves / "kart.sav").symlink_to(secret)
    assert (await c.post(START, json={})).status_code == 500

    await portal.play(c, "admin", 2)

    def fail(slug):
        raise OrchestratorError("Docker is away")

    monkeypatch.setattr(portal.sessions.docker, "teardown", fail)
    assert (await c.post(START, json={"stop": True})).status_code == 502
    monkeypatch.undo()


async def test_player_page(portal, settings):
    folder = settings.static_dir / "player/emulatorjs-1"
    folder.mkdir(parents=True)
    (settings.static_dir / "index.html").write_text("portal")
    (settings.static_dir / "player/index.html").write_text("player")
    (folder / "core.data").write_text("core")
    c = portal.client()
    r = await c.get("/player/index.html")
    assert r.text == "player" and r.headers["x-frame-options"] == "SAMEORIGIN" and r.headers["cache-control"] == "no-cache"
    policy = r.headers["content-security-policy"]
    assert "connect-src 'self' blob: data:;" in policy and "frame-ancestors 'self'" in policy and "http" not in policy
    r = await c.head("/player/emulatorjs-1/core.data")
    assert r.headers["content-length"] == "4" and "immutable" in r.headers["cache-control"]
    assert (await c.get("/player/missing.js")).status_code == 404
    r = await c.get("/")
    assert r.headers["x-frame-options"] == "DENY" and "content-security-policy" not in r.headers
