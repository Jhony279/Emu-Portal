"""Checks save files people upload and turns them into what the emulators read: the bare
contents of the cartridge's save memory.

A 3DS or Wii game keeps a folder of files instead. Everywhere outside the player's profile that
folder is one zip, always built the same way, so equal saves are equal files."""

import hashlib
import io
import os
import re
import secrets
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from . import n3ds, wii
from .catalog import SAVE_SIZES
from .consoles import GB, GBA, N3DS, N64, NDS, PSX, SNES, WII, Console

MAX_UPLOAD = 17 * 1024 * 1024
KEEP_BACKUPS = 20

# Of the consoles whose games are not looked up by save size.
SIZES = {
    NDS: SAVE_SIZES,
    SNES: tuple(2**n for n in range(9, 18)),  # up to 128 KB
    GB: (512, 2 << 10, 8 << 10, 32 << 10, 64 << 10, 128 << 10),
    GBA: (512, 8 << 10, 32 << 10, 64 << 10, 128 << 10),
    # RetroArch keeps every kind of N64 save, and the controller paks, in one file.
    N64: (296960,),
    PSX: (128 << 10,),  # a memory card
}
LARGEST = 1 << 20  # of the other consoles, whose saves have no fixed sizes
MAX_FILES = 2000  # in a 3DS or Wii save
# Memory cards of other emulators and of the PSP, by what comes before the card itself.
CARD_HEADERS = {b"123-456-STD": 3904, b"\0PMV": 0x80}
FOLDERS = {N3DS: n3ds.SAVES, WII: wii.SAVES}

DESMUME_END = b"|-DESMUME SAVE-|"
DESMUME_FOOTER = b"|<--Snip above here to create a raw sav"
ACTION_REPLAY = b"ARDS000000000001"
ACTION_REPLAY_HEADER = 500
NOT_SAVES = {
    b"PK\x03\x04": "This is a zip file. Extract it and upload the save file inside.",
    b"7z\xbc\xaf": "This is a 7z archive. Extract it and upload the save file inside.",
    b"Rar!": "This is a rar archive. Extract it and upload the save file inside.",
    b"MELN": "This is a melonDS savestate. Save inside the game and upload the .sav instead.",
    b"DeSmuME SState": "This is a DeSmuME savestate. Save inside the game and upload the .dsv or .sav instead.",
    b"#!s9xsnp": "This is a Snes9x savestate. Save inside the game and upload the .srm instead.",
    b"RASTATE": "This is a RetroArch savestate. Save inside the game and upload the .srm instead.",
    b"#RZIPv": "This file was compressed by RetroArch. Turn off SaveRAM compression there and save again.",
    b"NocashGbaBackupMediaSavDataFile": "No$GBA saves cannot be read directly. Export it as a raw .sav first.",
}


class SaveError(Exception):
    pass


def _size(n: int) -> str:
    return f"{n // 1024} KB" if n >= 1024 else f"{n} bytes"


def _blank(data: bytes) -> bool:
    return data.count(data[:1]) == len(data) and data[:1] in (b"\x00", b"\xff")


def normalise(data: bytes, expected: int | None, console: Console = NDS) -> bytes:
    """The raw save. `expected` is the size of the game's save memory, or None if unknown."""
    for magic, problem in NOT_SAVES.items():
        if data.startswith(magic):
            raise SaveError(problem)
    if data.endswith(DESMUME_END):
        cut = data.rfind(DESMUME_FOOTER)
        if cut < 0:
            raise SaveError("This DeSmuME save is damaged.")
        data = data[:cut]
    elif data.startswith(ACTION_REPLAY):
        data = data[ACTION_REPLAY_HEADER:]
    elif console is PSX:
        data = data[next((size for magic, size in CARD_HEADERS.items() if data.startswith(magic)), 0) :]

    if not data or _blank(data):
        raise SaveError("This save file is empty.")
    if expected == 0:
        raise SaveError("This game does not keep saves on its cartridge.")
    if expected is None:
        known = SIZES.get(console)
        if len(data) > LARGEST if known is None else len(data) not in known:
            raise SaveError(f"A file of {len(data):,} bytes is not a {console.name} save.")
        return data
    if len(data) < expected:
        raise SaveError(f"This save is {_size(len(data))}, but this game uses {_size(expected)}. Is it for another game?")
    if len(data) > expected:
        # Flashcards often write a fixed size: the save, then filler or repeats of it.
        rest = data[expected:]
        repeats = len(data) % expected == 0 and data == data[:expected] * (len(data) // expected)
        if not (_blank(rest) or repeats):
            raise SaveError(
                f"This save is {_size(len(data))}, but this game uses {_size(expected)}. Is it for another game?"
            )
        data = data[:expected]
        if _blank(data):
            raise SaveError("This save file is empty.")
    return data


def pack(files: dict[str, bytes | None]) -> bytes:
    """The save as a zip. Folders have no contents and a name that ends in a slash."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for name in sorted(files, key=str.encode):
            archive.writestr(zipfile.ZipInfo(name), files[name] or b"")  # dated 1980
    return out.getvalue()


def normalise_folder(data: bytes, title: str, console: Console) -> bytes:
    """An uploaded zip, reduced to the save of this title. `title` is the name of its folder."""
    if not title:
        raise SaveError("This game does not tell where it keeps its save.")
    inside = re.compile(rf"(?:^|/){title}/(data/.+)$", re.IGNORECASE)
    files: dict[str, bytes | None] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_UPLOAD:
                raise SaveError("This zip is too large to be a save.")
            for entry in entries:
                found = inside.search(entry.filename)
                if not found:
                    continue
                name = found[1]
                if any(part in ("", ".", "..") for part in name.rstrip("/").split("/")) or "\\" in name:
                    raise SaveError("This zip has file names that cannot be used.")
                files[f"{title}/{name}"] = None if entry.is_dir() else archive.read(entry)
    except SaveError:
        raise
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as e:
        name = "3DS" if console is N3DS else console.name
        raise SaveError(f"{name} saves are uploaded as a zip, and this is not one that can be read.") from e
    if not any(value is not None and not name.endswith(".metadata") for name, value in files.items()):
        source = "Azahar or Citra" if console is N3DS else "Dolphin"
        raise SaveError(f"This zip has no save of this game. It needs the folder {title}/data of {source}.")
    if console is N3DS and not any(name.endswith(".metadata") for name in files):
        raise SaveError(f"The .metadata file is missing. Zip the whole folder {title} of Azahar or Citra.")
    return pack(files)


def check_folder(saves: Path, console: Console) -> None:
    """The game container can write to its profile, so the way to the saves may hold no links."""
    depth = len(FOLDERS[console].parts) if console in FOLDERS else 1
    root = saves.parents[depth - 1]
    if saves.resolve() != root.resolve() / saves.relative_to(root):
        raise OSError(f"{saves} is a link")


def _read_folder(saves: Path, title: str) -> bytes | None:
    top = saves / title
    if not title or top.is_symlink() or (top / "data").is_symlink():
        return None
    files: dict[str, bytes | None] = {}
    for folder, folders, names in os.walk(top / "data"):  # does not follow links
        for name in folders + names:
            path = Path(folder) / name
            if not path.is_symlink():
                key = path.relative_to(saves).as_posix()
                files[key if name in names else key + "/"] = read_file(path) if name in names else None
    # A 3DS game that was only started has the .metadata, but nothing saved yet.
    saved = any(value is not None and not name.endswith(".metadata") for name, value in files.items())
    return pack(files) if saved else None


def _write_folder(saves: Path, title: str, data: bytes) -> None:
    top = saves / title
    if top.is_symlink():
        raise OSError(f"{top} is a link")
    top.mkdir(exist_ok=True)
    new, old = (top / f".{secrets.token_hex(8)}.tmp" for _ in range(2))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for entry in archive.infolist():
                path = new / Path(entry.filename).relative_to(title)
                (path if entry.is_dir() else path.parent).mkdir(parents=True, exist_ok=True)
                if not entry.is_dir():
                    _write_new(path, archive.read(entry))
        if (top / "data").exists():
            os.rename(top / "data", old)
        os.rename(new / "data", top / "data")
    except BaseException:
        if old.exists() and not (top / "data").exists():
            os.rename(old, top / "data")
        raise
    finally:
        for folder in (new, old):
            shutil.rmtree(folder, ignore_errors=True)


def read_file(path: Path) -> bytes | None:
    # The game container can write here, so links are not followed.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _write_new(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def version(data: bytes | None) -> str:
    """Identifies a save's contents. Empty when there is none."""
    return "" if data is None else hashlib.sha256(data).hexdigest()


class SaveChanged(Exception):
    """The save on disk is not the one the new save was made from."""

    def __init__(self, current: str):
        super().__init__("This save was changed somewhere else in the meantime.")
        self.current = current


def current_save(saves: Path, name: str, console: Console) -> bytes | None:
    """`name` is what the emulator calls the save, see library.save_name."""
    check_folder(saves, console)
    if console.folder_saves:
        return _read_folder(saves, name)
    return read_file(saves / f"{name}{console.save_ext}")


def keep_backup(backups: Path, name: str, console: Console, data: bytes) -> str:
    ext = console.save_ext
    folder = backups / name
    folder.mkdir(parents=True, exist_ok=True)
    backup = f"{datetime.now():%Y%m%d-%H%M%S-%f}{ext}"  # sorts by age
    _write_new(folder / backup, data)
    for old in sorted(folder.glob(f"*{ext}"))[:-KEEP_BACKUPS]:
        old.unlink()
    return backup


def install(
    saves: Path, backups: Path, name: str, console: Console, data: bytes, base: str | None = None, backup_old: bool = True
) -> str | None:
    """Make `data` the save called `name`, keeping the old one. Returns the backup's name.

    With `base`, only if the save there still has that version.

    `backups` lies outside the folder the game container can reach.
    """
    check_folder(saves, console)
    saves.mkdir(parents=True, exist_ok=True)
    current = current_save(saves, name, console)
    ext = console.save_ext
    if current == data:
        return None
    if base is not None and version(current) != base:
        raise SaveChanged(version(current))
    backup = None
    if current is not None and backup_old:
        backup = keep_backup(backups, name, console, current)
    if console.folder_saves:
        _write_folder(saves, name, data)
        return backup
    tmp = saves / f".{secrets.token_hex(8)}.tmp"
    try:
        _write_new(tmp, data)
        os.replace(tmp, saves / f"{name}{ext}")
    finally:
        tmp.unlink(missing_ok=True)
    return backup
