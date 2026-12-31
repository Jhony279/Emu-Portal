import asyncio
import json
import logging
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.background import BackgroundTask

from ..consoles import KNOWN, NDS, Console, console_of
from . import saves
from .. import profiles
from ..deps import DB, CurrentUser
from ..library import find_game, save_name
from ..models import Game, Profile
from ..orchestrator import OrchestratorError
from ..savefile import MAX_UPLOAD, SaveChanged, SaveError, check_folder, current_save, normalise, normalise_folder, read_file, version
from ..security import COOKIE, user_for_token
from ..rooms import Rooms
from ..seeder import LaunchOptions
from ..sessions import PlayError
from ..slots import NoSuchSave

log = logging.getLogger("emu-portal.saves")
router = APIRouter(prefix="/api", tags=["sessions"])

SSE_INTERVAL = 15
SAVE_VERSION = "X-Save-Version"
SAVE_SLOT = "X-Save-Slot"


class Play(BaseModel):
    game_id: int
    layout: Literal["side", "stacked", "main"] | None = None
    online: bool = False  # ignored for games that had no online play
    join: str | None = Field(default=None, max_length=64)  # slug of the player whose party to join
    save: str | None = Field(default=None, max_length=32)  # one of the player's for this game, or "new"
    relay: bool = False  # send this player's stream through the TURN server
    remote: Literal["wiimote", "nunchuk", "sideways", "classic"] | None = None  # Wii: null for the usual one


class PartyChange(BaseModel):
    join: str | None = Field(max_length=64)  # slug of a player, or null to leave


class Watch(BaseModel):
    player: str = Field(max_length=64)
    relay: bool = False


class Seat(BaseModel):
    play: bool  # take a free controller, or give one up


class Swap(BaseModel):
    player: str | None = Field(max_length=64)  # whose controller to ask for, or null to stop asking


class SwapAnswer(BaseModel):
    player: str = Field(max_length=64)  # the spectator who asks
    accept: bool


class Disc(BaseModel):
    disc: int = Field(ge=1, le=20)


class PlayOffline(BaseModel):
    stop: bool = False  # the game this player has running on the server
    save: str | None = Field(default=None, max_length=32)


class SaveChoice(BaseModel):
    games: list[str] = Field(min_length=1, max_length=5000)  # ids from /saves/games
    backups: bool = False


@router.get("/sessions")
async def snapshot(request: Request, user: CurrentUser):
    return request.app.state.sessions.snapshot(user.storage_slug)


@router.post("/sessions/play", status_code=202)
async def play(body: Play, request: Request, user: CurrentUser, db: DB):
    manager = request.app.state.sessions
    game = await find_game(db, body.game_id)
    if game is None:
        raise HTTPException(404, "That game is not in the library")
    info = (await request.app.state.library.info([game]))[game.id]
    if not info.server:
        raise HTTPException(409, "This game has no online play here. Choose Offline play.")
    profile = await db.get(Profile, user.id)
    options = LaunchOptions(
        body.layout,
        body.online if info.online else None,
        info.players,
        profiles.preferences(profile),
        profile.color if profile else None,
        body.remote if body.remote in info.controls else next(iter(info.controls), None),
        info.discs,
    )
    try:
        manager.play(user, game, options, body.join, body.save, body.relay)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e
    return manager.snapshot(user.storage_slug)


@router.post("/games/{game_id}/offline")
async def play_offline(game_id: int, body: PlayOffline, request: Request, user: CurrentUser, db: DB):
    """The save to start with in the browser. SAVE_VERSION goes with every save sent back."""
    game = await find_game(db, game_id)
    if game is None or game.status != "ready":
        raise HTTPException(404, "That game is not in the library")
    try:
        save, slot = await request.app.state.sessions.play_offline(user, game, body.stop, body.save)
    except NoSuchSave as e:
        raise HTTPException(404, str(e)) from e
    except SaveError as e:
        raise HTTPException(422, str(e)) from e
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e
    except OrchestratorError as e:
        raise HTTPException(502, str(e)) from e
    except OSError as e:
        log.warning("%s: cannot read a save: %s", user.storage_slug, e)
        raise HTTPException(500, "Your save could not be read.") from e
    headers = {"Cache-Control": "no-store", SAVE_VERSION: version(save), SAVE_SLOT: slot}
    if save is None:
        return Response(status_code=204, headers=headers)
    return Response(save, media_type="application/octet-stream", headers=headers)


@router.post("/sessions/active", status_code=204)
async def active(request: Request, user: CurrentUser):
    """The player's page sends this while they press something. With WebRTC, their input does not pass through here."""
    request.app.state.sessions.active(user.storage_slug)


@router.post("/sessions/party", status_code=204)
async def change_party(body: PartyChange, request: Request, user: CurrentUser):
    try:
        request.app.state.sessions.change_party(user.storage_slug, body.join)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/watch", status_code=204)
async def watch(body: Watch, request: Request, user: CurrentUser):
    try:
        request.app.state.sessions.watch(user, body.player, body.relay)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/seat", status_code=204)
async def change_seat(body: Seat, request: Request, user: CurrentUser):
    rooms = Rooms(request.app.state.sessions)
    try:
        (rooms.sit if body.play else rooms.stand)(user.storage_slug)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/swap", status_code=204)
async def ask_to_swap(body: Swap, request: Request, user: CurrentUser):
    try:
        Rooms(request.app.state.sessions).ask(user.storage_slug, body.player)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/swap/answer", status_code=204)
async def answer_swap(body: SwapAnswer, request: Request, user: CurrentUser):
    try:
        Rooms(request.app.state.sessions).answer(user.storage_slug, body.player, body.accept)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/fallback", status_code=204)
async def fall_back(request: Request, user: CurrentUser):
    """The player's page cannot get a WebRTC connection."""
    try:
        await request.app.state.sessions.fall_back(user.storage_slug)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/reset", status_code=204)
async def reset(request: Request, user: CurrentUser):
    try:
        request.app.state.sessions.reset_console(user.storage_slug)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/disc", status_code=204)
async def change_disc(body: Disc, request: Request, user: CurrentUser):
    try:
        request.app.state.sessions.change_disc(user.storage_slug, body.disc)
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e


@router.post("/sessions/stop", status_code=204)
async def stop(request: Request, user: CurrentUser):
    try:
        await request.app.state.sessions.stop(user.storage_slug)
    except OrchestratorError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/events")
async def events(request: Request, user: CurrentUser):
    """Live session updates (Server-Sent Events)."""
    state = request.app.state
    username, slug, token = user.username, user.storage_slug, request.cookies.get(COOKIE)

    async def stream():
        state.hub.connect(username)
        try:
            seen = -1
            while True:
                async with state.db.session() as db:
                    if await user_for_token(db, token) is None:
                        yield "event: signed-out\ndata: {}\n\n"
                        return
                    changed = state.hub.version != seen
                    if changed:
                        seen = state.hub.version
                        shown = {slug, *state.sessions.sessions, *state.chat.speakers()}
                        people = await profiles.people(db, shown, set(state.hub.online))
                if changed:
                    yield f"data: {json.dumps(state.sessions.snapshot(slug) | {'people': people})}\n\n"
                else:
                    yield ": ping\n\n"
                await state.hub.wait(seen, SSE_INTERVAL)
        finally:
            state.hub.disconnect(username)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.put("/games/{game_id}/save")
async def upload_save(
    game_id: int,
    request: Request,
    user: CurrentUser,
    db: DB,
    base: str | None = None,
    backup: bool = True,
    slot: str | None = None,
    add: str | None = None,
):
    """The request body is the save file.

    Offline play sends `base`, the version it last had from here. If the save has another
    version by now, it is left alone and the answer is 412. Such a player saves often, so
    `backup` is only set for the first save of each game played.

    `slot` is the save to replace, by default the active one. With `add`, the name for it, the
    save is put next to the others instead.
    """
    state = request.app.state
    game = await find_game(db, game_id)
    if game is None or game.status != "ready":
        raise HTTPException(404, "That game is not in the library")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That file is too large to be a save.")
    info = (await state.library.info([game]))[game.id]
    try:
        if (console := console_of(game.rel_path)).folder_saves:
            title = await asyncio.to_thread(save_name, state.settings, game.rel_path)
            save = await asyncio.to_thread(normalise_folder, bytes(data), title, console)
        else:
            save = normalise(bytes(data), info.save_size, console)
        if add is not None:
            name = saves.clean(add)
            slot = await state.sessions.with_slots(user.storage_slug, game.rel_path, lambda s: s.add(save, name))
            state.romm_saves.soon(user.storage_slug, game.rel_path)
            kept = None
        else:
            kept = await state.sessions.replace_save(user.storage_slug, game.rel_path, save, base, backup, slot)
    except NoSuchSave as e:
        raise HTTPException(404, str(e)) from e
    except SaveChanged as e:
        raise HTTPException(412, str(e), headers={SAVE_VERSION: e.current}) from e
    except SaveError as e:
        raise HTTPException(422, str(e)) from e
    except PlayError as e:
        raise HTTPException(e.status, str(e)) from e
    except OSError as e:
        log.warning("%s: cannot store an uploaded save: %s", user.storage_slug, e)
        raise HTTPException(500, "The save could not be stored. Your old save was not changed.") from e
    if base is None:
        log.info("%s uploaded a save for %s", user.storage_slug, game.name)
    if not base:  # perhaps the first one of this game
        state.hub.library += 1
        state.hub.notify()
    return {"backup": kept, "version": version(save)}


def _files(folder: Path) -> list[Path]:
    # The game container can write here, so links are not followed out of the folder.
    if folder.is_symlink() or not folder.is_dir():
        return []
    files = [p for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()]
    root = folder.resolve()
    return [p for p in files if p.resolve().is_relative_to(root)]


@dataclass
class SavedGame:
    current: list[Path] = field(default_factory=list)  # on the 3DS and Wii, the files that become one zip
    backups: list[Path] = field(default_factory=list)


def _saved_games(saves: Path, backups: Path, console: Console) -> dict[str, SavedGame]:
    """Save files by game. The key is what the emulator calls the save, see library.save_name."""
    found: dict[str, SavedGame] = defaultdict(SavedGame)
    try:
        check_folder(saves, console)
    except OSError as e:
        log.warning("%s", e)
        return {}
    for p in _files(saves):
        first, *rest = p.relative_to(saves).parts
        if console.folder_saves:
            # On the 3DS, without its .metadata alone, which a game has before it saves anything.
            if rest[:1] == ["data"] and not p.name.endswith(".metadata"):
                found[first].current.append(p)
        elif not first.startswith("."):  # an upload being written
            found[first if rest else Path(first).stem].current.append(p)
    for p in _files(backups):
        found[p.relative_to(backups).parts[0]].backups.append(p)
    return dict(found)


def _split(save_id: str) -> tuple[Console, str]:
    """The console and the ROM name of an id from /saves/games. DS games have no prefix."""
    if "/" not in save_id:
        return NDS, save_id
    prefix, _, stem = save_id.partition("/")
    if prefix not in KNOWN:
        raise HTTPException(404, "There is no such save")
    return KNOWN[prefix], stem


def _list_saves(saves: Path, backups: Path, console: Console) -> list[dict]:
    result = []
    for key, game in _saved_games(saves, backups, console).items():
        stats = [p.stat() for p in game.current or game.backups]
        result.append(
            {
                "id": key if console is NDS else f"{console.id}/{key}",
                "platform": console.id,
                "size": sum(s.st_size for s in stats) if game.current else None,  # null: only backups are left
                "modified": max(s.st_mtime for s in stats),
                "backups": len(game.backups),
            }
        )
    return result


def _zip(entries: list[tuple[Path | bytes, Path]]) -> Path:
    with tempfile.NamedTemporaryFile(prefix="emu-portal-", suffix=".zip", delete=False) as tmp:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
            for source, name in entries:
                if isinstance(source, bytes):
                    archive.writestr(str(name), source)
                else:
                    archive.write(source, name)
        return Path(tmp.name)


@router.get("/saves/games")
async def saved_games(request: Request, user: CurrentUser, db: DB):
    """The games this player has saves for, latest first."""
    state = request.app.state
    seeder = state.orchestrator.seeder
    slug = user.storage_slug
    found = []
    for c in KNOWN.values():  # also of consoles that were removed
        found += await asyncio.to_thread(_list_saves, seeder.saves_dir(slug, c), seeder.backups_dir(slug, c), c)
    known = [g for g in await db.scalars(select(Game)) if g.rel_path]
    games = {(g.platform, PurePosixPath(g.rel_path).stem): g for g in known}
    titles = {g.id: g for g in known if KNOWN[g.platform].folder_saves}
    for game_id, info in (await state.library.info(list(titles.values()))).items():
        games[titles[game_id].platform, info.title_id[8:]] = titles[game_id]
    for save in found:
        stem = _split(save["id"])[1]
        game = games.get((save["platform"], stem))
        save |= {"game_id": game and game.id, "name": game.name if game else stem}
    return sorted(found, key=lambda s: -s["modified"])


@router.post("/saves/download")
async def download_saves(body: SaveChoice, request: Request, user: CurrentUser):
    """The saves of the chosen games: the file itself if it is only one, otherwise a zip."""
    seeder = request.app.state.orchestrator.seeder
    slug = user.storage_slug
    folders = {c: (seeder.saves_dir(slug, c), seeder.backups_dir(slug, c)) for c in KNOWN.values()}
    found = {c: await asyncio.to_thread(_saved_games, *folders[c], c) for c in folders}
    entries = []
    for key in dict.fromkeys(body.games):
        console, stem = _split(key)
        saved = found[console].get(stem)
        if saved is None:
            raise HTTPException(404, f"There is no save for {stem} any more. Reopen this list.")
        saves_dir, backups_dir = folders[console]
        top = Path() if console is NDS else Path(console.id)
        if console.folder_saves and saved.current:
            packed = await asyncio.to_thread(current_save, saves_dir, stem, console)
            entries += [(packed, top / f"{stem}.zip")] if packed else []
        else:
            entries += [(p, top / p.relative_to(saves_dir)) for p in saved.current]
        if body.backups or not saved.current:
            entries += [(p, top / "backups" / p.relative_to(backups_dir)) for p in saved.backups]
    if len(entries) == 1:
        data = entries[0][0]
        if isinstance(data, Path):
            data = await asyncio.to_thread(read_file, data)
        if data is None:
            raise HTTPException(404, "That save is gone. Reopen this list.")
        name = quote(entries[0][1].name, safe="")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-store", "Content-Disposition": f"attachment; filename*=utf-8''{name}"},
        )
    archive = await asyncio.to_thread(_zip, entries)
    return FileResponse(
        archive,
        media_type="application/zip",
        filename=f"saves-{slug}-{datetime.now():%Y%m%d-%H%M}.zip",
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(archive.unlink, missing_ok=True),
    )
