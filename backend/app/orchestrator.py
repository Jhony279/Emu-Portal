"""Everything that talks to Docker, always through docker-socket-proxy.

The methods block; callers run them in worker threads.
"""

import logging
import re
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import docker
from docker.errors import APIError, DockerException, ImageNotFound, NotFound
from docker.models.containers import Container
from requests.exceptions import RequestException

from .config import Settings
from .consoles import CONSOLES, NDS, PSX, Console, console_of
from .seeder import ICE_FILE, LaunchOptions, Seeder, disc_list

log = logging.getLogger("emu-portal.docker")

LABEL = "emu-portal."
PREFIX = "emu-portal-user-"
# Before SNES games were added.
OLD_LABEL = "ds-portal."
OLD_PREFIX = "ds-portal-user-"
OLD_CONTROL_DIR = ".ds-portal"
STREAM_PORT = 3000
SHARED_PLAYERS = 4  # on one console: the controllers Selkies offers
STOP_TIMEOUT = 15
SAVE_TIMEOUT = 13  # slightly longer than autostart.sh takes to give up on the emulator


class OrchestratorError(Exception):
    pass


@dataclass
class Managed:
    slug: str
    rom: str
    started_at: datetime
    running: bool
    host: str | None = None  # whose game this player joined, on consoles that connect as they start


def container_name(slug: str) -> str:
    return PREFIX + slug


def _explain(error: Exception) -> str:
    if isinstance(error, APIError):
        return str(error.explanation or error)
    return f"Cannot reach Docker: {type(error).__name__}"


class Orchestrator:
    def __init__(self, settings: Settings, seeder: Seeder):
        self.settings, self.seeder = settings, seeder
        self._client: docker.DockerClient | None = None
        self._port_lock = threading.Lock()

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            # The timeout has to outlast a graceful `docker stop`.
            self._client = docker.DockerClient(base_url=self.settings.docker_host, version="auto", timeout=60)
        return self._client

    def upstream(self, slug: str) -> str:
        """host:port of a user's stream, reachable only over the game network."""
        return f"{container_name(slug)}:{STREAM_PORT}"

    def ping(self) -> None:
        try:
            self.client.ping()
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e

    def check_host_paths(self) -> str | None:
        """Compare HOST_* settings with this container's real mounts.

        Game containers are siblings, so Docker resolves their mounts on the host. A wrong
        host path would silently create an empty folder and hide everyone's saves.
        """
        if not self.settings.host_nds_roms_path.startswith("/") or not self.settings.host_data_path.startswith("/"):
            return "HOST_DATA_PATH and HOST_NDS_ROMS_PATH must be absolute paths on the host"
        try:
            me = self.client.api.inspect_container(socket.gethostname())
        except NotFound:
            log.warning("not running in a container Docker knows; host paths are unverified")
            return None
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e
        mounts = {m["Destination"].rstrip("/"): m.get("Source", "").rstrip("/") for m in me.get("Mounts", [])}
        wanted = [("HOST_DATA_PATH", str(self.settings.data_dir), self.settings.host_data_path)]
        for console in CONSOLES.values():
            if console.emulator and (path := self.settings.host_roms_of(console)):
                wanted.append((f"HOST_{console.id.upper()}_ROMS_PATH", str(self.settings.roms_of(console)), path))
        for name, inside, expected in wanted:
            actual = mounts.get(inside)
            if actual is None:
                return f"Nothing is mounted at {inside} in the portal container"
            if actual != expected:
                return f"{name} is {expected}, but {inside} is really mounted from {actual}"
        return None

    def image_present(self, image: str) -> bool:
        try:
            self.client.images.get(image)
            return True
        except ImageNotFound:
            return False
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e

    def pull_image(self, image: str) -> None:
        client = docker.DockerClient(base_url=self.settings.docker_host, version="auto", timeout=900)
        try:
            client.images.pull(image)
        except (DockerException, RequestException) as e:
            raise OrchestratorError(f"Could not download {image}: {_explain(e)}") from e
        finally:
            client.close()

    def _get(self, slug: str) -> Container | None:
        try:
            container = self.client.containers.get(container_name(slug))
        except NotFound:
            return None
        if container.labels.get(LABEL + "managed") != "true":
            raise OrchestratorError(f"A container named {container.name} exists but Emu-Portal did not create it")
        return container

    def launch(
        self,
        slug: str,
        name: str,
        rom: str,
        started_at: datetime,
        options: LaunchOptions = LaunchOptions(),
        host: str | None = None,
        webrtc: bool = False,
    ) -> None:
        """`host` is the player whose game to join, on consoles that connect as they start."""
        s, console = self.settings, console_of(rom)
        target = f"/roms/{rom}"
        try:
            self.seeder.seed(slug, name, target, options, console)
            self.seeder.ice_servers(slug, console, s.ice_servers if webrtc else [])
        except OSError as e:
            raise OrchestratorError(f"Could not prepare the profile folder: {e.strerror} ({e.filename})") from e

        environment = {
            "PUID": str(s.puid),
            "PGID": str(s.pgid),
            "TZ": s.tz,
            "SUBFOLDER": f"/play/{slug}/",
            "TARGET_ROM": disc_list(target) if console is PSX else target,
            "TITLE": "Emu-Portal",
            # No terminal, sudo, file transfer or remote commands. A shell in here could
            # reach other players' streams over the game network, which carry no password.
            "HARDEN_DESKTOP": "true",
            "HARDEN_KEYBINDS": "true",
            # The game window always fills the stream: no title bar (see rc.xml), and nothing
            # can minimise it or make it smaller. Dialogs get a title bar without buttons.
            # melonDS's own full screen is not used, because it hides the menu LAN play needs.
            "SELKIES_WM_MAXIMIZE": "true|locked",
            "SELKIES_DESKTOP": "false|locked",
            "SELKIES_WM_BUTTONS": "none",
            "XDG_CONFIG_DIRS": "/emu-portal:/etc/xdg",
            "DISABLE_MOUSE_BUTTONS": "true",
            "START_DOCKER": "false",
            "NO_WEBCAM": "true",
            # For spectators. Selkies takes no input from them, and proxy.py decides who is one.
            "SELKIES_ENABLE_SHARED": "true",
            "SELKIES_ENABLE_COLLAB": "false",
            "SELKIES_UI_SIDEBAR_SHOW_SHARING": "false",
            # Off until the player turns it on; some DS games use the microphone.
            "SELKIES_MICROPHONE_ENABLED": "true",
        }
        if webrtc:
            # Can be switched back to WebSockets while it runs, see SessionManager.fall_back.
            environment |= {
                "SELKIES_MODE": "webrtc",
                "SELKIES_ENABLE_DUAL_MODE": "true",
                "SELKIES_RTC_CONFIG_JSON": f"/emu-portal/{ICE_FILE}",
                # Selkies comes with the login of a public TURN server. Never use that one.
                "SELKIES_TURN_HOST": "",
                "SELKIES_TURN_SHARED_SECRET": "",
            }
        else:
            environment |= {"SELKIES_MODE": "websockets", "SELKIES_ENABLE_DUAL_MODE": "false"}
        user_dir = f"{s.host_data_path}/users/{slug}"
        volumes = {
            f"{user_dir}/{console.profile}": {"bind": "/config", "mode": "rw"},
            f"{user_dir}/{console.rules}": {"bind": "/emu-portal", "mode": "ro"},
            s.host_roms_of(console): {"bind": "/roms", "mode": "ro"},
        }
        if console.emulator == "retroarch":
            environment |= {"CORE": console.core, "TOGETHER": console.together, "NETPLAY_NICK": name}
            if host:
                environment["NETPLAY_HOST"] = container_name(host)
        if console.together == "shared":
            # Friends open this stream as well. Selkies lets them send nothing but their
            # controller, and proxy.py lets them in only as the controller they were given.
            environment |= {f"SELKIES_ENABLE_PLAYER{n}": "true" for n in range(2, SHARED_PLAYERS + 1)}
        if console is NDS:
            environment["MELONDS_LAN_FIX"] = "true" if s.melonds_lan_fix else "false"
            environment["MELONDS_AUTO_LAN"] = "true" if s.melonds_auto_lan else "false"
        if console is not NDS or s.melonds_auto_lan:
            volumes[f"{s.host_data_path}/cores"] = {"bind": "/emu-portal-cores", "mode": "ro"}
        labels = {
            LABEL + "managed": "true",
            LABEL + "user": slug,
            LABEL + "game": rom,
            LABEL + "started_at": started_at.isoformat(),
        }
        if host:
            labels[LABEL + "host"] = host

        def run(port: int | None = None) -> None:
            direct, more = {}, {}
            if port:
                # Nothing but WebRTC answers there, and only to who has the signaling, through the portal.
                direct = {"SELKIES_WEBRTC_UDP_MUX_PORT": str(port), "SELKIES_WEBRTC_PUBLIC_IP": s.lan_address}
                more = {"ports": {f"{port}/udp": port}}
            self.client.containers.run(
                s.image_of(console),
                name=container_name(slug),
                detach=True,
                network=s.game_network,
                environment=environment | direct,
                labels=labels | ({LABEL + "port": str(port)} if port else {}),
                volumes=volumes,
                devices=["/dev/dri:/dev/dri"] if s.enable_igpu else [],
                shm_size="1g",
                mem_limit=s.container_memory_limit,
                **more,
            )

        try:
            if webrtc and s.lan_address:
                self._run_with_port(slug, run)
            else:
                run()
        except (DockerException, RequestException) as e:
            raise OrchestratorError(f"Could not start the game: {_explain(e)}") from e

    def _run_with_port(self, slug: str, run: Callable[..., None]) -> None:
        """Starts a game with a UDP port of its own, or without one if there is none."""
        s = self.settings
        with self._port_lock:
            containers = self.client.containers.list(all=True, filters={"label": LABEL + "managed=true"}, ignore_removed=True)
            used = {c.labels.get(LABEL + "port") for c in containers}
            for port in range(s.lan_udp_port, s.lan_udp_port + s.max_concurrent_containers):
                if str(port) in used:
                    continue
                try:
                    return run(port)
                except APIError as e:
                    # Another program has it. Docker has made the container by then.
                    if not re.search(r"already allocated|already in use|failed to bind|ports are not available", _explain(e)) or "container name" in _explain(e):
                        raise
                    log.warning("UDP port %d is not free: %s", port, _explain(e))
                    if container := self._get(slug):
                        container.remove(force=True)
        log.warning("%s: no free UDP port for the home network", slug)
        run()

    def is_running(self, slug: str) -> bool:
        try:
            container = self._get(slug)
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e
        return container is not None and container.status == "running"

    def teardown(self, slug: str) -> None:
        """Let the emulator write its saves, then stop and remove the container."""
        try:
            container = self._get(slug)
            if container is None:
                return
            if container.status == "running":
                console = console_of(container.labels.get(LABEL + "game", ""))
                self._quit(slug, self.seeder.control_dir(slug, console))
                container.stop(timeout=STOP_TIMEOUT)
            container.remove(force=True)
        except NotFound:
            pass
        except (DockerException, RequestException) as e:
            raise OrchestratorError(f"Could not stop the container: {_explain(e)}") from e

    def remove_old(self) -> None:
        """Save and remove games that were started before the portal got its new name."""
        try:
            for container in self.client.containers.list(
                all=True, filters={"label": OLD_LABEL + "managed=true"}, ignore_removed=True
            ):
                slug = container.labels.get(OLD_LABEL + "user", "")
                if not slug or container.name != OLD_PREFIX + slug:
                    continue
                if container.status == "running":
                    self._quit(slug, self.seeder.config_dir(slug) / OLD_CONTROL_DIR)
                    container.stop(timeout=STOP_TIMEOUT)
                container.remove(force=True)
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e

    def _quit(self, slug: str, control: Path) -> None:
        try:
            if not (control / "running").exists():
                return  # still booting, nothing to save
            (control / "stop").touch()
        except OSError as e:
            log.warning("%s: cannot ask the emulator to quit: %s", slug, e)
            return
        deadline = time.monotonic() + SAVE_TIMEOUT
        while time.monotonic() < deadline:
            if (control / "stopped").exists():
                return
            time.sleep(0.1)
        log.warning("%s: the emulator did not confirm a clean exit", slug)

    def managed(self) -> list[Managed]:
        try:
            containers = self.client.containers.list(
                all=True, filters={"label": LABEL + "managed=true"}, ignore_removed=True
            )
        except (DockerException, RequestException) as e:
            raise OrchestratorError(_explain(e)) from e
        result = []
        for c in containers:
            slug = c.labels.get(LABEL + "user", "")
            if c.name != container_name(slug):
                continue
            try:
                started = datetime.fromisoformat(c.labels.get(LABEL + "started_at", ""))
            except ValueError:
                started = datetime.now(timezone.utc)
            rom, host = c.labels.get(LABEL + "game", ""), c.labels.get(LABEL + "host")
            result.append(Managed(slug, rom, started, c.status == "running", host))
        return result

    def stats(self, slug: str) -> dict | None:
        try:
            container = self._get(slug)
            if container is None or container.status != "running":
                return None
            raw = container.stats(stream=False)
        except (DockerException, RequestException):
            return None
        cpu, before = raw.get("cpu_stats", {}), raw.get("precpu_stats", {})
        used = cpu.get("cpu_usage", {}).get("total_usage", 0) - before.get("cpu_usage", {}).get("total_usage", 0)
        total = cpu.get("system_cpu_usage", 0) - before.get("system_cpu_usage", 0)
        memory = raw.get("memory_stats", {})
        cache = memory.get("stats", {}).get("inactive_file", 0)
        return {
            "cpu_percent": round(used / total * cpu.get("online_cpus", 1) * 100, 1) if total > 0 and used > 0 else 0.0,
            "memory_bytes": max(0, memory.get("usage", 0) - cache),
            "memory_limit": memory.get("limit", 0),
        }
