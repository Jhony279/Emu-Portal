"""Finds ROMs of the same game, so that the library shows it once."""

import re
import unicodedata
from pathlib import PurePosixPath

from .catalog import UNKNOWN, Info
from .consoles import NDS, console_of
from .models import Game

_TAG = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")
_NUMBER = re.compile(r"^\d{4} - ")  # of scene releases, as in "0168 - Mario Kart DS"
_SHORT = {"U": "USA", "E": "Europe", "J": "Japan", "W": "World", "UE": "USA, Europe", "JU": "Japan, USA"}
_REVISION = re.compile(r"^(?:rev\s*|v)(\d+(?:\.\d+)*|[a-z])$")
_UNFINISHED = re.compile(r"\b(beta|proto(type)?|demo|sample|hack|pirate|unl|aftermarket)\b|^[bhot]\d*$")


def _clean(file: str) -> str:
    """The file name without its extension, and without what tools and groups add in front and behind."""
    path = PurePosixPath(file)
    stem = path.stem if len(path.suffix) <= 5 else path.name
    stem = stem.removesuffix("-decrypted")
    return _NUMBER.sub("", stem) if console_of(file) is NDS else stem


def _key(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title.casefold().replace("&", " and "))
    plain = "".join(c for c in plain if not unicodedata.combining(c)).replace("'", "")
    words = "".join(c if c.isalnum() else " " for c in plain).split()
    return " ".join(w for w in words if w not in ("the", "a", "an")) or " ".join(words)


def tags(file: str) -> list[str]:
    """What the file name says in brackets: region, languages, revision."""
    found = [t.strip() for pair in _TAG.findall(_clean(file)) for t in pair]
    return [_SHORT.get(t, t) for t in found if t not in ("", "!")]  # [!] only says that it is a good copy


def title(file: str) -> str:
    """A readable name for a game that RomM does not know yet."""
    stem = _clean(file)
    name = " ".join(_TAG.sub(" ", stem).split()) or stem
    main, dash, rest = name.partition(" - ")
    if match := re.fullmatch(r"(.+), (The|A|An)", main):
        main = f"{match[2]} {match[1]}"
    return main + dash + rest


def file_key(file: str) -> str:
    return _key(_TAG.sub(" ", _clean(file))) or file


def name_key(name: str) -> str:
    """The same for a name that is not a file's."""
    return _key(_TAG.sub(" ", name)) or name


def _title_key(game: Game) -> str:
    return file_key(game.fs_name)


def _rank(game: Game, info: Info) -> tuple:
    """Lower is the better one to offer to somebody who has played none of them."""
    found = [t.casefold() for t in tags(game.fs_name)]
    regions = {part.strip() for t in found for part in t.split(",")}
    revision = (info.revision or 0,)
    for tag in found:
        if match := _REVISION.match(tag):
            text = match[1]
            revision = tuple(map(int, text.split("."))) if text[0].isdigit() else (ord(text) - ord("a") + 1,)
    return (
        game.status != "ready",
        any(_UNFINISHED.search(t) for t in found),
        info.players is None,
        0 if regions & {"usa", "us", "world"} else 1 if "europe" in regions else 2,
        tuple(-n for n in revision),
        game.id < 0,
        game.id,
    )


def group(games: list[Game], info: dict[int, Info], checksums: dict[str, str]) -> dict[int, dict]:
    """By game id: `group`, shared by the ROMs of one game, the `rank` in it, `content`, shared by
    those in the group that hold the same ROM, and the `name` to show.

    ROMs belong together if their files have the same title, if they are identical, or if both
    RomM's name and the cartridge's own code agree. RomM's name alone is a guess and often wrong.
    """
    parent = {g.id: g.id for g in games}

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    ready = [g for g in games if g.status == "ready"]
    first: dict[tuple, int] = {}
    named: dict[tuple, int] = {}
    content = {}
    for g in ready:
        known = info.get(g.id, UNKNOWN)
        checksum = checksums.get(g.rel_path, "")
        content[g.id] = known.content or checksum
        keys = [("title", _title_key(g))]
        if known.cartridge:
            keys.append(("cartridge", known.cartridge, _key(g.name)))
        if checksum:
            keys.append(("checksum", checksum))
        for key in keys:
            parent[root(g.id)] = root(first.setdefault((g.platform, *key), g.id))
        named.setdefault((g.platform, _key(g.name)), g.id)
    # A file that is gone or packed can only be told by its names. It never connects two others.
    for g in games:
        if g.status != "ready":
            key = (g.platform, "title", _title_key(g))
            other = first.get(key, named.get((g.platform, _key(g.name))))
            parent[g.id] = root(first.setdefault(key, g.id) if other is None else other)

    members: dict[int, list[Game]] = {}
    for g in games:
        members.setdefault(root(g.id), []).append(g)
    found = {}
    names: dict[tuple, list[list[Game]]] = {}
    for same_game in members.values():
        same_game.sort(key=lambda g: _rank(g, info.get(g.id, UNKNOWN)))
        names.setdefault((same_game[0].platform, _key(same_game[0].name)), []).append(same_game)
        for rank, g in enumerate(same_game):
            found[g.id] = {"group": same_game[0].id, "rank": rank, "content": content.get(g.id) or None, "name": g.name}
    # Different games with one name: where the file says something else, RomM is probably wrong.
    for (_, name), same_name in names.items():
        for g in (g for same_game in same_name for g in same_game if len(same_name) > 1):
            if _title_key(g) != name:
                found[g.id]["name"] = title(g.fs_name)
    return found
