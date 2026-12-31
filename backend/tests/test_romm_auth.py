import asyncio
import sqlite3
from urllib.parse import parse_qs

import httpx
import pytest
import tomlkit
from app.accounts import slugify
from app.db import Database
from app.models import AuthSession, User
from app.romm_auth import RommAuth
from app.security import hash_password, hash_token
from conftest import PASSWORD
from sqlalchemy import select

ROMM_PASSWORD = "romm secret pw"


class FakeRomm:
    """/api/token and /api/users/me as RomM 5.4.1 answers them."""

    def __init__(self):
        self.users = {}
        self.requests = []
        self.down = False
        self.broken = None  # an httpx.Response sent for everything
        self.kiosk = False

    def add(self, id, username, role="user", enabled=True):
        self.users[id] = {"id": id, "username": username, "role": role, "enabled": enabled, "email": None}

    def handle(self, request):
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if self.broken:
            return self.broken
        if (request.method, request.url.path) == ("POST", "/api/token"):
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            assert "authorization" not in request.headers and "cookie" not in request.headers
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert form["grant_type"] == "password" and form["scope"] == "me.read"
            user = next((u for u in self.users.values() if u["username"].lower() == form["username"].lower()), None)
            if user is None or form["password"] != ROMM_PASSWORD:
                return httpx.Response(401, json={"detail": "Invalid username or password"})
            if not user["enabled"]:
                return httpx.Response(403, json={"detail": "User account is disabled"})
            body = {"access_token": f"acc-{user['id']}", "refresh_token": "ref", "token_type": "bearer", "expires": 900}
            return httpx.Response(200, json=body, headers={"set-cookie": "romm_session=x; Path=/"})
        if (request.method, request.url.path) == ("GET", "/api/users/me"):
            if self.kiosk:
                return httpx.Response(200, json={"id": -1, "username": "kiosk", "role": "user", "enabled": True})
            return httpx.Response(200, json=self.users[int(request.headers["authorization"].removeprefix("Bearer acc-"))])
        return httpx.Response(404)


@pytest.fixture
def romm(portal):
    fake = FakeRomm()
    portal.app.state.settings.romm_url = "http://romm.internal"
    portal.app.state.romm_auth.transport = httpx.MockTransport(fake.handle)
    return fake


async def attempt(portal, name, password=ROMM_PASSWORD):
    c = portal.client()
    return c, await c.post("/api/auth/login", json={"username": name, "password": password})


async def signed_in(portal, name):
    c, r = await attempt(portal, name)
    assert r.status_code == 200, r.text
    return c, r.json()


async def refused(portal, name, status, text, password=ROMM_PASSWORD):
    c, r = await attempt(portal, name, password)
    assert r.status_code == status and text in r.json()["detail"], r.text
    assert "set-cookie" not in r.headers and (await c.get("/api/auth/me")).status_code == 401


async def rows(portal):
    async with portal.app.state.db.session() as db:
        return {u.username: u for u in await db.scalars(select(User))}


async def user_id(admin, name):
    return next(u["id"] for u in (await admin.get("/api/admin/users")).json() if u["username"] == name)


async def test_local_admin_works_with_romm_up_and_down(portal, romm):
    await portal.login()
    assert not romm.requests  # a good local password never goes to RomM
    romm.down = True
    await portal.login()
    await refused(portal, "admin", 401, "Wrong username or password", "nope")


async def test_first_login_creates_and_seeds_the_account(portal, romm, settings, docker):
    (settings.bios_dir / "bios7.bin").write_bytes(b"x" * 0x4000)
    romm.add(7, "ana", role="admin")
    c, me = await signed_in(portal, " Ana ")
    assert me == {"username": "ana", "slug": "ana", "is_admin": False, "auth_source": "romm"}
    assert (await c.get("/api/auth/me")).json() == me

    config = settings.users_dir / "ana/config"
    assert (config / "saves").is_dir() and (config / "bios/bios7.bin").exists()
    assert (config / ".config/labwc/autostart").exists()
    doc = tomlkit.parse((config / ".config/melonDS/melonDS.toml").read_text())
    assert doc["LAN"]["PlayerName"] == "ana" and doc["Instance0"]["Keyboard"]["A"] == 0x58

    user = (await rows(portal))["ana"]
    assert user.romm_user_id == 7 and not user.disabled
    database = b"".join(p.read_bytes() for p in settings.data_dir.glob("portal.db*"))
    assert ROMM_PASSWORD.encode() not in database and b"acc-7" not in database
    await refused(portal, "ana", 401, "Wrong", user.password_hash)

    await portal.play(c, "ana")
    assert "emu-portal-user-ana" in docker.containers


async def test_admin_created_users_are_seeded_the_same_way(portal, settings):
    await portal.player("guest")
    assert (settings.users_dir / "guest/config/.config/melonDS/melonDS.toml").exists()


async def test_repeat_login_and_rename_keep_the_same_account(portal, romm, settings, docker):
    romm.add(7, "ana")
    c, _ = await signed_in(portal, "ana")
    save = settings.users_dir / "ana/config/saves/kart.sav"
    save.write_bytes(b"progress")
    before = (await rows(portal))["ana"]
    await portal.play(c, "ana")

    await signed_in(portal, "ana")
    romm.users[7]["username"] = "Ana Maria"
    c, me = await signed_in(portal, "ana maria")
    assert me["username"] == "ana maria" and me["slug"] == "ana"
    users = await rows(portal)
    assert set(users) == {"admin", "ana maria"} and users["ana maria"].id == before.id
    assert save.read_bytes() == b"progress"

    # The game that was running carries on, under the new name.
    [s] = (await c.get("/api/sessions")).json()["sessions"]
    assert s["slug"] == "ana" and s["username"] == "ana maria"
    assert (await c.get("/play/ana/")).status_code == 200
    assert (await c.get("/play/ana%20maria/")).status_code == 403
    await portal.play(c, "ana", 2)
    assert docker.creates[-1]["HostConfig"]["Binds"][0].startswith("/HOST/ds-portal/users/ana/config:")
    assert [s["id"] for s in (await c.get("/api/saves/games")).json()] == ["kart"]


async def test_wrong_password_and_disabled_in_romm(portal, romm):
    romm.add(7, "ana")
    romm.add(8, "bob", enabled=False)
    await refused(portal, "ana", 401, "Wrong username or password", "nope")
    await refused(portal, "nobody", 401, "Wrong username or password")
    await refused(portal, "bob", 403, "RomM account is disabled")
    assert set(await rows(portal)) == {"admin"}


async def test_romm_guesses_are_rate_limited(portal, romm):
    romm.add(7, "ana")
    codes = [(await attempt(portal, "ana", "nope"))[1].status_code for _ in range(11)]
    assert codes == [401] * 10 + [429] and len(romm.requests) == 10


async def test_disabled_in_the_portal(portal, romm, settings, docker):
    romm.add(7, "ana")
    c, _ = await signed_in(portal, "ana")
    await portal.play(c, "ana")
    admin = await portal.login()
    uid = await user_id(admin, "ana")
    await admin.patch(f"/api/admin/users/{uid}", json={"disabled": True})
    assert (await c.get("/api/auth/me")).status_code == 401 and not docker.containers
    await refused(portal, "ana", 403, "Account disabled by administrator")
    await refused(portal, "ana", 401, "Wrong", "nope")  # the reason is only for the real owner
    romm.users[7]["username"] = "ana2"
    await refused(portal, "ana2", 403, "Account disabled by administrator")
    assert (settings.users_dir / "ana/config/saves").is_dir()
    await admin.patch(f"/api/admin/users/{uid}", json={"disabled": False})
    await signed_in(portal, "ana2")


async def test_name_taken_by_a_local_account(portal, romm):
    await portal.player("ana")
    romm.add(7, "ana")
    before = (await rows(portal))["ana"]
    await refused(portal, "ana", 409, "Contact the administrator")
    after = (await rows(portal))["ana"]
    assert after.auth_source == "local" and after.romm_user_id is None and after.password_hash == before.password_hash
    await portal.login("ana")


async def test_linked_user_renamed_onto_a_local_name(portal, romm):
    romm.add(7, "ana")
    await signed_in(portal, "ana")
    await portal.player("guest")
    romm.users[7]["username"] = "guest"
    _, me = await signed_in(portal, "guest")
    assert me["slug"] == me["username"] == "ana"  # their own account, name unchanged
    assert (await rows(portal))["guest"].auth_source == "local"


async def test_a_reused_romm_name_does_not_take_over(portal, romm):
    romm.add(7, "ana")
    await signed_in(portal, "ana")
    romm.users[7]["username"] = "ana-old"
    romm.add(9, "ana")
    await refused(portal, "ana", 409, "Contact the administrator")
    await signed_in(portal, "ana-old")  # frees the name
    _, me = await signed_in(portal, "ana")
    assert me["username"] == "ana" and me["slug"] == "ana-2"


@pytest.mark.parametrize("broken", [
    None, httpx.Response(502), httpx.Response(404), httpx.Response(200, text="<html>"), httpx.Response(200, json=[]),
    httpx.Response(403, json={"detail": "Insufficient scope"}), httpx.Response(302, headers={"location": "http://x/"}),
])
async def test_romm_unreachable_is_a_clean_503(portal, romm, broken):
    romm.down, romm.broken = broken is None, broken
    await refused(portal, "ana", 503, "RomM authentication server is currently unreachable")
    await portal.login()


async def test_kiosk_guest_is_not_a_user(portal, romm):
    romm.add(7, "ana")
    romm.kiosk = True
    await refused(portal, "ana", 503, "unreachable")
    assert set(await rows(portal)) == {"admin"}


async def test_allowed_roles_and_promotion(portal, romm, settings):
    settings.romm_auth_allowed_roles, settings.romm_auto_promote_admins = " Admin, editor", True
    romm.add(7, "ana")
    romm.add(8, "bob", role="admin")
    await refused(portal, "ana", 403, "role is not allowed")
    _, me = await signed_in(portal, "bob")
    assert me["is_admin"] is True
    admin = await portal.login()
    await admin.patch(f"/api/admin/users/{await user_id(admin, 'bob')}", json={"is_admin": False})
    _, me = await signed_in(portal, "bob")
    assert me["is_admin"] is False  # the admin's choice stands
    settings.romm_auth_allowed_roles = ""
    _, me = await signed_in(portal, "ana")
    assert me["is_admin"] is False


async def test_can_be_turned_off(portal, romm, settings):
    romm.add(7, "ana")
    assert (await portal.client().get("/api/auth/options")).json() == {"romm": True}
    settings.romm_auth_enabled = False
    assert (await portal.client().get("/api/auth/options")).json() == {"romm": False}
    await refused(portal, "ana", 401, "Wrong")
    assert not romm.requests


async def test_simultaneous_first_logins_make_one_account(portal, romm):
    romm.add(7, "ana")
    results = await asyncio.gather(*(attempt(portal, "ana") for _ in range(5)))
    assert [r.status_code for _, r in results] == [200] * 5
    assert set(await rows(portal)) == {"admin", "ana"}


async def test_passwords_of_romm_users_are_not_managed_here(portal, romm):
    romm.add(7, "ana")
    c, _ = await signed_in(portal, "ana")
    admin = await portal.login()
    r = await admin.patch(f"/api/admin/users/{await user_id(admin, 'ana')}", json={"password": PASSWORD})
    assert r.status_code == 409
    r = await c.post("/api/auth/password", json={"current": ROMM_PASSWORD, "new": PASSWORD})
    assert r.status_code == 409 and "RomM" in r.json()["detail"]
    await refused(portal, "ana", 401, "Wrong", PASSWORD)


async def test_a_local_admin_always_remains(portal, romm, settings):
    settings.romm_auto_promote_admins = True
    romm.add(8, "bob", role="admin")
    bob, _ = await signed_in(portal, "bob")
    assert (await bob.delete("/api/admin/users/1")).status_code == 409
    assert (await bob.patch("/api/admin/users/1", json={"disabled": True})).status_code == 409


async def test_deleted_user_gets_only_their_own_saves_back(portal, romm, settings):
    admin = await portal.login()
    romm.add(7, "ana")
    await signed_in(portal, "ana")
    (settings.users_dir / "ana/config/saves/kart.sav").write_bytes(b"ana's")
    assert (await admin.delete(f"/api/admin/users/{await user_id(admin, 'ana')}")).status_code == 200

    romm.users[7]["username"] = "ana-new"
    romm.add(9, "ana")  # someone else with the old name
    _, other = await signed_in(portal, "ana")
    assert other["slug"] == "ana-2"
    _, back = await signed_in(portal, "ana-new")
    assert back["slug"] == "ana"
    assert (settings.users_dir / "ana/config/saves/kart.sav").read_bytes() == b"ana's"


@pytest.mark.parametrize(("name", "slug"), [
    ("John Doe", "john-doe"), ("../../etc", "etc"), ("a", "player-a"), ("...", "player"), ("x@y.z", "x-y-z"),
    ("a" * 60, "a" * 32), ("a" * 31 + ".b", "a" * 31),
])
def test_slugify(name, slug):
    assert slugify(name) == slug


async def test_slug_collisions(portal, romm):
    for i, name in enumerate(("john doe", "john.doe", "john@doe"), 7):
        romm.add(i, name)
        assert (await signed_in(portal, name))[1]["slug"] == ("john-doe" + ("" if i == 7 else f"-{i - 6}"))
    # A local account whose name is someone's folder gets its own.
    await portal.player("john-doe")
    assert (await rows(portal))["john-doe"].storage_slug == "john-doe-4"


OLD_SCHEMA = """
CREATE TABLE users (
    id INTEGER NOT NULL, username VARCHAR(32) NOT NULL, password_hash TEXT NOT NULL, is_admin BOOLEAN NOT NULL,
    disabled BOOLEAN NOT NULL, created_at DATETIME NOT NULL, PRIMARY KEY (id), UNIQUE (username));
CREATE TABLE auth_sessions (
    token_hash VARCHAR(64) NOT NULL, user_id INTEGER NOT NULL, created_at DATETIME NOT NULL,
    expires_at DATETIME NOT NULL, PRIMARY KEY (token_hash),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE);
"""


@pytest.mark.parametrize("half_done", [False, True])
async def test_migration_of_an_old_database(settings, half_done):
    settings.data_dir.mkdir()
    old = sqlite3.connect(settings.data_dir / "portal.db")
    old.executescript(OLD_SCHEMA)
    stored = await hash_password(PASSWORD)
    now = "2026-12-01 10:00:00.000000"
    old.execute("INSERT INTO users VALUES (1, 'admin', ?, 1, 0, ?)", (stored, now))
    old.execute("INSERT INTO users VALUES (2, 'ana', ?, 0, 1, ?)", (stored, now))
    old.execute("INSERT INTO auth_sessions VALUES (?, 1, ?, '2099-01-01 00:00:00.000000')", (hash_token("t"), now))
    if half_done:  # stopped partway through an earlier attempt
        old.execute("ALTER TABLE users ADD COLUMN auth_source VARCHAR(16) NOT NULL DEFAULT 'local'")
        old.execute("ALTER TABLE users ADD COLUMN storage_slug VARCHAR(32)")
    old.commit()
    old.close()

    for _ in range(2):  # the second start changes nothing
        db = Database(settings)
        await db.create()
        async with db.session() as s:
            users = list(await s.scalars(select(User).order_by(User.id)))
            assert [(u.username, u.storage_slug, u.auth_source, u.romm_user_id) for u in users] == [
                ("admin", "admin", "local", None), ("ana", "ana", "local", None)]
            assert [u.password_hash for u in users] == [stored] * 2
            assert users[0].is_admin and users[1].disabled
            assert len(list(await s.scalars(select(AuthSession)))) == 1
        await db.close()

    db = sqlite3.connect(settings.data_dir / "portal.db")
    insert = "INSERT INTO users VALUES (?, ?, '!', 0, 0, ?, 'romm', ?, ?)"
    columns = [r[1] for r in db.execute("PRAGMA table_info(users)")]
    assert sorted(columns[-3:]) == ["auth_source", "romm_user_id", "storage_slug"]
    named = f"INSERT INTO users ({','.join(columns[:6])},auth_source,romm_user_id,storage_slug) " + insert[18:]
    db.execute(named, (3, "x", now, 7, "x"))
    for clash in ((4, "y", now, 7, "y"), (4, "y", now, 8, "x")):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(named, clash)
    db.close()


async def test_upgraded_portal_signs_in(portal):
    """The app itself runs the upgrade at startup."""
    async with portal.app.state.db.engine.connect() as conn:
        indexes = {r[1] for r in await conn.exec_driver_sql("PRAGMA index_list(users)")}
    assert {"ux_users_romm_user_id", "ux_users_storage_slug"} <= indexes


def test_defaults_need_no_env_changes(settings):
    assert settings.romm_auth_enabled and not settings.romm_auth_roles and not settings.romm_auto_promote_admins
    assert RommAuth(settings).enabled is False  # no ROMM_URL
