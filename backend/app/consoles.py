"""The consoles the portal can play, and where each keeps its files."""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

# How friends play together on the server:
#   lan      everyone has a console of their own, and lan.py connects them while they run
#   netplay  every console runs the same game in step with the host's
#   link     everyone has a console and a save of their own, connected to the host's as it starts
#   shared   there is only the host's console, and friends hold its other controllers
Together = Literal["lan", "netplay", "link", "shared"]


@dataclass(frozen=True)
class Console:
    id: str
    name: str
    extensions: frozenset[str]
    save_ext: str
    profile: str  # folder of a player that is mounted as /config
    rules: str  # and the one the game container can only read
    backups: str
    emulator: Literal["melonds", "retroarch", "azahar", "dolphin"] | None  # None: only played in the browser
    together: Together | None = None
    core: str = ""  # RetroArch's
    slugs: frozenset[str] = frozenset()  # what RomM calls it, if an admin can add it

    @property
    def folder_saves(self) -> bool:
        """A save is a folder of files, which the portal handles as one zip."""
        return self.save_ext == ".zip"


NDS = Console(
    "nds", "Nintendo DS", frozenset({".nds", ".srl"}), ".sav",
    "config", "window-rules", "save-backups", "melonds", "lan",
)  # fmt: skip
N3DS = Console(
    "3ds", "Nintendo 3DS", frozenset({".cci", ".3ds"}), ".zip",
    "3ds", "3ds-rules", "3ds-save-backups", "azahar", "lan",
)  # fmt: skip
SNES = Console(
    "snes", "Super Nintendo", frozenset({".sfc", ".smc", ".fig", ".swc"}), ".srm",
    "snes", "snes-rules", "snes-save-backups", "retroarch", "netplay", "snes9x_libretro.so",
)  # fmt: skip
N64 = Console(
    "n64", "Nintendo 64", frozenset({".z64", ".n64", ".v64"}), ".srm",
    "n64", "n64-rules", "n64-save-backups", "retroarch", "shared", "mupen64plus_next_libretro.so",
)  # fmt: skip
GBA = Console(
    "gba", "Game Boy Advance", frozenset({".gba"}), ".srm",
    "gba", "gba-rules", "gba-save-backups", "retroarch", "link", "gpsp_libretro.so",
)  # fmt: skip
GB = Console("gb", "Game Boy", frozenset({".gb"}), ".srm", "gb", "gb-rules", "gb-save-backups", None)
DUALSHOCK = 517  # the PlayStation's controller, by libretro's number
# The raw .bin of a disc is not listed: every track of every game would be a game of its own.
PSX = Console(
    "psx", "PlayStation", frozenset({".cue", ".m3u", ".chd", ".pbp"}), ".srm",
    "psx", "psx-rules", "psx-save-backups", "retroarch", "shared", "pcsx_rearmed_libretro.so",
)  # fmt: skip
WII = Console(
    "wii", "Wii", frozenset({".wbfs", ".rvz", ".iso", ".wia", ".ciso"}), ".zip",
    "wii", "wii-rules", "wii-save-backups", "dolphin", "shared",
)  # fmt: skip
CONSOLES = {c.id: c for c in (NDS, N3DS, WII, PSX, SNES, N64, GBA, GB)}


def _browser(id: str, name: str, extensions: str, slugs: str = "", save_ext: str = ".srm") -> Console:
    return Console(
        id, name, frozenset(extensions.split()), save_ext,
        id, f"{id}-rules", f"{id}-save-backups", None, slugs=frozenset([id, *slugs.split()]),
    )  # fmt: skip


# Consoles that an admin can add from RomM. They are only played in the browser: see CORES in
# player.js. Files that end in .bin are left out, as that does not tell the console.
IMPORTABLE = {
    c.id: c
    for c in (
        _browser("gbc", "Game Boy Color", ".gbc"),
        _browser("nes", "Nintendo Entertainment System", ".nes .unf .unif", "famicom"),
        _browser("virtualboy", "Virtual Boy", ".vb .vboy"),
        _browser("genesis", "Sega Genesis / Mega Drive", ".md .gen .smd", "megadrive genesis-slash-megadrive sega-mega-drive-genesis"),
        _browser("sms", "Sega Master System", ".sms", "mastersystem sega-master-system"),
        _browser("gamegear", "Sega Game Gear", ".gg", "gg sega-game-gear"),
        _browser("tg16", "TurboGrafx-16 / PC Engine", ".pce", "pce pcengine turbografx16--1 turbografx-16"),
        _browser("ngp", "Neo Geo Pocket", ".ngp", "neo-geo-pocket", ".flash"),
        _browser("ngpc", "Neo Geo Pocket Color", ".ngc .npc", "neo-geo-pocket-color", ".flash"),
        _browser("wonderswan", "WonderSwan", ".ws", "ws"),
        _browser("wonderswan-color", "WonderSwan Color", ".wsc", "wonderswancolor wsc"),
        _browser("atari2600", "Atari 2600", ".a26"),
        _browser("atari5200", "Atari 5200", ".a52"),
        _browser("atari7800", "Atari 7800", ".a78"),
        _browser("lynx", "Atari Lynx", ".lnx", "atari-lynx"),
        _browser("jaguar", "Atari Jaguar", ".j64 .jag", "atari-jaguar"),
    )
}
KNOWN = CONSOLES | IMPORTABLE


def console_of(rom: str) -> Console:
    """By the file name. The consoles have no extension in common, so a path also identifies a
    game on its own in the plays and checksums."""
    suffix = PurePosixPath(rom).suffix.lower()
    return next((c for c in KNOWN.values() if suffix in c.extensions), NDS)
