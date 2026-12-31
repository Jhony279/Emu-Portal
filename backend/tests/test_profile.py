import tomlkit
from app import n3ds
from app.consoles import N3DS, N64, NDS, SNES
from app.models import Profile
from app.profiles import BUTTONS, Preferences, jpeg_size
from app.seeder import DEFAULT_KEYS, LaunchOptions, Seeder

WASD = DEFAULT_KEYS | {"Up": "w", "Left": "a", "Down": "s", "Right": "d", "X": "e", "Y": "space", "R": "3"}


def jpeg(width=256, height=256, extra=b""):
    size = height.to_bytes(2) + width.to_bytes(2)
    return b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08" + size + bytes(12) + extra


def body(color=None, **preferences):
    return {"color": color, "preferences": preferences}


def cfg(path):
    return dict(line.split(" = ", 1) for line in path.read_text().splitlines() if " = " in line)


async def test_profile_and_picture(portal):
    admin = await portal.login()
    ann = await portal.player("ann")
    assert (await ann.get("/api/profile")).json() == {
        "color": None, "picture": None, "preferences": Preferences().model_dump(),
    }  # fmt: skip
    r = await ann.put("/api/profile", json=body(5, nickname="Annie", volume=40, birthday=[2, 29], keys=WASD))
    assert r.status_code == 200, r.text
    saved = (await ann.get("/api/profile")).json()
    assert saved == r.json() and saved["color"] == 5 and saved["preferences"]["keys"] == WASD
    assert (await admin.get("/api/profile")).json()["color"] is None

    assert (await admin.get("/api/users/ann/picture")).status_code == 404
    first = (await ann.put("/api/profile/picture", content=jpeg())).json()["picture"]
    shown = await admin.get("/api/users/ann/picture")
    assert (shown.content, shown.headers["content-type"]) == (jpeg(), "image/jpeg")
    assert shown.headers["x-content-type-options"] == "nosniff"
    second = (await ann.put("/api/profile/picture", content=jpeg(extra=b"x"))).json()
    assert second["picture"] != first and second["color"] == 5  # the rest stays
    assert (await ann.delete("/api/profile/picture")).json()["picture"] is None
    assert (await admin.get("/api/users/ann/picture")).status_code == 404


async def test_bad_input(portal):
    ann = await portal.player("ann")
    for data, status in (
        (b"<svg onload=alert(1)>", 422), (b"", 422), (b"\xff\xd8\xff", 422), (jpeg(0, 5), 422),
        (jpeg(5000, 5000), 422), (jpeg(extra=bytes(400_000)), 413),
    ):  # fmt: skip
        assert (await ann.put("/api/profile/picture", content=data)).status_code == status
    for bad in (
        {"volume": 101}, {"birthday": [2, 30]}, {"birthday": [13, 1]}, {"language": 6}, {"start": "later"},
        {"nickname": 'a"\nb'}, {"nickname": "elevenchars"}, {"nickname": " x"}, {"keys": {"A": "x"}},
        {"keys": WASD | {"A": "t"}}, {"keys": WASD | {"A": "w"}}, {"keys": WASD | {"A": 'x"\nfoo'}},
    ):  # fmt: skip
        assert (await ann.put("/api/profile", json=body(**bad))).status_code == 422, bad
    assert (await ann.put("/api/profile", json=body(16))).status_code == 422
    assert set(DEFAULT_KEYS) == set(BUTTONS)
    assert jpeg_size(jpeg(300, 200)) == (300, 200)


async def test_signed_out_and_other_sites_get_nothing(portal):
    ann = await portal.player("ann")
    await ann.put("/api/profile/picture", content=jpeg())
    out = portal.client()
    assert (await out.get("/api/profile")).status_code == 401
    assert (await out.get("/api/users/ann/picture")).status_code == 401
    r = await ann.put("/api/profile", json=body(1), headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


async def test_console_names_are_unique(portal):
    await portal.login()
    ann, bob = await portal.player("ann"), await portal.player("bob")
    assert (await ann.put("/api/profile", json=body(nickname="Star"))).status_code == 200
    assert (await ann.put("/api/profile", json=body(nickname="Star"))).status_code == 200  # still hers
    assert (await bob.put("/api/profile", json=body(nickname="sTAR"))).status_code == 409
    assert (await bob.put("/api/profile", json=body(nickname="Ann"))).status_code == 409
    assert (await bob.put("/api/profile", json=body(nickname="Bob"))).status_code == 200


async def test_deleted_with_the_user_and_read_from_other_versions(portal):
    admin, ann = await portal.login(), await portal.player("ann")
    await ann.put("/api/profile/picture", content=jpeg())
    users = {u["username"]: u["id"] for u in (await admin.get("/api/admin/users")).json()}
    async with portal.app.state.db.session() as db:
        db.add(Profile(user_id=users["admin"], preferences='{"volume": 9000}'))
        await db.commit()
    assert (await admin.get("/api/profile")).json()["preferences"] == Preferences().model_dump()
    assert (await admin.delete(f"/api/admin/users/{users['ann']}")).status_code == 200
    async with portal.app.state.db.session() as db:
        assert await db.get(Profile, users["ann"]) is None


async def test_preferences_reach_the_game(portal, settings):
    ann = await portal.player("ann")
    await ann.put("/api/profile", json=body(3, nickname="Annie", volume=50))
    await portal.play(ann, "ann")
    doc = tomlkit.parse((settings.users_dir / "ann/config/.config/melonDS/melonDS.toml").read_text())
    assert doc["Instance0"]["Firmware"]["Username"] == "Annie"
    assert (doc["Instance0"]["Firmware"]["FavouriteColour"], doc["Instance0"]["Audio"]["Volume"]) == (3, 128)
    assert doc["LAN"]["PlayerName"] == "ann"


def test_ds(settings):
    seeder = Seeder(settings)
    path = settings.users_dir / "ann/config/.config/melonDS/melonDS.toml"
    seeder.prepare("ann", "ann")
    before = path.read_text()
    assert tomlkit.parse(before)["Instance0"]["Keyboard"]["A"] == 0x58
    seeder.prepare("ann", "ann", LaunchOptions(prefs=Preferences()))
    assert path.read_text() == before
    prefs = Preferences(keys=WASD, language=3, birthday=(7, 9), smooth=True, volume=0)
    seeder.prepare("ann", "ann", LaunchOptions(prefs=prefs))
    mine = tomlkit.parse(path.read_text())["Instance0"]
    assert [mine["Keyboard"][b] for b in ("Up", "X", "Y", "R", "A")] == [ord("W"), ord("E"), 0x20, ord("3"), ord("X")]
    assert [mine["Firmware"][k] for k in ("Language", "BirthdayMonth", "BirthdayDay")] == [3, 7, 9]
    assert (mine["Window0"]["ScreenFilter"], mine["Audio"]["Volume"]) == (True, 0)


def test_retroarch(settings):
    seeder = Seeder(settings)
    for core in (SNES.core, N64.core):
        (settings.image_cores / core).parent.mkdir(parents=True, exist_ok=True)
        (settings.image_cores / core).write_bytes(b"core")

    def seed(console, **preferences):
        options = LaunchOptions(prefs=Preferences(**preferences))
        seeder.seed("ann", "ann", "/roms/x", options, console)
        return cfg(seeder.rules_dir("ann", console) / "retroarch.cfg")

    plain = seed(SNES)
    assert plain["input_player1_a"] == '"x"' and plain["video_smooth"] == '"false"' and "audio_volume" not in plain
    mine = seed(SNES, keys=WASD, smooth=True, volume=50)
    assert [mine[f"input_player1_{b}"] for b in ("up", "y", "r", "a")] == ['"w"', '"space"', '"num3"', '"x"']
    assert (mine["video_smooth"], mine["audio_volume"]) == ('"true"', '"-6.0"')
    plain, mine = seed(N64), seed(N64, keys=WASD)
    assert [plain[f"input_player1_{b}"] for b in ("b", "y", "l2", "l_x_minus", "left", "a")] == [
        '"x"', '"z"', '"a"', '"left"', '"f"', '"nul"',
    ]  # fmt: skip
    assert [mine[f"input_player1_{b}"] for b in ("l2", "l_y_minus", "up", "a")] == ['"space"', '"w"', '"t"', '"nul"']


def test_3ds(settings):
    seeder = Seeder(settings)
    prefs = Preferences(nickname="Al", language=2, birthday=(12, 31), smooth=False, volume=25)
    seeder.seed("ann", "ann", "/roms/x.cci", LaunchOptions(prefs=prefs), N3DS)
    root = seeder.config_dir("ann", N3DS)
    config = (root / n3ds.SYSTEM).read_bytes()
    blocks = n3ds._blocks(config)

    def value(block):
        start, size = blocks[block]
        return config[start : start + size]

    assert value(0xA0000).decode("utf-16-le").startswith("Al_")  # a room wants four characters
    assert (value(0xA0001), value(0xA0002)) == (bytes([12, 31]), bytes([2]))
    text = (root / n3ds.CONFIG).read_text()
    assert "[Audio]\nvolume=0.25\nvolume\\default=false" in text and "filter_mode=false" in text
    assert seeder.config_dir("ann", NDS) != root


async def test_controller_profiles(portal):
    ann = await portal.player("ann")
    pads = {"dualsense": {"all": {"0": "b1", "1": "b0"}, "gba": {"a0-": "a2+", "15": "b17"}}, "0079-0006": {"nes": {"9": "a5-"}}}
    assert (await ann.put("/api/profile", json=body(pads=pads))).status_code == 200
    assert (await ann.get("/api/profile")).json()["preferences"]["pads"] == pads
    for bad in (
        {"xbox": {"nope": {}}}, {"xbox": {"gba": {"20": "b1"}}}, {"xbox": {"gba": {"0": "k1"}}}, {"xbox": {"gba": {"a4+": "b1"}}},
        {"X Box": {}}, {str(n): {} for n in range(31)},
    ):  # fmt: skip
        assert (await ann.put("/api/profile", json=body(pads=bad))).status_code == 422, bad
