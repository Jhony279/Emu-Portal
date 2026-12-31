"""Keeps a player's saves in step with their own RomM account. Written against RomM 5.4.1.

Players turn it on with an API key of their account. RomM files saves under slots, and keeps the
versions of each. Here, every save of a game is paired with one slot, and romm.json next to
slots.json remembers what both held when they were last the same. From that follows who has
changed since:

    only the slot      its newest version replaces the save here, which is backed up
    only the save      it is sent as a new version of the slot
    both               the version from RomM is put next to the save here, as another one, and the
                       save here gets a slot of its own
    neither            nothing

Saves in RomM that belong to no save here are added. Those without a slot, which RomM treats as
an archive, are only ever read, and only the newest one.
"""

import asyncio
import json
import logging
import re
import secrets
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath

import httpx
from sqlalchemy import select

from .config import Settings
from .consoles import console_of
from .db import Database
from .library import Library, save_name
from .models import Game, RommKey, User
from .savefile import MAX_UPLOAD, SaveError, normalise, normalise_folder, version
from .sessions import SessionManager
from .slots import LONGEST_NAME, NoSuchSave, Slots, _replace

log = logging.getLogger("emu-portal.romm-saves")

STATE = "romm.json"
EMULATOR = "emu-portal"
AUTOSAVE = "autosave"  # the slot that RomM's own player uses by itself
KEEP = 10  # versions of ours in one slot
MAX_NEW = 10  # saves fetched at once
BUDGET = 25  # seconds for all requests, as a game may be waiting to start
PAUSE = 30  # after RomM did not answer
QUIET = 45  # after the last save from a browser
NOBODY = 2**31 - 1  # no ROM has this id


class SyncError(Exception):
    pass


class Starting(Exception):
    """A game is about to choose its save, and has them synced itself."""


@dataclass
class Status:
    error: str | None = None
    at: float | None = None  # of the last one that worked
    failed: float = 0.0


@dataclass
class Upload:
    save: str
    slot: str
    data: bytes
    version: str
    picture: bytes | None


@dataclass
class State:
    """What romm.json holds."""

    account: str
    links: dict[str, dict] = field(default_factory=dict)  # by save: slot, mark and version
    seen: list[str] = field(default_factory=list)  # marks of what is not to be added again

    def skip(self, mark: str) -> None:
        if mark not in self.seen:
            self.seen = [*self.seen, mark][-500:]


def mark(row: dict) -> str:
    """Identifies the contents of a save in RomM."""
    return str(row.get("content_hash") or f"{row['id']}/{row['updated_at']}")


def heads(rows: list[dict]) -> list[dict]:
    """The newest version of each slot, and the newest save without one. Latest first."""
    found: dict[str | None, dict] = {}
    for row in sorted(rows, key=lambda r: (_when(r), r["id"]), reverse=True):
        if not row.get("missing_from_fs"):
            found.setdefault(row.get("slot") or None, row)
    return list(found.values())


def _when(row: dict) -> float:
    try:
        return datetime.fromisoformat(row["updated_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0


def load(slots: Slots, account: str) -> State:
    try:
        found = State(**json.loads((slots.folder / STATE).read_text("utf-8")))
    except (FileNotFoundError, ValueError, TypeError):
        return State(account)
    return found if found.account == account else State(account)


def store(slots: Slots, state: State) -> None:
    _replace(slots.folder / STATE, json.dumps(vars(state)).encode())


def settle(
    slots: Slots, state: State, rows: list[dict], fetched: dict[int, bytes | None], busy: str | None
) -> tuple[list[Upload], bool]:
    """Everything that happens on this side. Returns what to send, and whether there are other saves now.

    `fetched` has the contents by id, or None for those that are no save of this game. `busy` is
    the save that a running game has open.
    """
    names = {s["id"]: s["name"] for s in slots.list()}
    for gone in state.links.keys() - names.keys():
        # Deleted here. It comes back only if it is played on in RomM.
        state.skip(state.links.pop(gone)["mark"])
    changed, waiting = False, {busy}

    def add(row: dict, data: bytes, name: str) -> bool:
        nonlocal changed
        try:
            new = slots.add(data, name[:LONGEST_NAME], _when(row) or None)
        except SaveError:  # there are too many
            return False
        state.links[new] = {"slot": row.get("slot") or None, "mark": mark(row), "version": version(data)}
        changed = True
        return True

    for row in rows:
        if row["id"] not in fetched:
            continue
        slot, now, data = row.get("slot") or None, mark(row), fetched[row["id"]]
        owner = next((s for s, link in state.links.items() if slot and link["slot"] == slot), None)
        if data is None:
            state.skip(now)
        elif owner is None:
            same = next((s for s in names if s != busy and version(slots.read(s)) == version(data)), None)
            if same is None:
                name = "RomM autosave" if slot == AUTOSAVE else slot or "From RomM"
                add(row, data, f"{name[: LONGEST_NAME - 7]} (RomM)" if name in names.values() else name)
            elif same in state.links:
                state.skip(now)
            else:
                state.links[same] = {"slot": slot, "mark": now, "version": version(data)}
        elif owner != busy:
            here, link = version(slots.read(owner)), state.links[owner]
            if here not in (version(data), link["version"]):
                if add(row, data, f"{names[owner][: LONGEST_NAME - 7]} (RomM)"):
                    del state.links[owner]
                else:
                    waiting.add(owner)
                continue
            if here != version(data):
                slots.write(owner, data, here, True)
                changed = True
            state.links[owner] = {"slot": slot, "mark": now, "version": version(data)}

    taken = {row.get("slot") for row in rows} | {link["slot"] for link in state.links.values()}
    uploads = []
    for save in (s["id"] for s in slots.list()):
        data = None if save in waiting else slots.read(save)
        link = state.links.get(save)
        if data is None or (link and link["version"] == version(data)):
            continue
        slot = link and link["slot"]
        if not slot:
            name = "Save" if names.get(save, "Save").lower() == AUTOSAVE else names.get(save, "Save")
            slot = next(s for n in range(1, 100) if (s := name if n == 1 else f"{name} ({n})") not in taken)
            taken.add(slot)
        picture = slots.picture(save)
        uploads.append(Upload(save, slot, data, version(data), picture.read_bytes() if picture.is_file() else None))
    store(slots, state)
    return uploads, changed


class RommSaves:
    def __init__(
        self, settings: Settings, db: Database, library: Library, manager: SessionManager,
        transport: httpx.AsyncBaseTransport | None = None,
    ):  # fmt: skip
        self.settings, self.db, self.library, self.manager = settings, db, library, manager
        self.transport = transport
        self.status: defaultdict[str, Status] = defaultdict(Status)  # by player
        self._locks: defaultdict[tuple[str, str], asyncio.Lock] = defaultdict(asyncio.Lock)
        self._later: dict[tuple[str, str], asyncio.Task] = {}

    @property
    def available(self) -> bool:
        return bool(self.settings.romm_url)

    def _client(self, key: str) -> httpx.AsyncClient:
        # Never shared: RomM would trust a session cookie more than the key.
        return httpx.AsyncClient(
            base_url=self.settings.romm_url,
            headers={"Accept": "application/json", "Authorization": f"Bearer {key}"},
            timeout=8,
            transport=self.transport,
            trust_env=False,
        )

    # --- the key -----------------------------------------------------------------------

    async def check(self, key: str) -> tuple[int | None, str | None]:
        """Whose key it is, as far as it may tell. Raises SyncError if it is not good enough."""
        if not self.available:
            raise SyncError("The portal is not connected to RomM.")
        if not re.fullmatch(r"[!-~]{8,512}", key):
            raise SyncError("That is not a RomM API key.")
        try:
            async with self._client(key) as http:
                reads = await http.get("/api/saves/identifiers")
                # There is no such game, so this stores nothing. It only shows whether the key may.
                writes = await http.post("/api/saves", params={"rom_id": NOBODY}, files={"saveFile": ("check.sav", b"check")})
                me = await http.get("/api/users/me")
        except httpx.HTTPError as e:
            raise SyncError("RomM cannot be reached right now.") from e
        if reads.status_code == 401:
            raise SyncError("RomM does not know this key. Check that you copied all of it.")
        if reads.status_code == 403 or writes.status_code in (401, 403):
            raise SyncError("This key may not read and write saves. It needs the scopes assets.read and assets.write.")
        if reads.status_code != 200 or writes.status_code != 404:
            raise SyncError("RomM gave an unexpected answer. This needs RomM 5.4 or newer.")
        try:
            user = me.json() if me.status_code == 200 else {}
            return (int(user["id"]), str(user["username"])) if user.get("id", 0) > 0 else (None, None)
        except (ValueError, KeyError, TypeError, AttributeError):
            return None, None

    async def connect(self, user: User, key: str) -> None:
        romm_id, name = await self.check(key)
        async with self.db.session() as db:
            row = await db.get(RommKey, user.id)
            account = f"user-{romm_id}" if romm_id else f"key-{secrets.token_hex(8)}"
            if row is None:
                db.add(RommKey(user_id=user.id, key=key, account=account, username=name))
            else:
                row.key, row.account, row.username = key, account, name
            await db.commit()
        self.status.pop(user.storage_slug, None)
        log.info("%s turned on syncing saves with RomM", user.storage_slug)

    async def disconnect(self, user: User) -> None:
        async with self.db.session() as db:
            if row := await db.get(RommKey, user.id):
                await db.delete(row)
                await db.commit()
                log.info("%s turned off syncing saves with RomM", user.storage_slug)
        self.status.pop(user.storage_slug, None)

    async def view(self, user: User) -> dict:
        """For the player's settings. The key itself never leaves the server again."""
        async with self.db.session() as db:
            row = await db.get(RommKey, user.id)
        status = self.status.get(user.storage_slug, Status())
        return {
            "available": self.available,
            "connected": row is not None,
            "username": row.username if row else None,
            "error": status.error if row else None,
            "synced": datetime.fromtimestamp(status.at).astimezone().isoformat() if row and status.at else None,
        }

    # --- syncing -----------------------------------------------------------------------

    def soon(self, slug: str, rom: str) -> None:
        """After a save from a browser, once no more follow. Nobody tells when such a game ends."""

        async def wait() -> None:
            await asyncio.sleep(QUIET)
            self._later.pop((slug, rom), None)  # from here on, a new save must not cancel it
            await self.sync(slug, rom)

        if task := self._later.pop((slug, rom), None):
            task.cancel()
        self._later[slug, rom] = self.manager._spawn(wait())

    async def sync(self, slug: str, rom: str, starting: bool = False) -> str | None:
        """Never raises, because games start without RomM too. Returns what went wrong, if anything.

        `starting` is for a game that is about to open its save, but has not yet.
        """
        async with self.db.session() as db:
            key = await db.scalar(
                select(RommKey).join(User, User.id == RommKey.user_id).where(User.storage_slug == slug, User.disabled.is_(False))
            )
            game = await db.scalar(select(Game).where(Game.rel_path == rom))
        if key is None or not self.available or game is None or game.id <= 0:
            return None
        status = self.status[slug]
        if status.error and time.monotonic() - status.failed < PAUSE:
            return status.error
        try:
            async with self._locks[slug, rom], self._client(key.key) as http:
                await self._sync(http, slug, game, key.account, starting)
            status.error, status.at = None, time.time()
        except (NoSuchSave, Starting):
            pass  # this game does not tell where it keeps its save, or the save was just deleted
        except (SyncError, httpx.HTTPError) as e:
            status.error = str(e) if isinstance(e, SyncError) else "RomM cannot be reached right now."
            status.failed = time.monotonic()
            log.warning("%s: saves of %s are not in step with RomM: %s", slug, game.name, status.error if isinstance(e, SyncError) else type(e).__name__)
        except Exception:
            status.error, status.failed = "Something went wrong. The portal's log has the details.", time.monotonic()
            log.exception("%s: cannot sync the saves of %s", slug, game.name)
        return status.error

    def _busy(self, slug: str, rom: str) -> tuple[bool, str | None]:
        """Whether a game has one of the saves open, and which."""
        session = self.manager.sessions.get(slug)
        if session is None or session.rom != rom or not session.keeps_save:
            return False, None
        return True, session.save

    async def _sync(self, http: httpx.AsyncClient, slug: str, game: Game, account: str, starting: bool) -> None:
        def ours() -> str | None:
            open_, save = (False, None) if starting else self._busy(slug, game.rel_path)
            if open_ and save is None:
                raise Starting()
            return save

        ours()
        ends = time.monotonic() + BUDGET
        rows = heads(self._read(await http.get("/api/saves", params={"rom_id": game.id})))
        with_slots = self.manager.with_slots
        state = await with_slots(slug, game.rel_path, lambda s: load(s, account))
        known = {link["slot"]: link["mark"] for link in state.links.values() if link["slot"]}
        marks = {link["mark"] for link in state.links.values()} | set(state.seen)
        fetched: dict[int, bytes | None] = {}
        for row in rows:
            slot = row.get("slot") or None
            if mark(row) == known[slot] if slot in known else mark(row) in marks:
                continue
            if len(fetched) >= MAX_NEW or time.monotonic() > ends:
                break
            fetched[row["id"]] = await self._fetch(http, game, row)

        def act(slots: Slots):
            fresh = load(slots, account)
            return (*settle(slots, fresh, rows, fetched, ours()), slots.name)

        uploads, changed, name = await with_slots(slug, game.rel_path, act)
        if changed:
            self.manager.hub.library += 1
            self.manager.hub.notify()
        for upload in uploads:
            if time.monotonic() > ends:
                raise SyncError("RomM is slow. The rest is sent the next time.")
            sent = await self._send(http, game, upload)

            def note(slots: Slots, upload=upload, sent=sent):
                fresh = load(slots, account)
                fresh.links[upload.save] = {"slot": upload.slot, "mark": mark(sent), "version": upload.version}
                store(slots, fresh)

            await with_slots(slug, game.rel_path, note)
        if fetched or uploads:
            log.info("%s: %s has %d newer saves from RomM, %d sent", slug, game.name, len(fetched), len(uploads))

    def _read(self, response: httpx.Response):
        if response.status_code in (401, 403):
            raise SyncError("RomM no longer accepts your key. Enter a new one in your settings.")
        if response.status_code not in (200, 201):
            raise SyncError(f"RomM answered HTTP {response.status_code}.")
        try:
            return response.json()
        except ValueError as e:
            raise SyncError("RomM gave an unexpected answer.") from e

    async def _fetch(self, http: httpx.AsyncClient, game: Game, row: dict) -> bytes | None:
        """The save as our emulators read it, or None if it is none of this game."""
        if row.get("file_size_bytes", 0) > MAX_UPLOAD:
            return None
        data = bytearray()
        async with http.stream("GET", f"/api/saves/{int(row['id'])}/content") as response:
            if response.status_code == 404:
                return None  # the file is gone
            if response.status_code != 200:
                raise SyncError(f"RomM answered HTTP {response.status_code} for a save.")
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_UPLOAD:
                    return None
        console = console_of(game.rel_path)
        try:
            if console.folder_saves:
                title = await asyncio.to_thread(save_name, self.settings, game.rel_path)
                return await asyncio.to_thread(normalise_folder, bytes(data), title, console)
            info = (await self.library.info([game]))[game.id]
            return normalise(bytes(data), info.save_size, console)
        except SaveError as e:
            log.info("a save of %s in RomM is of no use here: %s", game.name, e)
            return None

    async def _send(self, http: httpx.AsyncClient, game: Game, upload: Upload) -> dict:
        path = PurePosixPath(game.rel_path)
        files = {"saveFile": (path.stem + console_of(game.rel_path).save_ext, upload.data)}
        if upload.picture:
            files["screenshotFile"] = (f"{path.stem}.jpg", upload.picture)
        # Only versions that came from here are cleaned up, see RomM's SaveLineage.
        params = {"rom_id": game.id, "emulator": EMULATOR, "slot": upload.slot, "autocleanup": "true", "autocleanup_limit": KEEP}
        sent = self._read(await http.post("/api/saves", params=params, files=files))
        if not isinstance(sent, dict) or "id" not in sent:
            raise SyncError("RomM gave an unexpected answer.")
        return sent
