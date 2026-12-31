import ipaddress
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .consoles import CONSOLES, IMPORTABLE, N3DS, PSX, WII, Console


@dataclass(frozen=True)
class Import:
    """A console that an admin added from RomM."""

    platform: str  # RomM's fs_slug
    folder: str  # in library_dir


class Settings(BaseSettings):
    # Without the values in error messages: some of them are secrets.
    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True, hide_input_in_errors=True)

    # Portal
    admin_username: str = "admin"
    admin_password: str = ""
    session_days: int = Field(default=30, ge=1, le=365)
    # auto: Secure cookies whenever the request arrived over HTTPS. always: force it.
    cookie_secure: str = Field(default="auto", pattern="^(auto|always)$")
    data_dir: Path = Path("/data")
    static_dir: Path = Path("/app/static")

    # Host paths: the Docker daemon resolves bind mounts on the host, not in the portal container.
    host_data_path: str = "/DATA/AppData/ds-portal"
    host_nds_roms_path: str = ""
    roms_dir: Path = Path("/roms")
    host_snes_roms_path: str = ""
    snes_roms_dir: Path = Path("/roms-snes")
    host_n64_roms_path: str = ""
    n64_roms_dir: Path = Path("/roms-n64")
    host_gba_roms_path: str = ""
    gba_roms_dir: Path = Path("/roms-gba")
    host_gb_roms_path: str = ""
    gb_roms_dir: Path = Path("/roms-gb")
    host_3ds_roms_path: str = ""
    n3ds_roms_dir: Path = Path("/roms-3ds")
    host_psx_roms_path: str = ""
    psx_roms_dir: Path = Path("/roms-psx")
    host_wii_roms_path: str = ""
    wii_roms_dir: Path = Path("/roms-wii")
    # The folder with a folder per console, for the consoles that an admin adds from RomM.
    library_dir: Path = Path("/library")
    _imported: dict[str, Import] = PrivateAttr(default_factory=dict)  # by console, from the database

    # RomM
    romm_url: str = ""
    romm_api_token: str = ""
    romm_username: str = ""
    romm_password: str = ""
    romm_nds_platform_slugs: str = "nds"
    romm_snes_platform_slugs: str = "snes,sfam"
    romm_n64_platform_slugs: str = "n64"
    romm_gba_platform_slugs: str = "gba"
    romm_gb_platform_slugs: str = "gb"
    romm_3ds_platform_slugs: str = "3ds,n3ds,new-nintendo-3ds"
    romm_psx_platform_slugs: str = "psx,ps"
    romm_wii_platform_slugs: str = "wii"
    romm_sync_interval_minutes: int = Field(default=360, ge=5)
    # The address people open RomM at in their browser, for the "RomM" buttons. Empty hides them.
    romm_public_url: str = ""
    # Sign-in with RomM accounts
    romm_auth_enabled: bool = True
    romm_auth_allowed_roles: str = ""  # comma-separated; empty allows every enabled RomM user
    romm_auto_promote_admins: bool = False

    # Docker / game containers
    docker_host: str = "tcp://docker-socket-proxy:2375"
    melonds_image: str = "lscr.io/linuxserver/melonds:latest"
    melonds_lan_fix: bool = True
    melonds_auto_lan: bool = True
    retroarch_image: str = "lscr.io/linuxserver/retroarch:latest"
    azahar_image: str = "lscr.io/linuxserver/azahar:latest"
    dolphin_image: str = "lscr.io/linuxserver/dolphin:latest"
    image_cores: Path = Path("/app/cores")  # emulator cores and helpers in the portal's own image
    # Larger 3DS games do not fit in a browser and are only played on the server. 0 turns 3DS offline play off.
    offline_3ds_max_mb: int = Field(default=1024, ge=0)
    # The same for PlayStation games. The browser keeps every disc of the game in memory.
    offline_psx_max_mb: int = Field(default=1024, ge=0)
    # DNS server of a community replacement for Nintendo Wi-Fi Connection. Empty hides the option.
    wfc_dns: str = "178.62.43.212"
    # WebRTC streams, with a TURN server for networks that block direct connections. Without
    # TURN_URL, every stream goes through the portal. Both can be several, separated by commas.
    turn_url: str = ""
    turn_username: str = ""
    turn_credential: str = ""
    stun_url: str = "stun:stun.l.google.com:19302"  # or off
    # The server's address in the home network. Players there then connect to a UDP port of the
    # server, one for each game from LAN_UDP_PORT on. Empty publishes no port. Needs TURN_URL.
    lan_address: str = ""
    lan_udp_port: int = Field(default=59000, ge=1024, le=65000)
    game_network: str = "emu_lan"
    max_concurrent_containers: int = Field(default=6, ge=1)
    container_memory_limit: str = "3g"
    enable_igpu: bool = True
    puid: int = 1000
    pgid: int = 1000
    tz: str = "Etc/UTC"
    idle_timeout_minutes: float = Field(default=15, gt=0)
    start_timeout_seconds: int = 120

    @field_validator("romm_public_url")
    @classmethod
    def _web_address(cls, value: str) -> str:
        # Used as a link, so nothing but http and https.
        if value and not value.lower().startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("wfc_dns")
    @classmethod
    def _dns_address(cls, value: str) -> str:
        value = value.strip().lower()
        return "" if value in ("", "off", "none") else str(ipaddress.IPv4Address(value))

    @field_validator("lan_address")
    @classmethod
    def _lan_address(cls, value: str) -> str:
        value = value.strip().lower()
        return "" if value in ("", "off", "none") else str(ipaddress.IPv4Address(value))

    @field_validator("turn_url", "stun_url")
    @classmethod
    def _ice_urls(cls, value: str, info) -> str:
        # Browsers refuse the whole list over one bad address, and no stream would start.
        value = "" if value.strip().lower() in ("off", "none") else value
        urls = [url.strip() for url in value.split(",") if url.strip()]
        scheme, example = ("turns?", "turn:turn.example.com:3478") if info.field_name == "turn_url" else ("stun", "stun:stun.example.com:3478")
        query = r"(\?transport=(udp|tcp))?" if info.field_name == "turn_url" else ""
        for url in urls:
            if not re.fullmatch(scheme + r":([\w.-]+|\[[0-9a-fA-F:.]+\])(:\d{1,5})?" + query, url):
                raise ValueError(f"must look like {example}")
        return ",".join(urls)

    @model_validator(mode="after")
    def _turn_login(self) -> "Settings":
        if self.turn_url and not (self.turn_username and self.turn_credential):
            raise ValueError("TURN_URL also needs TURN_USERNAME and TURN_CREDENTIAL")
        return self

    @field_validator("romm_url", "host_data_path", *(f"host_{c}_roms_path" for c in CONSOLES))
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @property
    def imported(self) -> dict[str, Import]:
        return self._imported

    @imported.setter
    def imported(self, value: dict[str, Import]) -> None:
        self._imported = value

    @property
    def consoles(self) -> list[Console]:
        """The built-in ones and those that an admin added."""
        return [*CONSOLES.values(), *(c for c in IMPORTABLE.values() if c.id in self._imported)]

    def reachable(self, console: Console) -> bool:
        """Whether there is anything in its ROM folder. Docker makes an empty one for a wrong path."""
        try:
            return any(self.roms_of(console).iterdir())
        except OSError:
            return False

    def platform_slugs(self, console: Console) -> set[str]:
        if console.id in IMPORTABLE:
            added = self._imported.get(console.id)
            return {added.platform.lower()} if added else set()
        slugs = getattr(self, f"romm_{console.id}_platform_slugs")
        return {s.strip().lower() for s in slugs.split(",") if s.strip()}

    def is_platform(self, console: Console, platform: dict) -> bool:
        """Whether this platform of RomM is the console. An added one is only the platform that was chosen."""
        folder, slug = (str(platform.get(key) or "").lower() for key in ("fs_slug", "slug"))
        names = {folder or slug} if console.id in IMPORTABLE else {folder, slug}
        return bool(names & self.platform_slugs(console))

    def roms_of(self, console: Console) -> Path:
        if console.id in IMPORTABLE:
            added = self._imported.get(console.id)
            return self.library_dir / added.folder if added else self.library_dir / ".not-added"
        # The DS came first, and a name cannot start with a digit.
        names = {"nds": "roms_dir", "3ds": "n3ds_roms_dir"}
        return getattr(self, names.get(console.id, f"{console.id}_roms_dir"))

    def host_roms_of(self, console: Console) -> str:
        return "" if console.id in IMPORTABLE else getattr(self, f"host_{console.id}_roms_path")

    def image_of(self, console: Console) -> str:
        return getattr(self, f"{console.emulator}_image")

    @property
    def images(self) -> list[str]:
        """Every emulator image, each once."""
        return list(dict.fromkeys(self.image_of(c) for c in CONSOLES.values() if c.emulator))

    def fits_browser(self, console: Console, size: int) -> bool:
        if console is WII:
            return False
        limit = {N3DS: self.offline_3ds_max_mb, PSX: self.offline_psx_max_mb}.get(console)
        return limit is None or size <= limit * 1024 * 1024

    @property
    def ice_servers(self) -> list[dict]:
        """For WebRTC. Empty turns it off."""
        if not self.turn_url:
            return []
        turn = {"urls": self.turn_url.split(","), "username": self.turn_username, "credential": self.turn_credential}
        return [*([{"urls": self.stun_url.split(",")}] if self.stun_url else []), turn]

    @property
    def romm_auth_roles(self) -> set[str]:
        return {s.strip().lower() for s in self.romm_auth_allowed_roles.split(",") if s.strip()}

    @property
    def users_dir(self) -> Path:
        return self.data_dir / "users"

    @property
    def bios_dir(self) -> Path:
        return self.data_dir / "bios"

    @property
    def cores_dir(self) -> Path:
        """Emulator cores and helpers, copied here because game containers can only mount folders of the host."""
        return self.data_dir / "cores"

    @property
    def covers_dir(self) -> Path:
        return self.data_dir / "cache" / "covers"


@lru_cache
def get_settings() -> Settings:
    return Settings()
