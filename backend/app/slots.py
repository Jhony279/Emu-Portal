"""Several saves for one game.

The emulators know a single save per game, in the player's profile. That is the active one. The
others wait in users/<slug>/slots/<console>/<save name>, which game containers cannot reach:
slots.json lists them all, <id>.sav or the like holds one that is not active, and <id>.jpg shows
what was on the screen when it was last saved.
"""

import json
import logging
import os
import secrets
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from .consoles import Console
from .savefile import (
    SaveChanged, SaveError, _write_new, check_folder, current_save, install, keep_backup, read_file, version,
)  # fmt: skip

log = logging.getLogger("emu-portal.saves")

NEW = "new"
LIMIT = 20  # per game
LONGEST_NAME = 40
INDEX = "slots.json"


class NoSuchSave(Exception):
    def __init__(self):
        super().__init__("That save is no longer there.")


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{secrets.token_hex(8)}.tmp")
    try:
        _write_new(tmp, data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Slots:
    """The saves of one player for one game. Not safe to use twice at the same time."""

    def __init__(self, root: Path, saves: Path, backups: Path, name: str, console: Console):
        self.folder = root / console.id / name
        self.saves, self.backups, self.name, self.console = saves, backups, name, console

    # --- the active save, where the emulator has it ---

    def _current(self) -> bytes | None:
        return current_save(self.saves, self.name, self.console)

    def _paths(self) -> list[Path]:
        if not self.console.folder_saves:
            return [self.saves / f"{self.name}{self.console.save_ext}"]
        return [Path(top) / f for top, _, files in os.walk(self.saves / self.name / "data") for f in files]

    def _modified(self) -> float:
        return max((p.lstat().st_mtime for p in self._paths() if p.exists()), default=0.0)

    def _clear(self) -> None:
        """Leaves the game as if it had never been saved."""
        check_folder(self.saves, self.console)
        if not self.console.folder_saves:
            (self.saves / f"{self.name}{self.console.save_ext}").unlink(missing_ok=True)
            return
        top = self.saves / self.name
        if top.is_symlink():
            raise OSError(f"{top} is a link")
        if (top / "data").exists():
            old = top / f".{secrets.token_hex(8)}.tmp"
            os.rename(top / "data", old)
            shutil.rmtree(old, ignore_errors=True)

    # --- the list ---

    def _file(self, slot: str) -> Path:
        return self.folder / f"{slot}{self.console.save_ext}"

    def picture(self, slot: str) -> Path:
        return self.folder / f"{slot}.jpg"

    def _store(self, index: dict) -> None:
        _replace(self.folder / INDEX, json.dumps(index).encode())

    def _add(self, index: dict, name: str = "") -> dict:
        if len(index["slots"]) >= LIMIT:
            raise SaveError(f"A game can have up to {LIMIT} saves. Delete one first.")
        index["count"] += 1
        now = _iso(datetime.now().timestamp())
        slot = {"id": secrets.token_hex(6), "name": name or f"Save {index['count']}", "created": now, "updated": None}
        index["slots"].append(slot)
        return slot

    def _find(self, index: dict, slot: str) -> dict:
        found = next((s for s in index["slots"] if s["id"] == slot), None)
        if found is None:
            raise NoSuchSave()
        return found

    def _load(self) -> dict:
        try:
            index = json.loads((self.folder / INDEX).read_text("utf-8"))
        except FileNotFoundError:
            index = {"active": None, "moving": None, "count": 0, "slots": []}
        if index["moving"]:
            log.warning("finishing the switch to another save of %s", self.name)
            self._finish(index)
        # A game from before there were several, or one that got its save by an upload.
        if index["active"] is None and self._current() is not None:
            index["active"] = self._add(index)["id"]
            self._store(index)
        return index

    def _finish(self, index: dict) -> None:
        """Puts the save that is moving in the place of the active one, which has been stored."""
        slot = self._find(index, index["moving"])
        file = self._file(slot["id"])
        data = read_file(file)
        if data is None:
            self._clear()
        else:
            install(self.saves, self.backups, self.name, self.console, data, backup_old=False)
            when = file.stat().st_mtime
            for path in self._paths():
                os.utime(path, (when, when), follow_symlinks=False)
        index["active"], index["moving"] = slot["id"], None
        self._store(index)
        file.unlink(missing_ok=True)

    def _put_away(self, index: dict) -> None:
        """Stores the active save. One without anything in it is dropped."""
        slot = next((s for s in index["slots"] if s["id"] == index["active"]), None)
        if slot is None:
            return
        data = self._current()
        if data is None:
            index["slots"].remove(slot)
            self.picture(slot["id"]).unlink(missing_ok=True)
            return
        when = self._modified()
        _replace(self._file(slot["id"]), data)
        os.utime(self._file(slot["id"]), (when, when))

    def _view(self, index: dict, slot: dict) -> dict:
        active = slot["id"] == index["active"]
        file, picture = self._file(slot["id"]), self.picture(slot["id"])
        paths = [p for p in (self._paths() if active else [file]) if p.is_file()]
        saved = bool(paths) and (not active or not self.console.folder_saves or self._current() is not None)
        return {
            "id": slot["id"],
            "name": slot["name"],
            "active": active,
            "created": slot["created"],
            "modified": _iso(max(p.stat().st_mtime for p in paths)) if saved else None,
            "size": sum(p.stat().st_size for p in paths) if saved else 0,
            "picture": str(picture.stat().st_mtime_ns) if picture.is_file() else None,
        }

    # --- what players do ---

    def list(self) -> list[dict]:
        """The one used last comes first."""
        index = self._load()
        found = [self._view(index, slot) for slot in index["slots"]]
        return sorted(found, key=lambda s: (s["active"], s["modified"] or s["created"]), reverse=True)

    def select(self, wanted: str | None) -> str:
        """Makes a save the active one and returns its id. None for the one used last."""
        index = self._load()
        if wanted is None:
            others = sorted((self._view(index, s) for s in index["slots"]), key=lambda s: s["modified"] or "")
            wanted = index["active"] or (others[-1]["id"] if others else NEW)
        if wanted == index["active"]:
            return wanted
        if wanted != NEW:
            self._find(index, wanted)
        self._put_away(index)
        slot = self._add(index) if wanted == NEW else self._find(index, wanted)
        # From here on the switch is finished even if the portal stops in the middle of it.
        index["moving"] = slot["id"]
        self._store(index)
        self._finish(index)
        return slot["id"]

    def active(self) -> str | None:
        return self._load()["active"]

    def read(self, slot: str) -> bytes | None:
        index = self._load()
        self._find(index, slot)
        return self._current() if slot == index["active"] else read_file(self._file(slot))

    def write(self, slot: str | None, data: bytes, base: str | None, backup: bool) -> str | None:
        """See savefile.install(). A player can go on offline with a save that is not active any more."""
        index = self._load()
        if slot is None or slot == index["active"]:
            kept = install(self.saves, self.backups, self.name, self.console, data, base, backup)
            self._load()  # lists it, if it is the first one
            return kept
        self._find(index, slot)
        old = read_file(self._file(slot))
        if old == data:
            return None
        if base is not None and version(old) != base:
            raise SaveChanged(version(old))
        kept = keep_backup(self.backups, self.name, self.console, old) if backup and old is not None else None
        _replace(self._file(slot), data)
        return kept

    def add(self, data: bytes, name: str, when: float | None = None) -> str:
        """A save next to the others, from `when` or now. The active one stays."""
        index = self._load()
        slot = self._add(index, name)
        _replace(self._file(slot["id"]), data)
        if when is not None:
            os.utime(self._file(slot["id"]), (when, when))
        self._store(index)
        return slot["id"]

    def rename(self, slot: str, name: str) -> None:
        index = self._load()
        self._find(index, slot)["name"] = name
        self._store(index)

    def delete(self, slot: str) -> None:
        """The save goes to the backups, from where players can still download it."""
        index = self._load()
        found = self._find(index, slot)
        data = self.read(slot)
        if data is not None:
            keep_backup(self.backups, self.name, self.console, data)
        if slot == index["active"]:
            index["active"] = None
            self._clear()
        index["slots"].remove(found)
        self._store(index)
        for file in (self._file(slot), self.picture(slot)):
            file.unlink(missing_ok=True)

    def set_picture(self, slot: str, data: bytes) -> None:
        self._find(self._load(), slot)
        _replace(self.picture(slot), data)


def counts(root: Path, saved: Callable[[Console], set[str]], consoles: list[Console]) -> dict[tuple[str, str], int]:
    """How many saves a player has, by console and save name. `saved` gives the names of the active ones."""
    found = {}
    for console in consoles:
        for name in saved(console):
            found[console.id, name] = 1
        for file in (root / console.id).glob(f"*/{INDEX}"):
            try:
                index = json.loads(file.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            key = (console.id, file.parent.name)
            stored = sum(s["id"] != index["active"] for s in index["slots"])
            found[key] = stored + found.get(key, 0)
    return found
