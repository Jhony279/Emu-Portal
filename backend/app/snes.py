"""What a Super Nintendo cartridge offers, looked up by the checksum of its ROM."""

import zlib
from dataclasses import replace
from functools import cache
from pathlib import Path

from .catalog import UNKNOWN, Info

COPIER_HEADER = 512
MAX_SAVE = 128 * 1024

# Where the data file is wrong.
CORRECTIONS: dict[str, dict] = {
    "EC8A48F6": {"multi_card": 2},  # Kirby's Dream Land 3: two-player co-op
    "87653732": {"multi_card": 1},  # Star Fox 2: single-player
    "D5EE329A": {"genres": ("fighting",)},  # Super Street Fighter II
    "AA230732": {"genres": ("platformer",)},  # Super Mario All-Stars
    "F84305B1": {"genres": ("platformer",)},  # Super Mario All-Stars + Super Mario World
    "6C852EF3": {"genres": ("puzzle",)},  # Tetris & Dr. Mario
}


@cache
def _table() -> dict[str, Info]:
    table = {}
    for line in Path(__file__).with_name("snes_games.tsv").read_text("utf-8").splitlines():
        if line.startswith("#"):
            continue
        crc, players, genre = line.split("\t")
        info = Info(
            multi_card=None if players == "-" else int(players),
            genres=(genre,) if genre else (),
        )
        table[crc] = replace(info, **CORRECTIONS.get(crc, {}))
    return table


def _save_size(rom: bytes) -> int | None:
    """From the ROM's own header, or None if it does not say."""
    for start in (0x7FC0, 0xFFC0, 0x40FFC0):
        header = rom[start : start + 0x20]
        if len(header) < 0x20:
            break
        if int.from_bytes(header[0x1C:0x1E], "little") ^ int.from_bytes(header[0x1E:], "little") == 0xFFFF:
            # Zero can also mean that the cartridge declares its memory elsewhere, as Star Fox does.
            exponent = header[0x18]
            return min(1024 << exponent, MAX_SAVE) if 0 < exponent < 16 else None
    return None


def lookup(path: Path) -> Info:
    """Raises OSError if the ROM cannot be read."""
    rom = path.read_bytes()
    if len(rom) % 1024 == COPIER_HEADER:
        rom = rom[COPIER_HEADER:]
    return replace(_table().get(f"{zlib.crc32(rom):08X}", UNKNOWN), save_size=_save_size(rom))
