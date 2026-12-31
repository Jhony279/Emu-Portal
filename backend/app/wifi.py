"""Sets the DNS server in a DS's Nintendo Wi-Fi Connection settings.

The settings are three 256-byte access points. With melonDS's built-in firmware they are
in wfcsettings.bin, after three 512-byte DSi entries. A real firmware dump holds them
1 KB before its user data. This is only for online play: LAN mode does not use it.
"""

import ipaddress
from pathlib import Path

AP, EXTENDED = 0x100, 0x200
SETTINGS_SIZE = 3 * (EXTENDED + AP)
SSID, SSID_LENGTH = 0x40, 32
PRIMARY_DNS, SECONDARY_DNS, STATUS, CONFIGURED, CHECKSUM = 0xC8, 0xCC, 0xE7, 0xEF, 0xFE
UNCONFIGURED = 0xFF
MELON_AP = b"melonAP"  # the only network melonDS offers the console


def crc16(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _seal(ap: bytearray) -> bytearray:
    ap[CHECKSUM:] = crc16(ap[:CHECKSUM]).to_bytes(2, "little")
    return ap


def _empty() -> bytearray:
    ap = bytearray(AP)
    ap[STATUS], ap[CONFIGURED] = UNCONFIGURED, 1
    return _seal(ap)


def _melon() -> bytearray:
    ap = bytearray(AP)
    ap[SSID : SSID + len(MELON_AP)] = MELON_AP
    ap[CONFIGURED] = 1
    return _seal(ap)


def default_settings() -> bytes:
    """What melonDS starts with when it has no wfcsettings.bin."""
    return b"\xff" * (3 * EXTENDED) + bytes(_melon() + _empty() + _empty())


def _is_melon(ap: bytes) -> bool:
    return ap[STATUS] != UNCONFIGURED and ap[SSID : SSID + SSID_LENGTH].rstrip(b"\0") == MELON_AP


def with_dns(data: bytes, start: int, dns: str | None, previous: str | None) -> bytes:
    """The settings with `dns` in the melonDS connection, or automatic DNS if None.

    Turning it off only removes `previous`, the address set here before, so DNS the player
    entered by hand is kept.
    """
    out = bytearray(data)
    points = [bytes(out[start + i * AP : start + (i + 1) * AP]) for i in range(3)]
    slot = next((i for i, ap in enumerate(points) if _is_melon(ap)), None)
    if slot is None:
        if dns is None:
            return data
        # Never replaces a connection from a real console unless all three are in use.
        slot = next((i for i, ap in enumerate(points) if ap[STATUS] == UNCONFIGURED), 2)
        points[slot] = bytes(_melon())
    ap = bytearray(points[slot])
    if dns:
        ap[PRIMARY_DNS : PRIMARY_DNS + 4] = ipaddress.IPv4Address(dns).packed
        ap[SECONDARY_DNS : SECONDARY_DNS + 4] = bytes(4)
    elif previous and ap[PRIMARY_DNS : PRIMARY_DNS + 4] == ipaddress.IPv4Address(previous).packed:
        ap[PRIMARY_DNS : SECONDARY_DNS + 4] = bytes(8)
    else:
        return data
    at = start + slot * AP
    out[at : at + AP] = _seal(ap)
    return bytes(out)


def firmware_start(data: bytes) -> int | None:
    """Where a firmware dump keeps its access points."""
    if len(data) not in (0x20000, 0x40000, 0x80000):
        return None
    start = int.from_bytes(data[0x20:0x22], "little") * 8 - 0x400
    return start if 0x200 <= start <= len(data) - 0x400 else None


def read_settings(path: Path) -> bytes:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return default_settings()
    return data if len(data) == SETTINGS_SIZE else default_settings()
