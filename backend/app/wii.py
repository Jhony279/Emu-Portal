"""Wii discs, and what Dolphin has to be told to play them with ordinary gamepads."""

from dataclasses import dataclass
from pathlib import Path

HOME = Path("dolphin")  # Dolphin's folder in the profile
SAVES = HOME / "Wii/title/00010000"
MAGIC = b"\x5d\x1c\x9e\xa3"  # of a Wii disc, at 0x18 of its header

# How the Wii Remote is held:
#   wiimote   pointed at the screen
#   nunchuk   the same, with a Nunchuk in the other hand
#   sideways  like a small gamepad
#   classic   put away, with a Classic Controller plugged into it
STYLES = ("wiimote", "nunchuk", "sideways", "classic")
# By the DS's number: Japanese, English, French, German, Italian, Spanish.
LANGUAGES = (0, 1, 3, 2, 5, 4)


@dataclass(frozen=True)
class Disc:
    id: str  # RMCE01: the game, its region and its publisher
    number: int  # from 0
    revision: int
    title: str


def disc(path: Path) -> Disc | None:
    """Raises OSError if the file cannot be read."""
    with path.open("rb") as f:
        head = f.read(16).ljust(16, b"\0")
        kind = head[:4]
        if kind == b"WBFS":
            start = 1 << min(head[8], 16)  # the first sector is WBFS's own
        elif kind in (b"RVZ\x01", b"WIA\x01"):
            start = 0x58
        elif kind == b"CISO":
            start = 0x8000
        else:
            start = 0
        f.seek(start)
        header = f.read(0x60)
    code = header[:6].decode("ascii", "replace")
    if len(header) < 0x60 or header[0x18:0x1C] != MAGIC or not (code.isascii() and code.isalnum()):
        return None
    title = header[0x20:0x60].split(b"\0")[0].decode("ascii", "replace").strip()
    return Disc(code, header[6], header[7], title)


def save_name(code: str) -> str:
    """The folder of a game's save: its code without the publisher, in hexadecimal."""
    return code[:4].encode().hex()


# The buttons of a gamepad as Dolphin calls them. The keyboard is made into a gamepad too, by
# frontend/src/pad.ts, and so is the mouse: its place on the screen is the right stick's.
_POINT = {
    **{f"IR/{to}": f"`Right {axis}`" for to, axis in (("Up", "Y+"), ("Down", "Y-"), ("Left", "X-"), ("Right", "X+"))},
    # Measured in Wii Play, so that the edges of the stick are those of the picture and the remote
    # points where the mouse is.
    "IR/Total Yaw": "14", "IR/Total Pitch": "15", "IR/Vertical Offset": "25",
}
_BOTH = ("X", "Y", "Z")
_STICKS = (("Up", "Y+"), ("Down", "Y-"), ("Left", "X-"), ("Right", "X+"))
_PAD = {f"D-Pad/{to}": f"`Pad {pad}`" for to, pad in (("Up", "N"), ("Down", "S"), ("Left", "W"), ("Right", "E"))}
_PAD_OR_STICK = {
    f"D-Pad/{to}": f"`Pad {pad}` | (`Left {axis}` > 0.5)"
    for (to, axis), pad in zip(_STICKS, ("N", "S", "W", "E"), strict=True)
}
_MENU = {"Buttons/-": "Back", "Buttons/+": "Start", "Buttons/Home": "Guide"}
_SWING = {f"Swing/{to}": f"`Shoulder R` & `Right {axis}`" for to, axis in _STICKS}


def _shake(button: str, part: str = "") -> dict[str, str]:
    return {f"{part}Shake/{axis}": button for axis in _BOTH}


CONTROLS: dict[str, dict[str, str]] = {
    "wiimote": {
        "Extension": "None",
        "Buttons/A": "`Button S`", "Buttons/B": "`Button E` | `Trigger R`",
        "Buttons/1": "`Button N`", "Buttons/2": "`Trigger L`",
        **_MENU, **_PAD_OR_STICK, **_POINT, **_SWING, **_shake("`Button W`"),
        **{f"Tilt/{to}": f"`Shoulder L` & `Right {axis}`" for to, axis in
           (("Forward", "Y+"), ("Backward", "Y-"), ("Left", "X-"), ("Right", "X+"))},
        "Hotkeys/Sideways Toggle": "`Thumb R`",
    },
    "nunchuk": {
        "Extension": "Nunchuk",
        "Buttons/A": "`Button S`", "Buttons/B": "`Button E` | `Trigger R`",
        "Buttons/1": "`Thumb L`", "Buttons/2": "`Thumb R`",
        **_MENU, **_PAD, **_POINT, **_SWING, **_shake("`Button W`"),
        "Nunchuk/Buttons/C": "`Shoulder L`", "Nunchuk/Buttons/Z": "`Trigger L`",
        **{f"Nunchuk/Stick/{to}": f"`Left {axis}`" for to, axis in _STICKS}, **_shake("`Button N`", "Nunchuk/"),
    },
    "sideways": {
        "Extension": "None", "Options/Sideways Wiimote": "True",
        "Buttons/A": "`Button N`", "Buttons/B": "`Trigger R`",
        "Buttons/1": "`Button E` | `Button W`", "Buttons/2": "`Button S`",
        **_MENU, **_PAD_OR_STICK, **_POINT, **_shake("`Shoulder L` | `Shoulder R`"),
        "Tilt/Left": "`Right X-`", "Tilt/Right": "`Right X+`",
        "Hotkeys/Sideways Toggle": "`Thumb R`",
    },
    "classic": {
        "Extension": "Classic",
        "Classic/Buttons/A": "`Button S`", "Classic/Buttons/B": "`Button E`",
        "Classic/Buttons/X": "`Button N`", "Classic/Buttons/Y": "`Button W`",
        "Classic/Buttons/ZL": "`Shoulder L`", "Classic/Buttons/ZR": "`Shoulder R`",
        **{f"Classic/{key}": value for key, value in _MENU.items()},
        "Classic/Triggers/L": "`Trigger L`", "Classic/Triggers/R": "`Trigger R`",
        "Classic/Triggers/L-Analog": "`Trigger L`", "Classic/Triggers/R-Analog": "`Trigger R`",
        **{f"Classic/{key}": value for key, value in _PAD.items()},
        **{f"Classic/{side} Stick/{to}": f"`{side} {axis}`" for side in ("Left", "Right") for to, axis in _STICKS},
    },
}  # fmt: skip


def wiimotes(style: str) -> str:
    """Dolphin's WiimoteNew.ini. Only the first Wii Remote is there from the start, see wii.sh."""
    lines = []
    for player in range(4):
        lines += [f"[Wiimote{player + 1}]", f"Source = {int(player == 0)}", f"Device = {DEVICE.format(player)}"]
        lines += [f"{key} = {value}" for key, value in CONTROLS[style].items()]
    return "\n".join([*lines, "[BalanceBoard]", "Source = 0", ""])


DEVICE = "SDL/{}/Xbox 360 Controller"  # the gamepads that Selkies offers


def ini(sections: dict[str, dict[str, object]]) -> str:
    return "\n".join(
        line for name, values in sections.items() for line in (f"[{name}]", *(f"{k} = {v}" for k, v in values.items()), "")
    )


def settings(volume: int | None) -> str:
    """Dolphin.ini: no questions, no messages over the game, and nothing sent to anybody."""
    return ini(
        {
            "Analytics": {"Enabled": False, "PermissionAsked": True},
            "AutoUpdate": {"UpdateTrack": ""},
            "General": {"UseDiscordPresence": False},
            "Interface": {
                "ConfirmStop": False, "UsePanicHandlers": False, "OnScreenDisplayMessages": False,
                "CursorVisibility": 0,
            },
            "Display": {"Fullscreen": True, "RenderToMain": False, "DisableScreenSaver": False},
            "Input": {"BackgroundInput": True},
            "DSP": {"Volume": 100 if volume is None else volume},
            "Core": {
                "SIDevice0": 0, "SIDevice1": 0, "SIDevice2": 0, "SIDevice3": 0,
                "WiimoteContinuousScanning": False, "WiimoteControllerInterface": False,
            },
        }
    )  # fmt: skip


def graphics(smooth: bool | None) -> str:
    """GFX.ini. Shaders are compiled in the background, so that new effects do not stop the picture."""
    return ini(
        {
            "Settings": {"InternalResolution": 2, "ShaderCompilationMode": 2, "wideScreenHack": False},
            "Enhancements": {"ForceTextureFiltering": 2 if smooth else 0},
        }
    )
