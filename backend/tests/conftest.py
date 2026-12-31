import asyncio
import contextlib

import httpx
import pytest
import uvicorn
from app.config import Settings
from app.main import create_app
from app.models import Game
from fakes import FakeDocker, FakeSelkies

PASSWORD = "correct horse"


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    roms = tmp_path / "roms"
    roms.mkdir()
    for name in ("kart.nds", "mario.nds"):
        (roms / name).write_bytes(b"rom")
    consoles = {}
    for name, field in (("snes",) * 2, ("n64",) * 2, ("gba",) * 2, ("gb",) * 2, ("psx",) * 2, ("wii",) * 2, ("3ds", "n3ds")):
        consoles[f"{field}_roms_dir"] = tmp_path / f"roms-{name}"
        consoles[f"{field}_roms_dir"].mkdir()
        consoles[f"host_{name}_roms_path"] = f"/HOST/roms/{name}"
    cores = tmp_path / "image-cores"
    cores.mkdir()
    names = ("snes9x_libretro", "mupen64plus_next_libretro", "gpsp_libretro", "pcsx_rearmed_libretro")
    for core in (*names, "melonds-link", "azahar-link", "dolphin-link"):
        (cores / f"{core}.so").write_bytes(core.encode())
    return Settings(
        admin_username="admin",
        admin_password=PASSWORD,
        data_dir=tmp_path / "data",
        static_dir=tmp_path / "static",
        roms_dir=roms,
        host_data_path="/HOST/ds-portal",
        host_nds_roms_path="/HOST/roms/nds",
        image_cores=cores,
        **consoles,
        max_concurrent_containers=2,
        start_timeout_seconds=5,
    )


@pytest.fixture
def docker(settings):
    fake = FakeDocker(settings.users_dir)
    settings.docker_host = fake.url
    yield fake
    fake.close()


@pytest.fixture
async def selkies():
    async with FakeSelkies() as fake:
        yield fake


class Portal:
    """The real app on a real port."""

    def __init__(self, app, port):
        self.app, self.port, self.url = app, port, f"http://127.0.0.1:{port}"
        self.sessions = app.state.sessions
        self._clients = []

    def client(self):
        c = httpx.AsyncClient(base_url=self.url, trust_env=False, timeout=20)
        self._clients.append(c)
        return c

    async def login(self, username="admin", password=PASSWORD):
        c = self.client()
        r = await c.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        return c

    async def player(self, name):
        admin = await self.login()
        r = await admin.post("/api/admin/users", json={"username": name, "password": PASSWORD})
        assert r.status_code == 201, r.text
        return await self.login(name)

    async def until(self, check, timeout=8):
        end = asyncio.get_running_loop().time() + timeout
        while not check():
            assert asyncio.get_running_loop().time() < end, "timed out"
            await asyncio.sleep(0.02)

    async def play(self, client, name, game_id=1):
        r = await client.post("/api/sessions/play", json={"game_id": game_id})
        assert r.status_code == 202, r.text
        await self.until(lambda: name in self.sessions.sessions and self.sessions.sessions[name].status == "running")


@pytest.fixture
async def portal(settings, docker, selkies):
    app = create_app(settings, background=False)
    app.state.orchestrator.upstream = lambda username: f"127.0.0.1:{selkies.port}"
    config = uvicorn.Config(
        app, host="127.0.0.1", port=0, ws="websockets-sansio", ws_per_message_deflate=False,
        ws_max_size=2**28, log_level="warning", timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
        if task.done():
            task.result()
    app.state.sessions.blocked, app.state.sessions.reconciled = None, True
    async with app.state.db.session() as db:
        db.add_all(
            [
                Game(id=1, name="Mario Kart DS", fs_name="kart.nds", rel_path="kart.nds", status="ready"),
                Game(id=2, name="New Super Mario Bros.", fs_name="mario.nds", rel_path="mario.nds", status="ready"),
                Game(id=3, name="Zipped", fs_name="z.zip", rel_path="z.zip", status="archived"),
                Game(id=4, name="Escape", fs_name="x", rel_path="../data/portal.db", status="ready"),
            ]
        )
        await db.commit()
    p = Portal(app, server.servers[0].sockets[0].getsockname()[1])
    yield p
    for c in p._clients:
        await c.aclose()
    server.should_exit = True
    with contextlib.suppress(asyncio.CancelledError):
        await task
