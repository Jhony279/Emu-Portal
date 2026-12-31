"""What a DS cartridge offers, looked up by the code in its ROM header."""

from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

# Save sizes by melonDS's save type numbers.
_KB = 1024
SAVE_SIZES = (0, 512, 8 * _KB, 64 * _KB, 128 * _KB, 256 * _KB, 512 * _KB, 1024 * _KB, 8192 * _KB, 16384 * _KB, 65536 * _KB)


@dataclass(frozen=True)
class Info:
    code: str = ""
    revision: int | None = None
    multi_card: int | None = None  # most players with a cartridge each; None if the game is unknown
    download_play: int | None = None  # most players from a single cartridge
    online: bool = False  # used Nintendo Wi-Fi Connection
    genres: tuple[str, ...] = ()
    save_size: int | None = None  # None if unknown
    title_id: str = ""  # 3DS and Wii only: names the folder of its save
    title: str = ""  # Wii only, where files are often named after the disc's code
    discs: int = 1
    controls: tuple[str, ...] = ()  # Wii only: ways to hold the Wii Remote, the usual one first
    server: bool = True  # False if it can only be played in the browser
    # Only for finding several ROMs of one game, see versions.py.
    cartridge: str = ""  # the code without its region
    content: str = ""  # the same if the file format differs, but some homebrew shares it too

    @property
    def players(self) -> int | None:
        return None if self.multi_card is None else max(self.multi_card, self.download_play or 1)


UNKNOWN = Info()

# Where the data file is wrong. Keys leave out the region, the code's last letter.
CORRECTIONS: dict[str, dict] = {
    "YJB": {"multi_card": 2},  # LEGO Batman: two-player co-op
    "B3P": {"genres": ("action", "adventure")},  # Spider-Man: Shattered Dimensions: genre missing
    # These only exchange items, rescues or levels; nobody plays together.
    "YFT": {"multi_card": 1, "download_play": 1},  # Pokémon Mystery Dungeon: Explorers of Time
    "YFY": {"multi_card": 1, "download_play": 1},  # Pokémon Mystery Dungeon: Explorers of Darkness
    "C2S": {"multi_card": 1, "download_play": 1},  # Pokémon Mystery Dungeon: Explorers of Sky
    "AMQ": {"multi_card": 1, "download_play": 1},  # Mario vs. Donkey Kong 2
}


@cache
def _table() -> dict[str, Info]:
    """By full code, and by the code without its region for regions that are not listed."""
    table: dict[str, Info] = {}
    for line in Path(__file__).with_name("ds_games.tsv").read_text("utf-8").splitlines():
        if line.startswith("#"):
            continue
        code, multi, single, online, save, genres = line.split("\t")
        tags = [g for g in genres.split(",") if g]
        if "shooter" in tags and "simulation" in tags:
            tags.remove("simulation")  # GameTDB files war games under simulation
        info = Info(
            multi_card=int(multi),
            download_play=int(single),
            online=online == "1",
            genres=tuple(tags),
            save_size=None if save == "-" else SAVE_SIZES[int(save)],
        )
        info = replace(info, **CORRECTIONS.get(code[:3], {}))
        table[code] = info
        table.setdefault(code[:3], replace(info, save_size=None))
    return table


def lookup(rom: Path) -> Info:
    """Raises OSError if the ROM cannot be read."""
    with rom.open("rb") as f:
        header = f.read(0x20)
    if len(header) < 0x20:
        return UNKNOWN
    code = header[12:16].decode("ascii", "replace")
    table = _table()
    known = table.get(code) or table.get(code[:3]) or UNKNOWN
    code = code if code.isascii() and code.isalnum() else ""
    return replace(known, code=code, cartridge=code[:3], revision=header[0x1E])
