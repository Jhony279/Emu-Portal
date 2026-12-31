"""What players set for themselves: their picture, a colour, and how their games behave."""

import calendar
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .consoles import KNOWN
from .models import Profile, User

MAX_PICTURE = 300_000
MAX_SIDE = 1024

BUTTONS = ("A", "B", "X", "Y", "L", "R", "Start", "Select", "Up", "Down", "Left", "Right")
# Each key as Qt numbers it, for melonDS, and as RetroArch calls it. T, F, G, H, I, J, K, L, 1
# and 2 are missing because they are the other sticks and buttons of the N64 and 3DS, and M is
# the DS microphone in offline play. Keep in step with frontend/src/profile.ts.
KEYS: dict[str, tuple[int, str]] = {
    **{c: (ord(c.upper()), c) for c in "abcdenopqrsuvwxyz"},
    **{c: (ord(c), f"num{c}") for c in "03456789"},
    "enter": (0x01000004, "enter"),
    "backspace": (0x01000003, "backspace"),
    "space": (0x20, "space"),
    "left": (0x01000012, "left"),
    "up": (0x01000013, "up"),
    "right": (0x01000014, "right"),
    "down": (0x01000015, "down"),
}


PadType = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")]
Place = Annotated[str, Field(pattern=r"^(1?[0-9]|a[0-3][+-])$")]  # on a standard gamepad
Input = Annotated[str, Field(pattern=r"^(b[0-9]{1,2}|a[0-9]{1,2}[+-])$")]  # on the real one


class Preferences(BaseModel):
    """None leaves a setting as it is in the emulator."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    start: Literal["ask", "internet", "offline"] = "ask"  # what Play does
    fullscreen: bool = True
    volume: int | None = Field(default=None, ge=0, le=100)
    smooth: bool | None = None
    keys: dict[str, str] | None = None  # by button
    # What the buttons of controllers do: by type of controller, console and place, see gamepads.ts.
    pads: dict[PadType, dict[str, dict[Place, Input]]] = Field(default={}, max_length=30)
    # What games on the DS and 3DS see as the owner of the console.
    nickname: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]([A-Za-z0-9 ._-]{0,8}[A-Za-z0-9._-])?$")] | None = None
    language: int | None = Field(default=None, ge=0, le=5)  # Japanese, English, French, German, Italian, Spanish
    birthday: tuple[int, int] | None = None  # month, day

    @field_validator("keys")
    @classmethod
    def _keys(cls, keys):
        if keys is None:
            return keys
        if set(keys) != set(BUTTONS) or not set(keys.values()) <= set(KEYS):
            raise ValueError("unknown button or key")
        if len(set(keys.values())) != len(keys):
            raise ValueError("a key can only be used for one button")
        return keys

    @field_validator("pads")
    @classmethod
    def _pads(cls, pads):
        if any(console != "all" and console not in KNOWN for profiles in pads.values() for console in profiles):
            raise ValueError("unknown console")
        return pads

    @field_validator("birthday")
    @classmethod
    def _birthday(cls, birthday):
        if birthday is not None:
            month, day = birthday
            if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(2024, month)[1]:
                raise ValueError("there is no such day")
        return birthday


def preferences(profile: Profile | None) -> Preferences:
    try:
        return Preferences.model_validate_json(profile.preferences) if profile else Preferences()
    except ValidationError:  # from another version of the portal
        return Preferences()


def view(profile: Profile | None) -> dict:
    return {
        "color": profile.color if profile else None,
        "picture": profile.picture_version if profile else None,
        "preferences": preferences(profile).model_dump(),
    }


async def people(db: AsyncSession, slugs: set[str], names: set[str]) -> dict[str, dict]:
    """How to show these players, by slug. `names` are usernames."""
    rows = await db.execute(
        select(User.storage_slug, User.username, Profile.color, Profile.picture_version)
        .outerjoin(Profile, Profile.user_id == User.id)
        .where(User.storage_slug.in_(slugs) | User.username.in_(names))
    )
    return {slug: {"username": name, "color": color, "picture": picture} for slug, name, color, picture in rows}


def jpeg_size(data: bytes) -> tuple[int, int] | None:
    """Width and height, or None if this is not a JPEG picture."""
    if data[:3] != b"\xff\xd8\xff":
        return None
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[at + 7 : at + 9]), int.from_bytes(data[at + 5 : at + 7])
        at += 2 + int.from_bytes(data[at + 2 : at + 4])
    return None
