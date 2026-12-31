"""What games of the consoles other than the DS and SNES offer, looked up by their ROM or disc."""

import zlib
from dataclasses import replace
from functools import cache
from pathlib import Path

from . import discs, wii
from .catalog import UNKNOWN, Info
from .consoles import GB, GBA, N3DS, N64, PSX, WII, Console, console_of

NCSD_FIRST_PARTITION = 0x120
SECTOR = 0x200

# Games that can be linked with each other, not only with themselves, by code without region.
GBA_FAMILIES = {
    "BPR": "gba-pokemon-wireless",  # FireRed, LeafGreen and Emerald
    "BPG": "gba-pokemon-wireless",
    "BPE": "gba-pokemon-wireless",
    "AXV": "gba-pokemon-cable",  # Ruby and Sapphire
    "AXP": "gba-pokemon-cable",
    "BRB": "gba-mmbn5",
    "BRK": "gba-mmbn5",
    "BR5": "gba-mmbn6",
    "BR6": "gba-mmbn6",
}


@cache
def _table(name: str) -> dict[str, list[str]]:
    lines = Path(__file__).with_name(name).read_text("utf-8").splitlines()
    return {(row := line.split("\t"))[0]: row[1:] for line in lines if not line.startswith("#")}


def _genres(text: str) -> tuple[str, ...]:
    return tuple(g for g in text.split(",") if g)


def _head(path: Path, size: int, offset: int = 0) -> bytes:
    with path.open("rb") as f:
        f.seek(offset)
        return f.read(size)


def _code(raw: bytes) -> str:
    code = raw.decode("ascii", "replace")
    return code if code.isascii() and code.isalnum() else ""


def _n64(path: Path) -> Info:
    head = _head(path, 0x40)
    # The same ROM is found in three byte orders.
    if head[:4] == b"\x37\x80\x40\x12":
        head = b"".join(head[i : i + 2][::-1] for i in range(0, 0x40, 2))
    elif head[:4] == b"\x40\x12\x37\x80":
        head = b"".join(head[i : i + 4][::-1] for i in range(0, 0x40, 4))
    if head[:4] != b"\x80\x37\x12\x40":
        return UNKNOWN
    checksum = head[0x10:0x18].hex().upper()
    players, genre = _table("n64_games.tsv").get(checksum, ["-", ""])
    return Info(
        multi_card=None if players == "-" else min(int(players), 4),
        genres=_genres(genre),
        cartridge=_code(head[0x3B:0x3E]),
        content=checksum,
    )


def _gb(path: Path) -> Info:
    genre = _table("gb_games.tsv").get(f"{zlib.crc32(path.read_bytes()):08X}", [""])[0]
    # Two Game Boys cannot be linked here.
    return Info(multi_card=1, genres=_genres(genre), server=False)


def _gba(path: Path) -> Info:
    code = _head(path, 4, 0xAC).decode("ascii", "replace")
    cartridge = _code(code[:3].encode())
    link, players, genre = _table("gba_games.tsv").get(code, ["-", "-", ""])
    if link == "-":
        return Info(multi_card=1, genres=_genres(genre), server=False, cartridge=cartridge)
    # The code is left out of Info: it would announce other regions as another version.
    return Info(multi_card=max(2, int(players) if players != "-" else 2), genres=_genres(genre), cartridge=cartridge)


def _3ds(path: Path) -> Info:
    head = _head(path, SECTOR)
    if head[0x100:0x104] != b"NCSD":
        return UNKNOWN
    game = _head(path, SECTOR, int.from_bytes(head[NCSD_FIRST_PARTITION:][:4], "little") * SECTOR)
    if game[0x100:0x104] != b"NCCH":
        return UNKNOWN
    product = game[0x150:0x160].decode("ascii", "replace").strip("\0")  # CTR-P-AMKE
    code = _code(product[6:10].encode())
    players, genres = _table("n3ds_games.tsv").get(code[:3], ["-", ""])
    return Info(
        code=code if len(code) == 4 else "",
        cartridge=code[:3],
        multi_card=None if players == "-" else int(players),
        genres=_genres(genres),
        title_id=f"{int.from_bytes(game[0x118:0x120], 'little'):016x}",
    )


def _psx(path: Path) -> Info:
    serial = discs.serial(path)
    players, genres = _table("psx_games.tsv").get(serial, ["-", ""])
    return Info(
        multi_card=None if players == "-" else min(int(players), 4),
        genres=_genres(genres),
        cartridge=serial.replace("-", ""),
        discs=len(discs.discs(path)),
    )


def _wii(path: Path) -> Info:
    disc = wii.disc(path)
    if disc is None:
        return UNKNOWN
    table = _table("wii_games.tsv")
    known = table.get(disc.id) or table.get(disc.id[:4])
    # Another region is the same game with another name.
    players, controls, genres, title = known or ["-", ",".join(wii.STYLES), "", disc.title]
    return Info(
        multi_card=None if players == "-" else min(int(players), 4),
        genres=_genres(genres),
        cartridge=disc.id[:3],
        title_id=f"00010000{wii.save_name(disc.id)}",
        title=title,
        controls=tuple(controls.split(",")),
    )


_READERS = {N64: _n64, GB: _gb, GBA: _gba, N3DS: _3ds, PSX: _psx, WII: _wii}


def lookup(path: Path) -> Info:
    """Raises OSError if the ROM cannot be read."""
    # Consoles without a reader are only played in the browser, by one player.
    return _READERS.get(console_of(path.name), lambda _: Info(multi_card=1, server=False))(path)


def family(path: Path, console: Console) -> str:
    """Shared by the games that can be played with each other. Empty if only the very same ROM can."""
    if console is GBA:
        code = _head(path, 3, 0xAC).decode("ascii", "replace")
        return GBA_FAMILIES.get(code, f"gba-{code}" if code.isalnum() else "")
    if console is N3DS:
        code = _3ds(path).code
        return f"3ds-{code[:3]}" if code else ""
    return ""
