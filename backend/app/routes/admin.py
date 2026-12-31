import asyncio
import logging
import shutil
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from .. import accounts
from ..deps import DB, admin_user
from ..models import LOCAL, AuthSession, Game, User
from ..orchestrator import OrchestratorError
from ..romm import RommError
from ..security import MIN_PASSWORD, hash_password, valid_username
from ..seeder import bios_status

log = logging.getLogger("emu-portal.admin")
router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(admin_user)])


class NewUser(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(min_length=MIN_PASSWORD, max_length=256)
    is_admin: bool = False


class UserChange(BaseModel):
    password: str | None = Field(default=None, min_length=MIN_PASSWORD, max_length=256)
    disabled: bool | None = None
    is_admin: bool | None = None


class IdleTimeout(BaseModel):
    minutes: int = Field(ge=1, le=1440)


def view(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "slug": user.storage_slug,
        "auth_source": user.auth_source,
        "is_admin": user.is_admin,
        "disabled": user.disabled,
        "created_at": user.created_at.isoformat(),
    }


async def find(db, user_id: int) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "No such user")
    return user


async def keep_one_admin(db, user: User) -> None:
    """Keep an active local admin: RomM admins cannot sign in while RomM is down."""
    if not user.is_admin or user.disabled or user.auth_source != LOCAL:
        return
    others = await db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.is_admin, User.disabled.is_(False), User.auth_source == LOCAL, User.id != user.id)
    )
    if not others:
        raise HTTPException(409, "This is the last active local admin, who can still sign in when RomM is offline")


@router.get("/users")
async def users(db: DB):
    return [view(u) for u in await db.scalars(select(User).order_by(User.username))]


@router.post("/users", status_code=201)
async def create_user(body: NewUser, request: Request, db: DB):
    username = body.username.strip().lower()
    if not valid_username(username):
        raise HTTPException(
            422, "Usernames are 2 to 32 characters: a-z, 0-9, - and _, starting and ending with a letter or digit"
        )
    state = request.app.state
    password_hash = await hash_password(body.password)
    async with state.accounts_lock:
        user = User(
            username=username,
            password_hash=password_hash,
            is_admin=body.is_admin,
            storage_slug=await accounts.local_slug(db, state.settings, username),
        )
        db.add(user)
        try:
            await db.commit()
        except IntegrityError as e:
            raise HTTPException(409, "That username is taken") from e
    await accounts.prepare_profile(state, user)
    return view(user)


@router.patch("/users/{user_id}")
async def change_user(user_id: int, body: UserChange, request: Request, db: DB):
    manager = request.app.state.sessions
    user = await find(db, user_id)
    if body.password is not None and user.auth_source != LOCAL:
        raise HTTPException(409, "This user's password is managed in RomM")
    if body.disabled or body.is_admin is False:
        await keep_one_admin(db, user)
    if body.is_admin is not None:
        user.is_admin = body.is_admin
    if body.disabled is not None:
        user.disabled = body.disabled
    if body.password is not None:
        user.password_hash = await hash_password(body.password)
    signed_out = body.disabled or body.password is not None
    if signed_out:
        await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    await db.commit()
    if signed_out:
        manager.cut_streams(user.storage_slug)
    if body.disabled:
        try:
            await manager.stop(user.storage_slug)
        except OrchestratorError as e:
            log.warning("could not stop %s after disabling: %s", user.username, e)
    request.app.state.hub.notify()
    return view(user)


@router.delete("/users/{user_id}")
async def delete_user(user_id: int, request: Request, db: DB, delete_data: bool = False):
    state = request.app.state
    user = await find(db, user_id)
    await keep_one_admin(db, user)
    username, slug = user.username, user.storage_slug
    # Signed out first, so nothing new can start while the container is stopping.
    user.disabled = True
    await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    await db.commit()
    state.sessions.cut_streams(slug)
    try:
        await state.sessions.stop(slug)
    except OrchestratorError as e:
        raise HTTPException(502, f"The user was disabled but not deleted. {e}") from e
    if not delete_data:
        await accounts.remember_folder(db, user)
    await db.delete(user)
    await db.commit()
    warning = None
    if delete_data:
        folder = state.settings.users_dir / slug
        if folder.exists():
            try:
                await asyncio.to_thread(shutil.rmtree, folder)
            except OSError as e:
                warning = f"Some files of {username} could not be removed: {e.strerror} ({e.filename})"
                log.warning("%s", warning)
    state.hub.notify()
    return {"warning": warning}


@router.get("/containers")
async def containers(request: Request):
    state = request.app.state
    try:
        found = await asyncio.to_thread(state.orchestrator.managed)
    except OrchestratorError as e:
        raise HTTPException(502, str(e)) from e
    stats = await asyncio.gather(*(asyncio.to_thread(state.orchestrator.stats, c.slug) for c in found))
    result = []
    for container, usage in zip(found, stats, strict=True):
        session = state.sessions.sessions.get(container.slug)
        result.append(
            {
                "slug": container.slug,
                "username": session.username if session else container.slug,
                "game_name": session.game_name if session else container.rom,
                "started_at": container.started_at.isoformat(),
                "running": container.running,
                "status": session.status if session else "leftover",
                "streams": len(session.streams) if session else 0,
                "idle_seconds": round(session.idle_seconds) if session else None,
                "stats": usage,
            }
        )
    return result


@router.post("/containers/{slug}/stop", status_code=204)
async def force_stop(slug: str, request: Request):
    if not valid_username(slug):
        raise HTTPException(404, "No such user")
    try:
        await request.app.state.sessions.stop(slug)
    except OrchestratorError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/sync")
async def sync(request: Request):
    try:
        return {"games": await request.app.state.library.sync()}
    except RommError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/rescan", status_code=202)
async def rescan(request: Request):
    """Runs in the background, because RomM can need minutes. /status tells how far it is."""
    try:
        request.app.state.library.rescan()
    except RommError as e:
        raise HTTPException(409, str(e)) from e


@router.put("/idle-timeout", status_code=204)
async def idle_timeout(body: IdleTimeout, request: Request):
    await request.app.state.sessions.set_idle(body.minutes)


@router.get("/status")
async def status(request: Request, db: DB):
    state = request.app.state
    counts = {k: n for k, n in await db.execute(select(Game.status, func.count()).group_by(Game.status))}
    last = await state.library.last_sync()
    bios = await asyncio.to_thread(bios_status, state.settings.bios_dir)
    return {
        "bios": bios,
        "bios_ready": all(v == "ok" for v in bios.values()),
        "games": counts,
        "last_sync": last.isoformat() if last else None,
        "sync_error": state.library.last_error,
        "syncing": state.library.syncing,
        "rescan": asdict(state.library.last_rescan) if state.library.last_rescan else None,
        # What a rescan looks at.
        "rescans": await asyncio.to_thread(lambda: [c.name for c in state.settings.consoles if state.settings.reachable(c)]),
        "blocked": state.sessions.blocked,
        "pulling": state.sessions.pulling,
        "images": state.settings.images,
        "idle_timeout_minutes": state.sessions.idle_minutes,
        "max_sessions": state.settings.max_concurrent_containers,
    }
