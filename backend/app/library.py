import asyncio
import glob
import hashlib
import json
import logging
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import cartridges, catalog, discs, genres, snes, versions
from .catalog import UNKNOWN, Info
from .config import Import, Settings
from .consoles import IMPORTABLE, NDS, PSX, SNES, WII, Console, console_of
from .db import Database
from .events import EventHub
from .models import Game, Meta, Play, RomFile, utcnow
from .romm import RommClient, RommError, ScanBusy

log = logging.getLogger("emu-portal.library")

SCAN_POLL = 3.0  # seconds
SCAN_LIMIT = 3600.0

ARCHIVES = {".zip", ".7z", ".rar", ".gz", ".xz", ".zst", ".tar"}


def safe_rom(roms_dir: Path, rel_path: str) -> Path | None:
    """The real file for a library path, or None if it is absent or leaves the ROM folder."""
    if not rel_path:
        return None
    root = roms_dir.resolve()
    try:
        target = (root / rel_path).resolve()
    except (OSError, ValueError):
        return None
    return target if target.is_relative_to(root) and target.is_file() else None


def rom_file(settings: Settings, rel_path: str) -> Path | None:
    return safe_rom(settings.roms_of(console_of(rel_path)), rel_path)


def lookup(rom: Path) -> Info:
    """Raises OSError if the ROM cannot be read."""
    readers = {NDS: catalog, SNES: snes}
    info = readers.get(console_of(rom.name), cartridges).lookup(rom)
    # Wii games are often named after the disc's code. The extension is only cut off again.
    name = f"{info.title}.wbfs" if info.title else rom.name
    return replace(info, genres=genres.of(name, info.genres))


def save_name(settings: Settings, rel_path: str) -> str:
    """What the emulators name the save of a game after: the ROM file, on the 3DS and Wii the title.

    Empty if the ROM does not tell.
    """
    if not console_of(rel_path).folder_saves:
        return PurePosixPath(rel_path).stem
    rom = rom_file(settings, rel_path)
    try:
        return cartridges.lookup(rom).title_id[8:] if rom else ""
    except OSError:
        return ""


def _rating(rom: dict) -> float | None:
    value = (rom.get("metadatum") or {}).get("average_rating")
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def _added(rom: dict) -> datetime | None:
    try:
        added = datetime.fromisoformat(rom["created_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return added if added.tzinfo else added.replace(tzinfo=timezone.utc)


def title_of(settings: Settings, rel_path: str) -> str:
    """The same for games that can be played together: every region, revision and hack of a DS
    game, for example, which keep its cartridge code. SNES and N64 players need the very same ROM.
    """
    console = console_of(rel_path)
    rom = rom_file(settings, rel_path)
    try:
        if console is not NDS:
            return (cartridges.family(rom, console) if rom else "") or rel_path
        code = catalog.lookup(rom).code if rom else ""
    except OSError:
        code = ""
    return code[:3] or rel_path


def locate(roms_dir: Path, rom: dict, console: Console = NDS) -> tuple[str, str]:
    """Match a RomM entry to the mounted folder: (path relative to it, status)."""
    platform_dir = str(rom.get("fs_path") or "").strip("/")
    candidates = [str(rom["fs_name"])]
    for file in rom.get("files") or []:
        full = str(file.get("full_path") or "").lstrip("/")
        if platform_dir and full.startswith(platform_dir + "/"):
            full = full[len(platform_dir) + 1 :]
        if full and full not in candidates:
            candidates.append(full)

    archived, ready = "", []
    for rel in candidates:
        if safe_rom(roms_dir, rel) is None:
            continue
        suffix = PurePosixPath(rel).suffix.lower()
        if suffix in console.extensions:
            ready.append(rel)
        if suffix in ARCHIVES and not archived:
            archived = rel
    if ready:
        return _main_file(ready, console), "ready"
    return (archived, "archived") if archived else ("", "missing")


def _main_file(files: list[str], console: Console) -> str:
    """The file that stands for the whole game, which can have several discs in one folder."""
    if console is not PSX:
        return files[0]

    def order(rel: str) -> tuple:
        name = PurePosixPath(rel).name
        return not name.lower().endswith(".m3u"), discs.number(name) or 0, len(name), name

    return min(files, key=order)


def local_id(rel_path: str) -> int:
    """For a game RomM has not found yet. Negative, so it is never one of RomM's."""
    return -1 - zlib.crc32(rel_path.encode())


async def find_game(db: AsyncSession, game_id: int) -> Game | None:
    """Also by the id a game had before RomM found it, which open pages may still use."""
    game = await db.get(Game, game_id)
    if game is None and game_id < 0:
        game = next((g for g in await db.scalars(select(Game)) if g.rel_path and local_id(g.rel_path) == game_id), None)
    return game


def image_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


@dataclass
class Rescan:
    """What the last rescan did, or how far it is."""

    running: bool = True
    step: str = "Reading the game folders"
    added: list[str] = field(default_factory=list)
    note: str | None = None  # why RomM did not scan
    error: str | None = None


class Library:
    def __init__(self, settings: Settings, db: Database, romm: RommClient, hub: EventHub):
        self.settings, self.db, self.romm, self.hub = settings, db, romm, hub
        self._sync_lock = asyncio.Lock()
        self._cover_slots = asyncio.Semaphore(6)
        self._info: dict[str, Info] = {}
        self._info_lock = asyncio.Lock()
        self._checksum_lock = asyncio.Lock()
        self._import_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self.checksums: dict[str, str] = {}  # by rel_path
        self.last_error: str | None = None
        self.last_rescan: Rescan | None = None
        self.on_sync: Callable[[dict[str, int]], None] = lambda ids: None  # gets the new ids by path

    @property
    def syncing(self) -> bool:
        return self._sync_lock.locked()

    async def sync(self) -> int:
        """Replace the cached library with RomM's. On failure the old cache stays."""
        if self.syncing:
            raise RommError("A sync is already running")
        async with self._sync_lock:
            try:
                roms = [found async for found in self.romm.roms()]
                rows = await asyncio.to_thread(self._rows, roms)
                streamed = await self._streamed()
            except RommError as e:
                self.last_error = str(e)
                raise
            except (KeyError, TypeError, ValueError) as e:
                log.exception("unexpected RomM response")
                self.last_error = "RomM's answer was not in the expected format"
                raise RommError(self.last_error) from e
            async with self.db.session() as db:
                await db.execute(delete(Game))
                db.add_all(rows)
                await db.merge(Meta(key="romm_streamed", value=streamed))
                await db.merge(Meta(key="last_sync", value=utcnow().isoformat()))
                await db.merge(Meta(key="consoles", value=self._consoles()))
                await db.commit()
            self.last_error = None
            self._info = {}  # files may have been replaced
            self.on_sync({g.rel_path: g.id for g in rows if g.rel_path})
            self.hub.library += 1
            self.hub.notify()
            self.start_checksums()
            log.info("library synced: %d games", len(rows))
            return len(rows)

    async def load_imports(self) -> None:
        async with self.db.session() as db:
            meta = await db.get(Meta, "imported")
        added = json.loads(meta.value) if meta else {}
        self.settings.imported = {c: Import(**v) for c, v in added.items() if c in IMPORTABLE}

    async def _set_imports(self, imported: dict[str, Import]) -> None:
        async with self.db.session() as db:
            await db.merge(Meta(key="imported", value=json.dumps({c: asdict(v) for c, v in imported.items()})))
            await db.commit()
        self.settings.imported = imported

    async def add_console(self, console: Console, added: Import) -> None:
        """Returns once its games are listed. If RomM fails, nothing has changed."""
        async with self._import_lock:
            before = self.settings.imported
            await self._set_imports(before | {console.id: added})
            try:
                while self.syncing:
                    await asyncio.sleep(0.2)
                await self.sync()
            except BaseException:
                await self._set_imports(before)
                raise

    async def remove_console(self, console: Console) -> None:
        """Takes its games off the list. The files and everyone's saves stay."""
        async with self._import_lock:
            await self._set_imports({c: v for c, v in self.settings.imported.items() if c != console.id})
            async with self._sync_lock:  # one that is running may still add them
                async with self.db.session() as db:
                    await db.execute(delete(Game).where(Game.platform == console.id))
                    await db.commit()
            self.hub.library += 1
            self.hub.notify()

    def rescan(self) -> None:
        """Look for new games in the ROM folders now, and have RomM do the same if it lets us."""
        if self.last_rescan and self.last_rescan.running:
            raise RommError("A rescan is already running")
        self.last_rescan = state = Rescan()
        task = asyncio.create_task(self._rescan(state))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _rescan(self, state: Rescan) -> None:
        async def sync() -> None:
            while self.syncing:
                await asyncio.sleep(0.2)
            await self.sync()
            state.added = [g.name for g in await self.games() if g.status == "ready" and g.rel_path not in before]

        try:
            before = {g.rel_path for g in await self.games() if g.status == "ready"}
            await sync()  # new games can be played from here on, by their file names
            try:
                await self._scan(state)
            except RommError as e:
                state.note = str(e)
                log.info("RomM did not scan: %s", e)
            else:
                state.step = "Fetching names and covers"
                await sync()
        except RommError as e:
            state.error = str(e)
        except Exception:
            log.exception("rescan failed")
            state.error = "The rescan failed. The portal's log has the details."
        finally:
            state.running = False

    async def _scan(self, state: Rescan) -> None:
        """Returns once RomM has finished scanning."""
        loop = asyncio.get_running_loop()
        end = loop.time() + SCAN_LIMIT
        task_id, failures = None, 0
        while loop.time() < end:
            try:
                if task_id is None:
                    state.step = "Asking RomM to scan"
                    task_id = await self.romm.start_scan()
                status, stats = await self.romm.scan_state(task_id)
                failures = 0
            except ScanBusy:
                state.step = "Waiting for a scan that RomM is already running"
            except RommError:
                failures += 1
                if task_id is None or failures == 5:
                    raise
            else:
                if status == "finished":
                    return
                if status in ("failed", "stopped", "canceled"):
                    raise RommError(f"its scan ended as {status}")
                done, total = stats.get("scanned_roms") or 0, stats.get("total_roms") or 0
                state.step = f"RomM is scanning ({done} of {total} files)" if total else "RomM is scanning"
            await asyncio.sleep(SCAN_POLL)
        raise RommError("its scan is taking more than an hour")

    def _consoles(self) -> str:
        """What the library was made for."""
        return ";".join(f"{c.id}={','.join(sorted(self.settings.platform_slugs(c)))}" for c in self.settings.consoles)

    async def _streamed(self) -> str:
        try:
            return ",".join(sorted(await self.romm.streamed()))
        except (RommError, AttributeError, TypeError):
            return ""  # older RomM, or streaming is not set up

    async def romm_players(self) -> dict[str, str]:
        """The RomM page that plays a game, by console: /rom/<id>/<this>."""
        async with self.db.session() as db:
            meta = await db.get(Meta, "romm_streamed")
        streamed = meta.value.split(",") if meta else []
        ids = [console.id for console in self.settings.consoles]
        return {c: "stream" if c in streamed else "ejs" for c in ids}

    def start_checksums(self) -> None:
        async def run():
            try:
                await self.info(await self.games())  # before anyone opens the page
                await self.update_checksums()
            except Exception:
                log.exception("checksums failed")

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def update_checksums(self) -> None:
        """Checksum every ROM that is new or changed, except discs, of which there can be 100 GB. Slow the first time, so run it in the background."""
        async with self._checksum_lock:
            async with self.db.session() as db:
                known = {f.rel_path: f for f in await db.scalars(select(RomFile))}
            current = {}
            for game in await self.games():
                if game.status != "ready" or console_of(game.rel_path) in (PSX, WII):
                    continue
                try:
                    file = await asyncio.to_thread(self._checksum, game.rel_path, known.get(game.rel_path))
                except OSError as e:
                    log.warning("cannot read %s: %s", game.rel_path, e)
                    continue
                if file is None:
                    continue
                current[file.rel_path] = file.crc32
                if file is not known.get(file.rel_path):
                    async with self.db.session() as db:
                        await db.merge(file)
                        await db.commit()
            if self.checksums != current:
                self.checksums = current
                self.hub.library += 1
                self.hub.notify()

    def _checksum(self, rel: str, known: RomFile | None) -> RomFile | None:
        rom = rom_file(self.settings, rel)
        if rom is None:
            return None
        stat = rom.stat()
        if known and (known.size, known.mtime_ns) == (stat.st_size, stat.st_mtime_ns):
            return known
        crc = 0
        with rom.open("rb") as f:
            while chunk := f.read(1 << 20):
                crc = zlib.crc32(chunk, crc)
        return RomFile(rel_path=rel, size=stat.st_size, mtime_ns=stat.st_mtime_ns, crc32=f"{crc:08X}")

    def _rows(self, roms: list[tuple[Console, dict]]) -> list[Game]:
        rows = {}
        for console, rom in roms:
            rel, status = locate(self.settings.roms_of(console), rom, console)
            if status == "missing" and PurePosixPath(rom["fs_name"]).suffix.lower() not in console.extensions | ARCHIVES:
                continue  # RomM also lists folders and save files that lie between the games
            size = rom.get("fs_size_bytes") or 0
            name = rom.get("name") or rom.get("fs_name_no_tags") or rom["fs_name"]
            if status == "ready" and console in (PSX, WII):
                file = rom_file(self.settings, rel)
                if console is PSX and not self._leads(file):
                    continue
                size, name = self._disc_size(file, size), self._disc_name(file, rom["fs_name"], name)
            rows[rom["id"]] = Game(
                id=rom["id"],
                name=name,
                fs_name=rom["fs_name"],
                platform=console.id,
                rel_path=rel,
                size=size,
                status=status,
                regions=", ".join(rom.get("regions") or []),
                # With RomM's ?ts= of the last change, as a new picture gets the same path.
                cover_path=rom.get("path_cover_large") or rom.get("path_cover_small") or "",
                rating=_rating(rom),
                added=_added(rom),
                genres=",".join(genres.from_romm((rom.get("metadatum") or {}).get("genres") or [])),
            )
        known = {g.rel_path for g in rows.values()}
        for console in self.settings.consoles:
            for game in self._unlisted(console, known):
                rows[game.id] = game
        return list(rows.values())

    @staticmethod
    def _leads(file: Path) -> bool:
        """Whether it stands for its game, and is not a later disc of one."""
        try:
            return discs.leads(file)
        except OSError:
            return True

    @staticmethod
    def _disc_size(file: Path, listed: int) -> int:
        """What is really played: a .cue is tiny, and Wii games over 4 GB continue in a .wbf1."""
        try:
            if console_of(file.name) is PSX:
                return discs.size(file)
            return sum(f.stat().st_size for f in file.parent.glob(f"{glob.escape(file.stem)}.wbf*")) or listed
        except OSError:
            return listed

    @staticmethod
    def _disc_name(file: Path, fs_name: str, name: str) -> str:
        """Wii files are often named after the disc's code, which tells RomM and people nothing."""
        if console_of(file.name) is not WII or versions.name_key(name) != versions.file_key(fs_name):
            return name
        try:
            return cartridges.lookup(file).title or name
        except OSError:
            return name

    def _unlisted(self, console: Console, known: set[str]) -> list[Game]:
        """ROMs in a console's folder that RomM has not found yet."""
        found = []
        root = self.settings.roms_of(console)
        try:
            entries = sorted(root.iterdir())
        except OSError:
            return []
        folders = {rel.split("/")[0] for rel in known if "/" in rel}
        for entry in entries:
            if entry.name in known or entry.name in folders or entry.name.startswith("."):
                continue
            rel = entry.name
            if console in (PSX, WII) and entry.is_dir():
                inside = [f"{rel}/{f.name}" for f in sorted(entry.iterdir()) if f.suffix.lower() in console.extensions]
                if not inside:
                    continue
                rel = _main_file(inside, console)
            elif entry.suffix.lower() not in console.extensions:
                continue
            file = safe_rom(root, rel)
            if file is None or (console is PSX and not self._leads(file)):
                continue
            stat = file.stat()
            name, size = versions.title(entry.name), stat.st_size
            if console in (PSX, WII):
                size, name = self._disc_size(file, size), self._disc_name(file, entry.name, name)
            found.append(
                Game(
                    id=local_id(rel),
                    name=name,
                    fs_name=entry.name,
                    platform=console.id,
                    rel_path=rel,
                    size=size,
                    status="ready",
                    added=datetime.fromtimestamp(stat.st_ctime, timezone.utc),  # when it was put there
                )
            )
        return found

    async def last_sync(self) -> datetime | None:
        async with self.db.session() as db:
            meta = await db.get(Meta, "last_sync")
            return datetime.fromisoformat(meta.value) if meta else None

    async def games(self) -> list[Game]:
        async with self.db.session() as db:
            return list(await db.scalars(select(Game).order_by(Game.name.collate("NOCASE"), Game.id)))

    async def plays(self, user_id: int) -> tuple[dict[str, Play], dict[str, tuple[int, int]]]:
        """By ROM path: this user's own plays, and (players, plays) over everyone."""
        async with self.db.session() as db:
            own = {p.rel_path: p for p in await db.scalars(select(Play).where(Play.user_id == user_id))}
            totals = await db.execute(select(Play.rel_path, func.count(), func.sum(Play.count)).group_by(Play.rel_path))
            return own, {path: (players, plays) for path, players, plays in totals}

    async def info(self, games: list[Game]) -> dict[int, Info]:
        """Players and genres per game id. Each ROM is read once per sync."""
        async with self._info_lock:
            known = self._info
            new = [g.rel_path for g in games if g.status == "ready" and g.rel_path not in known]
            if new:
                known.update(await asyncio.to_thread(self._look_up, new))
        return {g.id: self._with_genres(g, known.get(g.rel_path, UNKNOWN)) for g in games}

    @staticmethod
    def _with_genres(game: Game, info: Info) -> Info:
        """RomM's, for games that are in no table. The consoles that an admin added have none."""
        if info.genres or not game.genres:
            return info
        return replace(info, genres=genres.of(game.fs_name, tuple(game.genres.split(","))))

    def _look_up(self, paths: list[str]) -> dict[str, Info]:
        found = {}
        for rel in paths:
            rom = rom_file(self.settings, rel)
            if rom is None:
                continue
            try:
                found[rel] = lookup(rom)
            except OSError as e:
                log.warning("cannot read %s: %s", rel, e)
        return found

    async def run(self) -> None:
        """Sync now if the cache is stale, then on the configured interval."""
        interval = self.settings.romm_sync_interval_minutes * 60
        self.start_checksums()
        while True:
            delay = float(interval)
            try:
                last = await self.last_sync()
                async with self.db.session() as db:
                    consoles = await db.get(Meta, "consoles")
                # An update can bring new consoles.
                current = consoles is not None and consoles.value == self._consoles()
                age = (utcnow() - last).total_seconds() if last and current else interval
                if age >= interval:
                    await self.sync()
                else:
                    delay = interval - age
            except RommError as e:
                log.warning("library sync failed: %s", e)
                delay = min(interval, 300)
            except Exception:
                log.exception("library sync failed")
                delay = min(interval, 300)
            await asyncio.sleep(delay)

    @staticmethod
    def cover_version(game: Game) -> str | None:
        """Changes with the picture. None without one."""
        return hashlib.sha256(game.cover_path.encode()).hexdigest()[:16] if game.cover_path else None

    async def cover(self, game: Game) -> tuple[Path, str, bool] | None:
        """A game's cover from the disk cache, fetched from RomM when it is new or has changed.

        Also returns its type, and whether it is the current one. An older one is better than none.
        """
        if not game.cover_path:
            return None
        path = hashlib.sha256(game.cover_path.split("?", 1)[0].encode()).hexdigest()[:16]
        file = self.settings.covers_dir / f"{game.id}-{path}-{self.cover_version(game)}"
        current = file.is_file()
        if not current:
            current = await self._fetch_cover(game, file)
        if not current:
            older = await asyncio.to_thread(self._covers, file.parent, f"{game.id}-{path}*")
            if not older:
                return None
            file = older[0]
        try:
            with file.open("rb") as f:
                kind = image_type(f.read(16))
        except FileNotFoundError:  # just replaced by a newer one
            return None
        return (file, kind, current) if kind else None

    async def _fetch_cover(self, game: Game, file: Path) -> bool:
        async with self._cover_slots:
            try:
                data = await self.romm.cover(game.cover_path)
            except RommError as e:
                log.warning("cover for %s: %s", game.name, e)
                return False
        if image_type(data) is None:
            log.warning("cover for %s is not an image", game.name)
            return False
        await asyncio.to_thread(self._store, file, data, game.id)
        return True

    @staticmethod
    def _covers(folder: Path, pattern: str) -> list[Path]:
        return [f for f in folder.glob(pattern) if f.suffix != ".tmp"]

    @classmethod
    def _store(cls, file: Path, data: bytes, game_id: int) -> None:
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(file)
        for old in cls._covers(file.parent, f"{game_id}-*"):
            if old != file:
                old.unlink(missing_ok=True)
