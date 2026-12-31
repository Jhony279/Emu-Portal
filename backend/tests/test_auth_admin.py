from conftest import PASSWORD


async def test_login_cookie_and_logout(portal):
    c = portal.client()
    assert (await c.get("/api/auth/me")).status_code == 401
    r = await c.post("/api/auth/login", json={"username": "Admin", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    assert (await c.get("/api/auth/me")).json() == {
        "username": "admin", "slug": "admin", "is_admin": True, "auth_source": "local"}
    saved = c.cookies["ds_portal_session"]
    assert (await c.post("/api/auth/logout")).status_code == 204
    old = {"cookie": f"ds_portal_session={saved}"}
    assert (await c.get("/api/auth/me", headers=old)).status_code == 401


async def test_cookie_is_secure_behind_https(portal):
    r = await portal.client().post(
        "/api/auth/login", json={"username": "admin", "password": PASSWORD}, headers={"x-forwarded-proto": "https"}
    )
    assert "secure" in r.headers["set-cookie"].lower()


async def test_wrong_password_and_rate_limit(portal):
    c = portal.client()
    codes = [
        (await c.post("/api/auth/login", json={"username": "admin", "password": "nope"})).status_code for _ in range(11)
    ]
    assert codes == [401] * 10 + [429]


async def test_cross_site_post_refused(portal):
    c = await portal.login()
    r = await c.post("/api/auth/logout", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert (await c.get("/api/auth/me")).status_code == 200


async def test_players_cannot_use_admin_api(portal):
    c = await portal.player("ana")
    for method, path in (("GET", "users"), ("GET", "containers"), ("POST", "sync"), ("GET", "status"),
                         ("POST", "containers/admin/stop"), ("DELETE", "users/1"), ("PATCH", "users/1"), ("POST", "users")):
        assert (await c.request(method, f"/api/admin/{path}", json={})).status_code == 403, path


async def test_username_rules(portal):
    c = await portal.login()
    for bad in ("../x", "a/b", "a", "a b", "-ab", "ab-", "é1", "x" * 40, "ab\n"):
        r = await c.post("/api/admin/users", json={"username": bad, "password": PASSWORD})
        assert r.status_code in (422, 201) and (r.status_code == 422 or bad == "ab\n"), bad
    assert (await c.post("/api/admin/users", json={"username": "ab", "password": PASSWORD})).status_code == 409


async def test_last_admin_is_protected(portal):
    c = await portal.login()
    assert (await c.delete("/api/admin/users/1")).status_code == 409
    assert (await c.patch("/api/admin/users/1", json={"disabled": True})).status_code == 409
    assert (await c.patch("/api/admin/users/1", json={"is_admin": False})).status_code == 409


async def test_disable_signs_out_and_stops(portal, docker):
    ana = await portal.player("ana")
    await portal.play(ana, "ana")
    admin = await portal.login()
    uid = next(u["id"] for u in (await admin.get("/api/admin/users")).json() if u["username"] == "ana")
    assert (await admin.patch(f"/api/admin/users/{uid}", json={"disabled": True})).status_code == 200
    assert (await ana.get("/api/auth/me")).status_code == 401
    assert not docker.containers and not portal.sessions.sessions
    r = await portal.client().post("/api/auth/login", json={"username": "ana", "password": PASSWORD})
    assert r.status_code == 401


async def test_delete_keeps_saves_unless_asked(portal, settings):
    admin = await portal.login()
    for name, wipe in (("ana", False), ("bob", True)):
        c = await portal.player(name)
        await portal.play(c, name)
        uid = next(u["id"] for u in (await admin.get("/api/admin/users")).json() if u["username"] == name)
        r = await admin.delete(f"/api/admin/users/{uid}", params={"delete_data": wipe})
        assert r.json() == {"warning": None}
    assert (settings.users_dir / "ana/config/saves").is_dir()
    assert not (settings.users_dir / "bob").exists()


async def test_password_change_signs_out_other_devices(portal):
    a, b = await portal.login(), await portal.login()
    body = {"current": PASSWORD, "new": "another password"}
    assert (await a.post("/api/auth/password", json=body | {"current": "wrong"})).status_code == 400
    assert (await a.post("/api/auth/password", json=body)).status_code == 204
    assert (await a.get("/api/auth/me")).status_code == 200
    assert (await b.get("/api/auth/me")).status_code == 401


async def test_status_and_containers(portal, settings):
    admin = await portal.login()
    await portal.play(admin, "admin")
    (settings.bios_dir / "bios7.bin").write_bytes(b"x" * 0x4000)
    (settings.bios_dir / "bios9.bin").write_bytes(b"x")
    status = (await admin.get("/api/admin/status")).json()
    assert status["bios"] == {"bios7.bin": "ok", "bios9.bin": "wrong-size", "firmware.bin": "missing"}
    [c] = (await admin.get("/api/admin/containers")).json()
    assert c["stats"] == {"cpu_percent": 80.0, "memory_bytes": 4000, "memory_limit": 9000}
    assert (await admin.post("/api/admin/containers/admin/stop")).status_code == 204
    assert (await admin.get("/api/admin/containers")).json() == []
