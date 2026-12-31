"""Lets an admin add consoles from RomM, with the folder their ROMs are in."""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..config import Import, Settings
from ..consoles import IMPORTABLE, Console
from ..deps import DB, admin_user
from ..models import Game
from ..romm import RommError

log = logging.getLogger("emu-portal.admin")
router = APIRouter(prefix="/api/admin/consoles", tags=["admin"], dependencies=[Depends(admin_user)])


class NewConsole(BaseModel):
    platform: str = Field(min_length=1, max_length=255)  # RomM's fs_slug
    folder: str = Field(min_length=1, max_length=255)


def _folders(settings: Settings) -> list[str]:
    root = settings.library_dir
    try:
        found = [f.name for f in root.iterdir() if f.is_dir() and not f.name.startswith(".")]
    except OSError:
        return []
    # A link may not lead out of the library.
    return sorted(name for name in found if (root / name).resolve().parent == root.resolve())


def _roms(settings: Settings, folder: str, console: Console) -> int:
    try:
        return sum(f.suffix.lower() in console.extensions for f in (settings.library_dir / folder).iterdir())
    except OSError:
        return 0


def _console(platform: dict) -> Console | None:
    # The folder's name is the admin's own word for it, so it only counts if the slug says nothing.
    for key in ("slug", "fs_slug"):
        for console in IMPORTABLE.values():
            if str(platform.get(key)).lower() in console.slugs:
                return console
    return None


def _available(settings: Settings, platforms: list[dict], folders: list[str]) -> list[dict]:
    found = []
    for platform in platforms:
        if any(settings.is_platform(c, platform) for c in settings.consoles):
            continue
        console = _console(platform)
        folder, problem = None, None
        if console is None:
            problem = "There is no emulator for it here."
        elif console.id in settings.imported:
            problem = f"{console.name} was already added from another RomM platform."
        else:
            names = [str(platform.get("fs_slug")).lower(), *sorted(console.slugs)]
            folder = next((f for name in names for f in folders if f.lower() == name), None)
        found.append(
            {
                "platform": str(platform.get("fs_slug") or platform.get("slug")),
                "name": str(platform.get("custom_name") or platform.get("name") or platform.get("fs_slug")),
                "roms": platform.get("rom_count") or 0,
                "extensions": sorted(console.extensions) if console else [],
                "folder": folder,
                "problem": problem,
            }
        )
    return sorted(found, key=lambda p: (p["problem"] is not None, p["name"].lower()))


@router.get("")
async def consoles(request: Request, db: DB):
    settings = request.app.state.settings
    counts = dict(
        (await db.execute(select(Game.platform, func.count()).where(Game.status == "ready").group_by(Game.platform))).all()
    )
    folders = await asyncio.to_thread(_folders, settings)
    available, error = [], None
    try:
        available = _available(settings, await request.app.state.library.romm.platforms(), folders)
    except RommError as e:
        error = str(e)
    except (AttributeError, TypeError):
        error = "RomM's answer was not in the expected format"
    return {
        "consoles": [
            {
                "id": c.id,
                "name": c.name,
                "games": counts.get(c.id, 0),
                "folder": settings.imported[c.id].folder if c.id in settings.imported else settings.host_roms_of(c),
                "reachable": await asyncio.to_thread(settings.reachable, c),
                "imported": c.id in settings.imported,
            }
            for c in settings.consoles
        ],
        "available": available,
        "folders": folders,
        "error": error,
    }


@router.post("", status_code=201)
async def add(body: NewConsole, request: Request):
    state = request.app.state
    settings = state.settings
    try:
        platforms = await state.library.romm.platforms()
    except RommError as e:
        raise HTTPException(502, str(e)) from e
    folders = await asyncio.to_thread(_folders, settings)
    choice = next((p for p in _available(settings, platforms, folders) if p["platform"] == body.platform), None)
    if choice is None:
        raise HTTPException(409, "RomM does not have that console, or it was already added")
    if choice["problem"]:
        raise HTTPException(409, choice["problem"])
    if body.folder not in folders:
        raise HTTPException(422, "There is no such folder in the ROM library")
    console = _console(next(p for p in platforms if str(p.get("fs_slug") or p.get("slug")) == body.platform))
    if not await asyncio.to_thread(_roms, settings, body.folder, console):
        kinds = ", ".join(sorted(console.extensions))
        raise HTTPException(422, f"The folder {body.folder} has no {console.name} games ({kinds})")
    try:
        await state.library.add_console(console, Import(platform=body.platform, folder=body.folder))
    except RommError as e:
        raise HTTPException(502, f"The console was not added. {e}") from e
    log.info("added %s from the folder %s", console.name, body.folder)
    return {"id": console.id, "name": console.name}


@router.delete("/{console_id}", status_code=204)
async def remove(console_id: str, request: Request):
    state = request.app.state
    if console_id not in state.settings.imported:
        raise HTTPException(404, "That console was not added here")
    await state.library.remove_console(IMPORTABLE[console_id])
