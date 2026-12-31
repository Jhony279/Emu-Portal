"""Plugs controllers into SNES, N64, PlayStation and Wii consoles as friends join, and out as they leave.

The cores read what is in ports 2 to 4 from a file in the host's control folder, see
controllers/controllers.c, and so does Dolphin, see dolphin-link/link.cpp. Without friends there is only the host's own controller.
"""

import logging
import time
from pathlib import Path

from . import lan
from .consoles import DUALSHOCK, PSX, SNES, Console

log = logging.getLogger("emu-portal.controllers")

FILE = "controllers"
NOTHING, JOYPAD, MULTITAP = 0, 1, 257  # libretro's device numbers
DISC = "disc"


def ports(console: Console, slots: set[int], together: bool, players: int | None) -> tuple[int, int, int]:
    """What is in the ports 2, 3 and 4.

    slots: the controllers held by friends who share a console. together: on the SNES, whether this
    player has company. There, every console has to have the same plugged in at the same time, so
    it only changes while nobody is connected: when the first friend joins and the last one leaves.
    """
    if console is SNES:
        return ((MULTITAP if (players or 0) > 2 else JOYPAD) if together else NOTHING, NOTHING, NOTHING)
    pad = DUALSHOCK if console is PSX else JOYPAD
    second, third, fourth = (pad if n in slots else NOTHING for n in (2, 3, 4))
    return second, third, fourth


def plug(control: Path, devices: tuple[int, int, int], reset: bool = False) -> None:
    """Raises OSError if the folder is not there."""
    # The last number is kept, because another one resets the console.
    before = lan.read(control, FILE).split()
    count = before[3] if len(before) == 4 and before[3].isdigit() else "0"
    if reset:
        count = str(int(time.time()))
    line = " ".join([*map(str, devices), count])
    if line.split() != before:
        lan.write(control, line, FILE)
