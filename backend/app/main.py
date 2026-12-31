import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from starlette.datastructures import MutableHeaders

from . import proxy, reaper
from .config import Settings, get_settings
from .db import Database
from .deps import check_origin
from .events import EventHub
from .lan import LanLink
from .library import Library
from .models import User
from .orchestrator import Orchestrator
from .romm import RommClient
from .romm_auth import RommAuth
from .romm_saves import RommSaves
from .routes import admin, auth, chat, consoles, library, profile, saves, sessions
from .security import MIN_PASSWORD, LoginLimiter, hash_password, valid_username
from .seeder import Seeder
from .sessions import SessionManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("emu-portal")


class SecurityHeaders:
    """Plain ASGI, so streaming responses pass through untouched."""

    HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "same-origin",
        # The 3DS core for offline play uses threads, which browsers only allow on a page that
        # shares nothing with other sites. That goes for every page and frame around it too.
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Embedder-Policy": "require-corp",
        "Cross-Origin-Resource-Policy": "same-origin",
    }

    # The offline player is framed by the portal. The emulator is not our code, so it may only
    # reach this server. By itself it would also contact the EmulatorJS website. Its core
    # does not run without eval.
    PLAYER_HEADERS = {
        **HEADERS,
        "X-Frame-Options": "SAMEORIGIN",
        "Content-Security-Policy": "default-src 'none'; script-src 'self' blob: 'unsafe-eval'; "
        "worker-src blob:; connect-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; media-src blob: data:; font-src data:; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'self'",
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        # Game streams carry Selkies' own policy and are framed by the portal.
        if scope["type"] != "http" or scope["path"].startswith("/play/"):
            return await self.app(scope, receive, send)

        added = self.PLAYER_HEADERS if scope["path"].startswith("/player/") else self.HEADERS

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in added.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, with_headers)


async def bootstrap_admin(db: Database, settings: Settings) -> None:
    async with db.session() as session:
        if await session.scalar(select(func.count()).select_from(User)):
            return
        username = settings.admin_username.strip().lower()
        if not valid_username(username):
            raise SystemExit("ADMIN_USERNAME must be 2 to 32 characters: a-z, 0-9, - and _")
        if len(settings.admin_password) < MIN_PASSWORD:
            raise SystemExit(f"Set ADMIN_PASSWORD to at least {MIN_PASSWORD} characters for the first start")
        session.add(
            User(
                username=username,
                password_hash=await hash_password(settings.admin_password),
                is_admin=True,
                storage_slug=username,
            )
        )
        await session.commit()
        log.info("created the admin account %s", username)


def create_app(settings: Settings | None = None, background: bool = True) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state = app.state
        for folder in (settings.users_dir, settings.bios_dir, settings.covers_dir, settings.cores_dir):
            folder.mkdir(parents=True, exist_ok=True)
        await state.db.create()
        await state.library.load_imports()
        await state.sessions.load_idle()
        await bootstrap_admin(state.db, settings)
        tasks = []
        if background:
            tasks = [
                asyncio.create_task(state.sessions.startup()),
                asyncio.create_task(state.library.run()),
                asyncio.create_task(reaper.run(state.sessions)),
                asyncio.create_task(LanLink(state.sessions).run()),
            ]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await state.sessions.close()
            await state.library.close()
            await state.proxy_client.aclose()
            await state.romm.close()
            await state.db.close()

    app = FastAPI(
        title="Emu-Portal",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    state = app.state
    state.settings = settings
    state.db = Database(settings)
    state.hub = EventHub()
    state.limiter = LoginLimiter()
    state.romm = RommClient(settings)
    state.romm_auth = RommAuth(settings)
    state.accounts_lock = asyncio.Lock()
    state.library = Library(settings, state.db, state.romm, state.hub)
    state.orchestrator = Orchestrator(settings, Seeder(settings))
    state.sessions = SessionManager(settings, state.db, state.orchestrator, state.hub)
    state.romm_saves = RommSaves(settings, state.db, state.library, state.sessions)
    state.sessions.sync_saves, state.sessions.sync_soon = state.romm_saves.sync, state.romm_saves.soon
    state.library.on_sync = state.sessions.renumber
    state.chat = chat.Chat(state.sessions)
    state.proxy_client = proxy.make_client()

    app.add_middleware(SecurityHeaders)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    for module in (auth, profile, library, sessions, admin, consoles, saves):
        app.include_router(module.router, dependencies=[Depends(check_origin)])
    app.include_router(chat.router)  # a WebSocket: checks the origin itself
    app.include_router(proxy.router)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def frontend(path: str):
        if path.startswith(("api/", "play/")):
            raise HTTPException(404, "Not found")
        root = settings.static_dir.resolve()
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            immutable = path.startswith(("assets/", "player/emulatorjs-"))  # named after their version
            return FileResponse(
                file, headers={"Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-cache"}
            )
        if path.startswith(("assets/", "player/")):
            raise HTTPException(404, "Not found")
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
