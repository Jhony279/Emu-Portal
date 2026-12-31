"""PlayStation games: a disc is one or more track files that a .cue lists, and a game can have several discs."""

import re
from pathlib import Path

_DISC = re.compile(r"[(\[]\s*(?:disc|disk|cd)\s*(\d+)[^)\]]*[)\]]", re.IGNORECASE)
_FILE = re.compile(r'^(\s*FILE\s+)(?:"([^"]*)"|(\S+))(\s+\w+\s*)$', re.IGNORECASE)
_BOOT = re.compile(rb"BOOT\s*=\s*cdrom:[\\/]*([^;\r\n]*)", re.IGNORECASE)
_SERIAL = re.compile(r"([A-Z]{4})[_-]?(\d{3})\.?(\d{2})$")
MAX_TEXT = 1 << 20  # of a .cue or .m3u


def _text(path: Path) -> str:
    with path.open("rb") as f:
        return f.read(MAX_TEXT).decode("utf-8-sig", "replace")


def _beside(path: Path, name: str) -> Path | None:
    """A file that `path` names, only if it is in the same folder."""
    file = path.parent / re.split(r"[\\/]", name.strip())[-1]
    if not file.name or file.resolve().parent != path.parent.resolve():
        return None
    return file if file.is_file() else None


def number(name: str) -> int | None:
    """From "Game (Disc 2).cue"."""
    found = _DISC.search(name)
    return int(found[1]) if found else None


def _set(rom: Path) -> list[Path]:
    """All discs of a game without a list of them, by their names. Empty if this is the only one."""
    if number(rom.name) is None:
        return []
    pattern = _DISC.sub("(disc)", rom.name, count=1)
    found = {}
    for file in sorted(rom.parent.iterdir()):
        n = number(file.name)
        if n is not None and _DISC.sub("(disc)", file.name, count=1) == pattern:
            found.setdefault(n, file)
    return [found[n] for n in sorted(found)] if len(found) > 1 else []


def discs(rom: Path) -> list[Path]:
    """In order. Raises OSError if they cannot be read."""
    if rom.suffix.lower() == ".m3u":
        lines = (line.strip() for line in _text(rom).splitlines())
        return [file for line in lines if line and line[0] != "#" and (file := _beside(rom, line))]
    return _set(rom) or [rom]


def leads(rom: Path) -> bool:
    """False for the second and later discs of a game that is listed under its first."""
    found = _set(rom)
    return not found or found[0].name == rom.name


def files(disc: Path) -> list[Path]:
    """The tracks of a disc, or the disc itself if it is a single file."""
    if disc.suffix.lower() != ".cue":
        return [disc]
    names = [m[2] or m[3] for line in _text(disc).splitlines() if (m := _FILE.match(line))]
    return [file for name in dict.fromkeys(names) if (file := _beside(disc, name))]


def cue(disc: Path, names: dict[str, str]) -> str:
    """The .cue with other names for its files: `names` is by their own."""

    def line(text: str) -> str:
        found = _FILE.match(text)
        if not found:
            return text
        file = _beside(disc, found[2] or found[3])
        return f'{found[1]}"{names.get(file.name, "missing") if file else "missing"}"{found[4]}'

    return "\n".join(line(text) for text in _text(disc).splitlines()) + "\n"


def size(rom: Path) -> int:
    return sum(file.stat().st_size for disc in discs(rom) for file in files(disc))


def _boot(track: Path) -> str:
    """The name of the program that the disc starts."""
    with track.open("rb") as f:
        head = f.read(16)
        raw = head[:12] == b"\0" + b"\xff" * 10 + b"\0"
        length, start = (2352, 24 if head[15] == 2 else 16) if raw else (2048, 0)

        def sector(n: int) -> bytes:
            f.seek(n * length + start)
            return f.read(2048)

        volume = sector(16)
        if volume[1:6] != b"CD001":
            return ""
        root = volume[156:190]
        first, total = (int.from_bytes(root[i : i + 4], "little") for i in (2, 10))
        for n in range(first, first + min((total + 2047) // 2048, 32)):
            data, at = sector(n), 0
            while at < len(data) and data[at] >= 34:
                entry = data[at : at + data[at]]
                name = entry[33 : 33 + entry[32]].upper()
                if name.split(b";")[0] == b"SYSTEM.CNF":
                    found = _BOOT.search(sector(int.from_bytes(entry[2:6], "little")))
                    return found[1].decode("ascii", "replace").strip() if found else ""
                at += data[at]
    return ""


def serial(rom: Path) -> str:
    """As in SLUS-00553, or empty. Translations and hacks keep the one of the game they were made from."""
    every = discs(rom)
    tracks = files(every[0]) if every else []
    if not tracks or tracks[0].suffix.lower() in (".chd", ".pbp"):  # compressed
        return ""
    name = re.split(r"[\\/]", _boot(tracks[0]).upper())[-1]
    found = _SERIAL.search(name)
    return f"{found[1]}-{found[2]}{found[3]}" if found else ""
