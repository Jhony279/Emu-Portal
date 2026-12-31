"""Puts the genres of a game in order: the main one first, which decides its row on the home page."""

from functools import cache
from pathlib import Path

from . import versions

# When a source gives several without saying which one matters: from what tells most about a game to
# what tells least. Nearly every game is filed under action or adventure as well.
ORDER = (
    "racing", "role-playing", "puzzle", "fighting", "beat 'em up", "platformer", "shooter", "sports", "pinball",
    "music", "quiz", "board", "card", "gambling", "strategy", "party", "simulation", "educational", "action", "adventure",
)  # fmt: skip


# Parts of the names that RomM's sources use. The first one that fits counts.
_ROMM = (
    ("role", "role-playing"), ("beat", "beat 'em up"), ("hack and slash", "beat 'em up"), ("platform", "platformer"),
    ("racing", "racing"), ("driving", "racing"), ("sport", "sports"), ("shoot", "shooter"), ("fight", "fighting"),
    ("puzzle", "puzzle"), ("pinball", "pinball"), ("music", "music"), ("quiz", "quiz"), ("trivia", "quiz"),
    ("board", "board"), ("card", "card"), ("casino", "gambling"), ("strateg", "strategy"), ("tactical", "strategy"),
    ("simulat", "simulation"), ("education", "educational"), ("party", "party"), ("adventure", "adventure"),
    ("point-and-click", "adventure"), ("visual novel", "adventure"), ("action", "action"), ("arcade", "action"),
)  # fmt: skip


def from_romm(names: list[str]) -> list[str]:
    found = (next((genre for part, genre in _ROMM if part in str(name).lower()), None) for name in names)
    return list(dict.fromkeys(g for g in found if g))


@cache
def _corrections() -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """By whole name, and by its beginning."""
    whole, beginning = {}, {}
    for line in Path(__file__).with_name("genres.tsv").read_text("utf-8").splitlines():
        if not line.startswith("#"):
            name, genres = line.split("\t")
            table = beginning if name.endswith("*") else whole
            table[name.removesuffix("*").rstrip()] = tuple(g for g in genres.split(",") if g)
    return whole, beginning


def of(file: str, known: tuple[str, ...]) -> tuple[str, ...]:
    """The genres of the game in this file, of which the tables of its console say `known`."""
    name = versions.file_key(file)
    whole, beginning = _corrections()
    if name in whole:
        return whole[name]
    words = name.split()
    for n in range(len(words), 0, -1):
        if (found := beginning.get(" ".join(words[:n]))) is not None:
            return found
    return tuple(sorted(known, key=lambda g: ORDER.index(g) if g in ORDER else len(ORDER)))
