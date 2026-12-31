"""A player's saves for one game: which there are, their names and pictures."""

from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import profiles, slots
from ..catalog import Info
from ..consoles import KNOWN, Console, console_of
from ..deps import DB, CurrentUser
from ..library import find_game
from ..models import Game
from ..savefile import SaveError
from ..sessions import PlayError
from ..slots import LIMIT, LONGEST_NAME, NoSuchSave

router = APIRouter(prefix="/api/games/{game_id}/saves", tags=["saves"])


class Name(BaseModel):
    name: str = Field(min_length=1, max_length=200)


def clean(name: str) -> str:
    return " ".join("".join(c for c in name if c.isprintable()).split())[:LONGEST_NAME].strip()


def count_saves(state, slug: str, games: list[Game], info: dict[int, Info]) -> dict[int, int]:
    """How many saves this player has, by game."""
    seeder = state.orchestrator.seeder

    def saved(console: Console) -> set[str]:
        folder = seeder.saves_dir(slug, console)
        try:
            if console.folder_saves:
                return {f.name for f in folder.iterdir() if (f / "data").is_dir()}
            return {f.stem for f in folder.iterdir() if f.suffix == console.save_ext}
        except OSError:
            return set()

    names = {
        g.id: info[g.id].title_id[8:] if KNOWN[g.platform].folder_saves else PurePosixPath(g.rel_path).stem
        for g in games
        if g.status == "ready"
    }
    used = {g.platform for g in games}
    found = slots.counts(seeder.slots_dir(slug), saved, [c for c in KNOWN.values() if c.id in used])
    return {g.id: found.get((g.platform, names[g.id]), 0) for g in games if g.id in names}


async def _run(game_id: int, request: Request, user, db, action, using: str | None = None):
    """`using` is a save that no running game may have open."""
    game = await find_game(db, game_id)
    if game is None or game.status != "ready":
        raise HTTPException(404, "That game is not in the library")
    manager = request.app.state.sessions
    try:
        if using is not None:
            manager.check_save(user.storage_slug, game.rel_path, using)
        return game, await manager.with_slots(user.storage_slug, game.rel_path, action)
    except NoSuchSave as e:
        raise HTTPException(404, str(e)) from e
    except SaveError as e:
        raise HTTPException(422, str(e)) from e
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e
    except OSError as e:
        raise HTTPException(500, "Your saves could not be read.") from e


@router.get("")
async def list_saves(game_id: int, request: Request, user: CurrentUser, db: DB):
    game = await find_game(db, game_id)
    problem = await request.app.state.romm_saves.sync(user.storage_slug, game.rel_path) if game else None
    try:
        _, found = await _run(game_id, request, user, db, lambda s: s.list())
    except HTTPException as e:
        if not isinstance(e.__cause__, NoSuchSave):
            raise
        found = []  # this game does not tell where it keeps its save
    return {"saves": found, "limit": LIMIT, "romm": problem}


@router.patch("/{slot}", status_code=204)
async def rename(game_id: int, slot: str, body: Name, request: Request, user: CurrentUser, db: DB):
    name = clean(body.name)
    if not name:
        raise HTTPException(422, "Give the save a name")
    await _run(game_id, request, user, db, lambda s: s.rename(slot, name))


@router.delete("/{slot}", status_code=204)
async def delete(game_id: int, slot: str, request: Request, user: CurrentUser, db: DB):
    await _run(game_id, request, user, db, lambda s: s.delete(slot), using=slot)
    request.app.state.hub.library += 1
    request.app.state.hub.notify()


@router.get("/{slot}/file")
async def download(game_id: int, slot: str, request: Request, user: CurrentUser, db: DB):
    game, data = await _run(game_id, request, user, db, lambda s: s.read(slot))
    if data is None:
        raise HTTPException(404, "Nothing is saved there yet")
    name = quote(PurePosixPath(game.rel_path).stem + console_of(game.rel_path).save_ext, safe="")
    return Response(
        data,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "Content-Disposition": f"attachment; filename*=utf-8''{name}"},
    )


@router.put("/{slot}/picture", status_code=204)
async def set_picture(game_id: int, slot: str, request: Request, user: CurrentUser, db: DB):
    """The request body is a small JPEG of the game, which the browser makes."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > profiles.MAX_PICTURE:
            raise HTTPException(413, "That picture is too large")
    size = profiles.jpeg_size(bytes(data))
    if size is None or not all(0 < side <= profiles.MAX_SIDE for side in size):
        raise HTTPException(422, "That is not a picture Emu-Portal can use")
    await _run(game_id, request, user, db, lambda s: s.set_picture(slot, bytes(data)))


@router.get("/{slot}/picture")
async def picture(game_id: int, slot: str, request: Request, user: CurrentUser, db: DB):
    # Only for a save in the list, so that `slot` cannot lead to another file.
    def find(s: slots.Slots):
        return s.picture(slot) if any(x["id"] == slot for x in s.list()) else None

    _, file = await _run(game_id, request, user, db, find)
    if file is None or not file.is_file():
        raise HTTPException(404, "No picture")
    # The address has the version in it, so a new picture gets a new address.
    return FileResponse(file, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})
