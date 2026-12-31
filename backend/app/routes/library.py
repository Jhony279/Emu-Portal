import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from .. import discs, versions
from ..consoles import PSX, console_of
from ..deps import DB, CurrentUser
from ..library import find_game, rom_file
from .saves import count_saves
from ..seeder import bios_status

router = APIRouter(prefix="/api/games", tags=["library"])


@router.get("")
async def games(request: Request, user: CurrentUser):
    library = request.app.state.library
    last = await library.last_sync()
    games = await library.games()
    info = await library.info(games)
    same = versions.group(games, info, library.checksums)
    own, everyone = await library.plays(user.id)
    saves = await asyncio.to_thread(count_saves, request.app.state, user.storage_slug, games, info)
    settings = request.app.state.settings
    bios = await asyncio.to_thread(bios_status, settings.bios_dir)
    return {
        "games": [
            {
                "id": g.id,
                "file": g.fs_name,
                "platform": g.platform,
                "size": g.size,
                # ROMs of the same game share a group. The lowest rank is the one to offer first.
                **same[g.id],
                "version": ", ".join(versions.tags(g.fs_name)),
                "status": g.status,
                "regions": g.regions,
                "has_cover": bool(g.cover_path),
                "cover": library.cover_version(g),
                "players": info[g.id].players,
                "rating": g.rating,
                "added": g.added.isoformat() if g.added else None,
                "my_last_played": own[g.rel_path].last_played.isoformat() if g.rel_path in own else None,
                "my_plays": own[g.rel_path].count if g.rel_path in own else 0,
                "my_saves": saves.get(g.id, 0),
                "players_here": everyone.get(g.rel_path, (0, 0))[0],
                "plays_here": everyone.get(g.rel_path, (0, 0))[1],
                # Where it can be played: in a container, and in the browser.
                "server": info[g.id].server and bool(settings.host_roms_of(console_of(g.rel_path or g.fs_name))),
                "browser": settings.fits_browser(console_of(g.rel_path or g.fs_name), g.size),
                "genres": info[g.id].genres,
                "multi_card": info[g.id].multi_card,
                "download_play": info[g.id].download_play,
                "online": info[g.id].online,
                "discs": info[g.id].discs,
                "controls": info[g.id].controls,
                "code": info[g.id].code,
                "revision": info[g.id].revision,
                "crc32": library.checksums.get(g.rel_path) if g.status == "ready" else None,
            }
            for g in games
        ],
        "last_sync": last.isoformat() if last else None,
        # DS Download Play starts from the DS menu, which only a real BIOS has.
        "bios_ready": all(state == "ok" for state in bios.values()),
        "online_ready": bool(settings.wfc_dns),
        # Addresses by console, with {id} for the game.
        "romm_play": {
            console: f"{settings.romm_public_url}/rom/{{id}}/{player}"
            for console, player in (await library.romm_players()).items()
        }
        if settings.romm_public_url
        else None,
    }


@router.get("/{game_id}/cover")
async def cover(game_id: int, request: Request, db: DB, _: CurrentUser):
    game = await find_game(db, game_id)
    found = await request.app.state.library.cover(game) if game else None
    if found is None:
        raise HTTPException(404, "No cover")
    path, kind, current = found
    # Pages ask with the version in the address, so a new picture has a new one.
    keep = "private, max-age=86400" if current else "no-store"
    return FileResponse(path, media_type=kind, headers={"Cache-Control": keep})


async def _file(game_id: int, request: Request, db: DB) -> Path:
    game = await find_game(db, game_id)
    path = rom_file(request.app.state.settings, game.rel_path) if game and game.status == "ready" else None
    if path is None:
        raise HTTPException(404, "That game is not in the library")
    return path


def _discs(rom: Path) -> list[dict]:
    """The tracks get plain names, as some have characters that an emulator in the browser cannot open."""
    found = []
    for n, disc in enumerate(discs.discs(rom), 1):
        tracks = discs.files(disc)
        names = {file.name: f"disc{n}-{i}{file.suffix.lower()}" for i, file in enumerate(tracks, 1)}
        found.append(
            {
                "cue": discs.cue(disc, names) if disc.suffix.lower() == ".cue" else None,
                "files": [{"name": names[file.name], "size": file.stat().st_size} for file in tracks],
            }
        )
    return found


@router.get("/{game_id}/discs")
async def game_discs(game_id: int, request: Request, db: DB, _: CurrentUser):
    """The files of a PlayStation game, for offline play."""
    path = await _file(game_id, request, db)
    if console_of(path.name) is not PSX:
        raise HTTPException(404, "That game has no discs")
    return await asyncio.to_thread(_discs, path)


@router.get("/{game_id}/discs/{disc}/{track}")
async def disc_track(game_id: int, disc: int, track: int, request: Request, db: DB, _: CurrentUser):
    path = await _file(game_id, request, db)
    if console_of(path.name) is not PSX:
        raise HTTPException(404, "That game has no discs")

    def find() -> Path | None:
        every = discs.discs(path)
        tracks = discs.files(every[disc - 1]) if 0 < disc <= len(every) else []
        return tracks[track - 1] if 0 < track <= len(tracks) else None

    file = await asyncio.to_thread(find)
    if file is None:
        raise HTTPException(404, "That disc has no such track")
    return FileResponse(file, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.api_route("/{game_id}/rom/{name}", methods=["GET", "HEAD"])
async def rom(game_id: int, name: str, request: Request, db: DB, _: CurrentUser):
    """The game itself, for offline play. `name` is what the emulator calls the file and its save."""
    path = await _file(game_id, request, db)
    # The emulator keeps its own copy in the browser.
    return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})
