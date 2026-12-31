"""Prepares a user's /config folders before each launch. There is one per console."""

import filecmp
import hashlib
import logging
import math
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError

from . import discs, n3ds, wifi, wii
from .config import Settings
from .consoles import DUALSHOCK, N3DS, N64, NDS, PSX, SNES, WII, Console
from .profiles import KEYS, Preferences
from .rtc import ice_config
from .slots import Slots

log = logging.getLogger("emu-portal.seeder")

TEMPLATES = Path(__file__).parent / "templates"
CONTROL_DIR = ".emu-portal"
ICE_FILE = "rtc.json"  # in the rules folder

# Sizes melonDS accepts; anything else would stop it from booting.
BIOS_FILES = {
    "bios7.bin": {0x4000},
    "bios9.bin": {0x1000},
    "firmware.bin": {0x20000, 0x40000, 0x80000},
}

# For players who did not choose their own. The stock image maps a gamepad but leaves the keyboard unbound.
DEFAULT_KEYS = {
    "A": "x", "B": "z", "X": "s", "Y": "a", "L": "q", "R": "w", "Start": "enter", "Select": "backspace",
    "Left": "left", "Up": "up", "Right": "right", "Down": "down",
}  # fmt: skip


# melonDS's own numbers for (ScreenLayout, ScreenSizing).
LAYOUTS = {
    "side": (2, 0),  # horizontal, both the same size
    "stacked": (1, 0),  # vertical, both the same size
    "main": (2, 1),  # horizontal, top screen as large as possible
}


# Azahar's numbers for the same choices.
AZAHAR_LAYOUTS = {"side": 3, "stacked": 0, "main": 2}

# The N64 has a stick, a D-pad and four C buttons, so its keys differ from the other consoles'.
# The core expects A, B and Z on RetroArch's B, Y and L2. Z is on the key of the Y button.
N64_KEYS = {
    "left": "f", "right": "h", "up": "t", "down": "g",
    "r_x_minus": "j", "r_x_plus": "l", "r_y_minus": "i", "r_y_plus": "k", "a": "nul", "x": "nul",
}  # fmt: skip
N64_BUTTONS = {
    "l_x_minus": "Left", "l_x_plus": "Right", "l_y_minus": "Up", "l_y_plus": "Down",
    "b": "A", "y": "B", "l2": "Y", "l": "L", "r": "R", "start": "Start",
}  # fmt: skip

# The arrows are the D-pad, which every PlayStation game knows. The sticks are where the N64 has its
# D-pad and C buttons.
PSX_KEYS = {
    "l2": "num1", "r2": "num2", "l_x_minus": "f", "l_x_plus": "h", "l_y_minus": "t", "l_y_plus": "g",
    "r_x_minus": "j", "r_x_plus": "l", "r_y_minus": "i", "r_y_plus": "k",
}  # fmt: skip
PSX_BIOS = ("scph", "psxonpsp")
FOLDERS = {N3DS: n3ds.SAVES, WII: wii.SAVES}


@dataclass(frozen=True)
class LaunchOptions:
    layout: str | None = None  # a key of LAYOUTS; None keeps what the player last set in the emulator
    online: bool | None = None  # community Wi-Fi DNS on or off; None for games without online play
    players: int | None = None  # most players of the game; None if unknown
    prefs: Preferences = Preferences()
    color: int | None = None  # of the DS menu
    remote: str | None = None  # one of wii.STYLES
    discs: int = 1


def bios_status(folder: Path) -> dict[str, str]:
    """ok, missing or wrong-size for each BIOS file."""
    result = {}
    for name, sizes in BIOS_FILES.items():
        try:
            result[name] = "ok" if (folder / name).stat().st_size in sizes else "wrong-size"
        except OSError:
            result[name] = "missing"
    return result


def user_mac(slug: str) -> str:
    """A stable MAC per user. melonDS otherwise gives everyone the same one."""
    digest = hashlib.sha256(slug.encode()).hexdigest()
    return ":".join(["00", "09", "BF", digest[0:2], digest[2:4], digest[4:6]]).upper()


def disc_list(target_rom: str) -> str:
    """Where a game container finds the list of a game's discs. RetroArch names the save after it."""
    return f"/emu-portal/{Path(target_rom).stem}.m3u"


def _write(path: Path, content: str | bytes) -> None:
    """Replace atomically; this also works when the container left the file read-only."""
    tmp = path.with_name(path.name + ".emu-portal.tmp")
    tmp.write_bytes(content.encode() if isinstance(content, str) else content)
    os.replace(tmp, path)


def _set_ini(text: str, section: str, values: dict[str, str]) -> str:
    """Set values in a settings file of Qt, which marks each one that is not the default."""
    lines = text.splitlines()
    header = f"[{section}]"
    if header not in lines:
        lines += [header]
    start = lines.index(header) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("[")), len(lines))
    managed = tuple(f"{key}{suffix}" for key in values for suffix in ("=", r"\default="))
    kept = [line for line in lines[start:end] if not line.startswith(managed)]
    new = [line for key, value in values.items() for line in (f"{key}={value}", rf"{key}\default=false")]
    return "\n".join(lines[:start] + new + kept + lines[end:]) + "\n"


def _set_cfg(text: str, values: dict[str, str]) -> str:
    """Replace settings of RetroArch, which only reads the first line of each."""
    for key, value in values.items():
        line = f'{key} = "{value}"'
        text, found = re.subn(rf"(?m)^{re.escape(key)} = .*$", line, text)
        if not found:
            text += line + "\n"
    return text


class Seeder:
    def __init__(self, settings: Settings):
        self.settings = settings

    def config_dir(self, slug: str, console: Console = NDS) -> Path:
        return self.settings.users_dir / slug / console.profile

    def control_dir(self, slug: str, console: Console = NDS) -> Path:
        return self.config_dir(slug, console) / CONTROL_DIR

    def saves_dir(self, slug: str, console: Console = NDS) -> Path:
        if console in FOLDERS:
            return self.config_dir(slug, console) / FOLDERS[console]
        return self.config_dir(slug, console) / "saves"

    def backups_dir(self, slug: str, console: Console = NDS) -> Path:
        """Next to the profile, so a game container cannot reach it."""
        return self.settings.users_dir / slug / console.backups

    def slots(self, slug: str, name: str, console: Console) -> Slots:
        """A player's saves for the game that the emulator calls `name`, see library.save_name."""
        return Slots(self.slots_dir(slug), self.saves_dir(slug, console), self.backups_dir(slug, console), name, console)

    def slots_dir(self, slug: str) -> Path:
        return self.settings.users_dir / slug / "slots"

    def rules_dir(self, slug: str, console: Console = NDS) -> Path:
        """Mounted read-only. The window manager ignores rules inside the profile when it is locked down."""
        return self.settings.users_dir / slug / console.rules

    def prepare(self, slug: str, name: str, options: LaunchOptions = LaunchOptions()) -> None:
        """Create or refresh a DS profile. `name` is what other players see in LAN games."""
        config = self.config_dir(slug)
        melon, wm, control = config / ".config/melonDS", config / ".config/labwc", config / CONTROL_DIR
        for folder in (config / "saves", config / "savestates", config / "bios", melon, wm, control):
            folder.mkdir(parents=True, exist_ok=True)
        self._bios(config / "bios")
        self._melonds_config(melon / "melonDS.toml", slug, name, config / "bios", options)
        if options.online is not None:
            self._online(slug, options.online)
        _write(wm / "autostart", (TEMPLATES / "autostart.sh").read_text())
        link = self.settings.image_cores / "melonds-link.so"
        if self.settings.melonds_auto_lan and link.exists():
            self._share(link)
        self._window_rules(slug, NDS)

    def ice_servers(self, slug: str, console: Console, servers: list[dict]) -> None:
        """For Selkies, see rtc.py. It only trusts a file of its own user that nobody else can write."""
        path = self.rules_dir(slug, console) / ICE_FILE
        path.unlink(missing_ok=True)
        if servers:
            with open(path, "w", opener=lambda name, flags: os.open(name, flags | os.O_EXCL, 0o600)) as file:
                file.write(ice_config(servers))

    def _window_rules(self, slug: str, console: Console) -> None:
        rules = self.rules_dir(slug, console) / "labwc"
        rules.mkdir(parents=True, exist_ok=True)
        _write(rules / "rc.xml", (TEMPLATES / "rc.xml").read_text())

    def _prepare_retroarch(self, slug: str, options: LaunchOptions, console: Console) -> None:
        config = self.config_dir(slug, console)
        wm = config / ".config/labwc"
        for folder in (config / "saves", config / "savestates", config / CONTROL_DIR, wm):
            folder.mkdir(parents=True, exist_ok=True)
        _write(wm / "autostart", (TEMPLATES / "retroarch.sh").read_text())
        self._window_rules(slug, console)
        retroarch = (TEMPLATES / "retroarch.cfg").read_text()
        prefs = options.prefs
        keys = {button: KEYS[key][1] for button, key in (prefs.keys or DEFAULT_KEYS).items()}
        retroarch = _set_cfg(retroarch, {f"input_player1_{button.lower()}": key for button, key in keys.items()})
        if prefs.smooth is not None:
            retroarch = _set_cfg(retroarch, {"video_smooth": str(prefs.smooth).lower()})
        if prefs.volume is not None:
            level = f"{20 * math.log10(prefs.volume / 100):.1f}" if prefs.volume else "-80.0"  # decibels
            retroarch = _set_cfg(retroarch, {"audio_volume": level})
        if console is N64:
            keys = N64_KEYS | {button: keys[ours] for button, ours in N64_BUTTONS.items()}
            keys = {f"input_player1_{button}": key for button, key in keys.items()}
            # Friends hold the controllers in the other ports.
            retroarch = _set_cfg(retroarch, keys | {"input_joypad_driver": "udev", "input_max_users": "4"})
        elif console is PSX:
            keys = {f"input_player1_{button}": key for button, key in PSX_KEYS.items()}
            pads = {"input_joypad_driver": "udev", "input_max_users": "4", "input_libretro_device_p1": str(DUALSHOCK)}
            retroarch = _set_cfg(retroarch, keys | pads | {"system_directory": "/config/bios"})
            self._psx_bios(config / "bios")
            for mark in (config / "saves").glob("*.ldci"):
                mark.unlink()  # RetroArch would start with the disc that was in last
        elif console is SNES and (options.players or 0) > 2:
            retroarch += '\n# A multitap in the second port, for three to five players.\ninput_libretro_device_p2 = "257"\n'
        _write(self.rules_dir(slug, console) / "retroarch.cfg", retroarch)
        self._share(self.settings.image_cores / console.core)

    def _psx_bios(self, target: Path) -> None:
        """The core has a BIOS of its own, but some games only run with a real one."""
        target.mkdir(exist_ok=True)
        for source in self.settings.bios_dir.glob("*.bin"):
            own = target / source.name.lower()
            if source.name.lower().startswith(PSX_BIOS) and source.stat().st_size == 0x80000 and not own.exists():
                _write(own, source.read_bytes())

    def _disc_list(self, slug: str, target_rom: str) -> None:
        """A list of the game's discs, which the core takes instead of a game."""
        rom = self.settings.roms_of(PSX) / target_rom.removeprefix("/roms/")
        folder = Path(target_rom).parent
        for old in self.rules_dir(slug, PSX).glob("*.m3u"):
            old.unlink()
        lines = [f"{folder / disc.name}\n" for disc in discs.discs(rom)] or [f"{target_rom}\n"]
        _write(self.rules_dir(slug, PSX) / Path(disc_list(target_rom)).name, "".join(lines))

    def _prepare_wii(self, slug: str, options: LaunchOptions) -> None:
        config = self.config_dir(slug, WII)
        wm, dolphin = config / ".config/labwc", config / wii.HOME / "Config"
        for folder in (config / CONTROL_DIR, wm, dolphin):
            folder.mkdir(parents=True, exist_ok=True)
        _write(wm / "autostart", (TEMPLATES / "wii.sh").read_text())
        self._window_rules(slug, WII)
        link = self.settings.image_cores / "dolphin-link.so"
        if link.exists():
            self._share(link)
        prefs = options.prefs
        _write(dolphin / "Dolphin.ini", wii.settings(prefs.volume))
        _write(dolphin / "GFX.ini", wii.graphics(prefs.smooth))
        _write(dolphin / "WiimoteNew.ini", wii.wiimotes(options.remote or wii.STYLES[0]))
        language = "" if prefs.language is None else str(wii.LANGUAGES[prefs.language])
        _write(config / CONTROL_DIR / "language", language)

    def _prepare_3ds(self, slug: str, name: str, target_rom: str, options: LaunchOptions) -> None:
        config = self.config_dir(slug, N3DS)
        wm = config / ".config/labwc"
        files = {n: config / p for n, p in (("system", n3ds.SYSTEM), ("mac", n3ds.MAC), ("config", n3ds.CONFIG))}
        for folder in (config / CONTROL_DIR, wm, *(f.parent for f in files.values())):
            folder.mkdir(parents=True, exist_ok=True)
        _write(wm / "autostart", (TEMPLATES / "3ds.sh").read_text())
        self._window_rules(slug, N3DS)
        link = self.settings.image_cores / "azahar-link.so"
        if link.exists():
            self._share(link)

        system = files["system"].read_bytes() if files["system"].exists() else None
        prefs = options.prefs
        changed = n3ds.system_settings(
            system, n3ds.nickname(prefs.nickname or name, slug), prefs.language, prefs.birthday
        )
        if changed != system:
            _write(files["system"], changed)
        if not files["mac"].exists():
            _write(files["mac"], n3ds.mac_address())

        source = files["config"] if files["config"].exists() else TEMPLATES / "azahar.ini"
        text = source.read_text(encoding="utf-8", errors="replace")
        rom = target_rom.replace("\\", "\\\\").replace('"', '\\"')
        # Without a cartridge, games do not find their own download play part, and Mario Kart 7
        # then does not find other players.
        text = _set_ini(text, "UI", {r"Paths\inserted_cartridge": f'"{rom}"', "confirmClose": "false"})
        text = _set_ini(text, "Miscellaneous", {"check_for_update_on_start": "false"})
        if options.layout:
            text = _set_ini(text, "Layout", {"layout_option": str(AZAHAR_LAYOUTS[options.layout])})
        if prefs.smooth is not None:
            text = _set_ini(text, "Layout", {"filter_mode": str(prefs.smooth).lower()})
        if prefs.volume is not None:
            text = _set_ini(text, "Audio", {"volume": f"{prefs.volume / 100:g}"})
        _write(files["config"], text)

    def _share(self, source: Path) -> None:
        """Copy a file of the portal's image to where game containers can mount it."""
        self.settings.cores_dir.mkdir(parents=True, exist_ok=True)
        target = self.settings.cores_dir / source.name
        if not target.exists() or not filecmp.cmp(source, target, shallow=False):
            # Replaced, not overwritten: a running game has the old one open.
            _write(target, source.read_bytes())

    def seed(
        self, slug: str, name: str, target_rom: str, options: LaunchOptions = LaunchOptions(), console: Console = NDS
    ) -> None:
        """Everything a launch needs."""
        if console.emulator == "retroarch":
            self._prepare_retroarch(slug, options, console)
            if console is PSX:
                self._disc_list(slug, target_rom)
        elif console is N3DS:
            self._prepare_3ds(slug, name, target_rom, options)
        elif console is WII:
            self._prepare_wii(slug, options)
        else:
            self.prepare(slug, name, options)
        control = self.control_dir(slug, console)
        for marker in ("stop", "stopped", "running", "lan", "lan-status", "disc", "controllers-status"):
            (control / marker).unlink(missing_ok=True)
        if console.together in ("netplay", "shared"):
            _write(control / "controllers", "0 0 0 0")  # the friends' controllers come when they do
        _write(control / "rom", target_rom)

    def _online(self, slug: str, on: bool) -> None:
        """Point the console's Wi-Fi settings at the community server, or back to automatic."""
        config = self.config_dir(slug)
        marker = self.settings.users_dir / slug / "wfc-dns"  # what was set last time
        previous = marker.read_text().strip() if marker.exists() else None
        dns = self.settings.wfc_dns if on else None
        if on and not dns:
            return
        if all(state == "ok" for state in bios_status(config / "bios").values()):
            path = config / "bios/firmware.bin"
            data = path.read_bytes()
            start = wifi.firmware_start(data)
            if start is None:
                log.warning("%s: no Wi-Fi settings found in firmware.bin", slug)
                return
        else:
            path = config / ".config/melonDS/wfcsettings.bin"
            data = wifi.read_settings(path)
            start = 3 * wifi.EXTENDED
        changed = wifi.with_dns(data, start, dns, previous)
        if dns:
            _write(marker, dns)
        if changed != data:
            _write(path, changed)

    def _bios(self, target: Path) -> None:
        # Copied rather than mounted: melonDS writes settings back to firmware.bin.
        shared = bios_status(self.settings.bios_dir)
        own = bios_status(target)
        for name in BIOS_FILES:
            if own[name] != "ok" and shared[name] == "ok":
                tmp = target / f"{name}.tmp"
                shutil.copyfile(self.settings.bios_dir / name, tmp)
                os.replace(tmp, target / name)

    def _melonds_config(self, path: Path, slug: str, name: str, bios: Path, options: LaunchOptions) -> None:
        first_run = not path.exists()
        source = TEMPLATES / "melonDS.toml" if first_run else path
        try:
            doc = tomlkit.parse(source.read_text(encoding="utf-8"))
        except (TOMLKitError, UnicodeDecodeError):
            log.warning("%s: melonDS.toml is unreadable; kept as melonDS.toml.broken and recreated", slug)
            os.replace(path, path.with_name("melonDS.toml.broken"))
            first_run = True
            doc = tomlkit.parse((TEMPLATES / "melonDS.toml").read_text(encoding="utf-8"))

        def put(dotted: str, value) -> None:
            *tables, key = dotted.split(".")
            node = doc
            for table in tables:
                if not isinstance(node.get(table), dict):
                    node[table] = tomlkit.table()
                node = node[table]
            if node.get(key) != value:
                node[key] = value

        # Only paths, identity, the chosen screen layout and what the player set in their
        # profile are managed. Everything else they change in melonDS stays as they left it.
        put("Instance0.SaveFilePath", "/config/saves")
        put("Instance0.SavestatePath", "/config/savestates")
        put("Instance0.Firmware.OverrideSettings", True)
        put("Instance0.Firmware.MAC", user_mac(slug))
        put("LAN.PlayerName", name[:31])

        external = all(state == "ok" for state in bios_status(bios).values())
        put("Emu.ExternalBIOSEnable", external)
        if external:
            put("DS.BIOS7Path", "/config/bios/bios7.bin")
            put("DS.BIOS9Path", "/config/bios/bios9.bin")
            put("DS.FirmwarePath", "/config/bios/firmware.bin")

        if options.layout:
            arrangement, sizing = LAYOUTS[options.layout]
            put("Instance0.Window0.ScreenLayout", arrangement)
            put("Instance0.Window0.ScreenSizing", sizing)
            put("Instance0.Window0.ScreenSwap", False)
            put("Instance0.Window0.ScreenRotation", 0)

        if first_run:
            put("Instance0.Firmware.Username", name[:10])
            put("Instance0.Firmware.Language", 1)
            put("Instance0.Firmware.BirthdayMonth", 1)
            put("Instance0.Firmware.BirthdayDay", 1)

        prefs = options.prefs
        if first_run or prefs.keys:
            for button, key in (prefs.keys or DEFAULT_KEYS).items():
                put(f"Instance0.Keyboard.{button}", KEYS[key][0])
        birth_month, birth_day = prefs.birthday or (None, None)
        for key, value in (
            ("Firmware.Username", prefs.nickname),
            ("Firmware.Language", prefs.language),
            ("Firmware.BirthdayMonth", birth_month),
            ("Firmware.BirthdayDay", birth_day),
            ("Firmware.FavouriteColour", options.color),
            ("Window0.ScreenFilter", prefs.smooth),
            ("Audio.Volume", None if prefs.volume is None else round(prefs.volume * 2.56)),
        ):
            if value is not None:
                put(f"Instance0.{key}", value)

        _write(path, tomlkit.dumps(doc))
