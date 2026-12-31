"""The parts of a 3DS that differ per player: its name, its console number and its network
address. Azahar refuses two players in one room who share any of them."""

import gzip
import hashlib
import re
import secrets
import struct
from pathlib import Path

DATA = Path(".local/share/azahar-emu")
SYSTEM = DATA / "nand/data" / ("0" * 32) / "sysdata/00010017/00000000/config"
MAC = DATA / "sysdata/mac.txt"
SAVES = DATA / "sdmc/Nintendo 3DS" / ("0" * 32) / ("0" * 32) / "title/00040000"
CONFIG = Path(".config/azahar-emu/qt-config.ini")

_USERNAME, _BIRTHDAY, _LANGUAGE = 0x000A0000, 0x000A0001, 0x000A0002
_CONSOLE = (0x00090000, 0x00090001)
_CONSOLE_RANDOM = 0x00090002
_TEMPLATE = Path(__file__).parent / "templates/3ds-system.gz"


def _blocks(config: bytes) -> dict[int, tuple[int, int]]:
    """Where each setting is: offset and size. Up to four bytes are kept in the table itself."""
    count, _ = struct.unpack_from("<HH", config)
    found = {}
    for entry in range(4, 4 + 12 * count, 12):
        block, offset, size, _ = struct.unpack_from("<IIHH", config, entry)
        start = offset if size > 4 else entry + 4
        if start + size > len(config):
            raise ValueError("damaged 3DS system settings")
        found[block] = (start, size)
    return found


def _put(config: bytearray, block: int, value: bytes) -> None:
    start, size = _blocks(config)[block]
    config[start : start + size] = value.ljust(size, b"\0")[:size]


def nickname(username: str, slug: str) -> str:
    """A 3DS name has at most ten characters, and a room wants at least four. A name that has to
    be changed for that gets an ending of its own, so that no two players end up with the same."""
    name = re.sub(r"[^a-zA-Z0-9._-]", "", username)
    if name == username and 4 <= len(name) <= 10:
        return name
    return f"{name[:6]}_{hashlib.sha256(slug.encode()).hexdigest()[:3]}"


def system_settings(
    current: bytes | None, name: str, language: int | None = None, birthday: tuple[int, int] | None = None
) -> bytes:
    """The 3DS system settings with this player's name. A new console gets its own number."""
    config = bytearray(current or b"")
    try:
        if _USERNAME not in _blocks(config):
            raise ValueError
    except (ValueError, struct.error):
        config = bytearray(gzip.decompress(_TEMPLATE.read_bytes()))
        number = secrets.randbits(16)
        console = struct.pack("<Q", secrets.randbits(32) | number << 48)
        for block in _CONSOLE:
            _put(config, block, console)
        _put(config, _CONSOLE_RANDOM, struct.pack("<I", number))
    _put(config, _USERNAME, name.encode("utf-16-le"))
    if language is not None:
        _put(config, _LANGUAGE, bytes([language]))
    if birthday:
        _put(config, _BIRTHDAY, bytes(birthday))
    return bytes(config)


def mac_address() -> str:
    return "40:F4:07:" + ":".join(f"{b:02X}" for b in secrets.token_bytes(3))
