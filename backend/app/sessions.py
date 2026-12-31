"""Who is playing what, and the rules around starting and stopping."""

import asyncio
import logging
import secrets
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TypeVar

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from . import controllers, discs, lan
from .catalog import UNKNOWN
from .config import Settings
from .consoles import PSX, Console, console_of
from .db import Database
from .events import EventHub
from .library import lookup, rom_file, save_name, title_of
from .models import Game, Meta, Play, User, utcnow
from .orchestrator import SHARED_PLAYERS, Orchestrator, OrchestratorError
from .savefile import SaveError
from .seeder import LaunchOptions
from .slots import NoSuchSave, Slots

log = logging.getLogger("emu-portal.sessions")
T = TypeVar("T")

# How long to start someone's games with WebSockets after WebRTC did not get through to them.
WITHOUT_WEBRTC = 3600
MAX_SPECTATORS = 8  # of one player: each gets a stream of their own from the server
IDLE = "idle_minutes"  # in the meta table


class PlayError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


@dataclass(eq=False)
class Stream:
    """One open WebSocket between a browser and a game container."""

    token_hash: str
    slot: int = 1  # as it was opened with, see PlaySession
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    code: int = 1008  # what the browser is told then


@dataclass(eq=False)
class PlaySession:
    slug: str  # the user's storage_slug
    username: str  # for display
    rom: str
    game_id: int | None
    game_name: str
    started_at: datetime
    status: str = "starting"  # starting | running | stopping
    detail: str = ""
    streams: set[Stream] = field(default_factory=set)
    # Players: their last input, as their page tells. Spectators: when they closed the page.
    last_active: float = field(default_factory=time.monotonic)
    warned: bool = False  # this game is about to close
    options: LaunchOptions = LaunchOptions()
    user_id: int | None = None
    title: str = ""  # shared by all versions of the game
    # Players who joined each other. On the DS and 3DS, lan.py connects the consoles of a party.
    party: str = field(default_factory=lambda: secrets.token_hex(8))
    party_since: datetime = field(default_factory=utcnow)
    # On the other consoles: the player whose game this one joined, or None for a player's own game.
    host: str | None = None
    slot: int = 1  # the controller, when friends share the host's console. 0 for spectators.
    # Only watches the stream of `host`, who can be any player. Everyone else is a player.
    spectator: bool = False
    wants: str | None = None  # the player whose controller this spectator asks for
    # How the player's own container streams: websockets, through the portal, or webrtc, see rtc.py.
    transport: str = "websockets"
    relay: bool = False  # this player wants their stream to take the TURN server, see proxy.py
    disc: int = 1  # the one that is in, on the PlayStation
    # The player's save that this game uses, an id in slots.py. Until the launch, the one they asked for.
    save: str | None = None
    # DS and 3DS only: None when alone, connecting, connected, or manual if the player has to use the emulator's menu.
    link: str | None = None
    link_since: float = field(default_factory=time.monotonic)  # when the last instruction was given
    link_attempts: int = 0

    @property
    def console(self) -> Console:
        return console_of(self.rom)

    @property
    def shares(self) -> bool:
        """Is on someone else's console, without a container of their own."""
        return self.host is not None and (self.spectator or self.console.together == "shared")

    @property
    def keeps_save(self) -> bool:
        """Whether this game writes to a save of the player, and not only to the host's."""
        return not self.spectator and (self.host is None or self.console.together in ("lan", "link"))

    @property
    def stream_slug(self) -> str:
        """Whose container this player sees."""
        return self.host if self.shares else self.slug

    @property
    def idle_seconds(self) -> float:
        # Those who only watch have nothing to press.
        return 0.0 if self.spectator and self.streams else time.monotonic() - self.last_active


class SessionManager:
    def __init__(self, settings: Settings, db: Database, orchestrator: Orchestrator, hub: EventHub):
        self.settings, self.db, self.docker, self.hub = settings, db, orchestrator, hub
        self.sessions: dict[str, PlaySession] = {}
        self.errors: dict[str, str] = {}
        self.blocked: str | None = "Emu-Portal is still connecting to Docker"
        self.reconciled = False  # until then a game may be running that we do not know of
        self.pulling = False
        self.idle_minutes = settings.idle_timeout_minutes  # or what an admin chose since
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._slot_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._switch_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._unreachable: dict[str, float] = {}  # by player, when WebRTC failed
        self._pull_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._http = httpx.AsyncClient(timeout=3, trust_env=False)
        # RommSaves.sync and .soon, for players who turned that on.
        self.sync_saves: Callable[..., Awaitable[str | None]] | None = None
        self.sync_soon: Callable[[str, str], None] | None = None

    async def close(self) -> None:
        # Game containers keep running through a portal restart and are adopted again.
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._http.aclose()

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # --- startup -----------------------------------------------------------------------

    async def startup(self) -> None:
        """Wait for Docker, adopt what survived a restart, then allow launches."""
        while True:
            try:
                await asyncio.to_thread(self.docker.ping)
                problem = await asyncio.to_thread(self.docker.check_host_paths)
                await asyncio.to_thread(self.docker.remove_old)
                await self.reconcile()
                break
            except OrchestratorError as e:
                self.blocked = str(e)
                log.warning("Docker is not ready: %s", e)
            except Exception:
                log.exception("startup check failed")
            await asyncio.sleep(5)
        self.blocked = problem
        if problem:
            log.error("launches are disabled: %s", problem)
        self.hub.notify()
        for image in self.settings.images:
            try:
                await self.pull(image)
            except OrchestratorError as e:
                log.warning("%s", e)

    def _options(self, rel_path: str) -> LaunchOptions:
        """As far as they are still needed once the game runs."""
        rom = rom_file(self.settings, rel_path)
        try:
            info = lookup(rom) if rom else UNKNOWN
        except OSError:
            info = UNKNOWN
        return LaunchOptions(players=info.players, discs=info.discs, remote=next(iter(info.controls), None))

    def _disc_in(self, slug: str, console: Console) -> int:
        text = lan.read(self.docker.seeder.control_dir(slug, console), controllers.DISC)
        return int(text) if text.isdigit() else 1

    async def reconcile(self) -> None:
        async with self.db.session() as db:
            users = {u.storage_slug: u.username for u in await db.scalars(select(User).where(User.disabled.is_(False)))}
            games = {g.rel_path: g for g in await db.scalars(select(Game)) if g.rel_path}
        for found in await asyncio.to_thread(self.docker.managed):
            if found.slug in self.sessions:
                continue
            if found.running and found.slug in users:
                game = games.get(found.rom)
                self.sessions[found.slug] = PlaySession(
                    slug=found.slug,
                    username=users[found.slug],
                    rom=found.rom,
                    game_id=game.id if game else None,
                    game_name=game.name if game else found.rom,
                    started_at=found.started_at,
                    status="running",
                    title=await asyncio.to_thread(title_of, self.settings, found.rom),
                    host=found.host,
                    options=await asyncio.to_thread(self._options, found.rom),
                    disc=await asyncio.to_thread(self._disc_in, found.slug, console_of(found.rom)),
                )
                await self._adopt_save(self.sessions[found.slug])
                await self._ask_transport(self.sessions[found.slug])
                log.info("adopted the running session of %s", found.slug)
            else:
                log.info("removing the leftover container of %s", found.slug)
                await asyncio.to_thread(self.docker.teardown, found.slug)
        for session in self.sessions.values():
            host = self.sessions.get(session.host or "")
            # A host who started later has begun a new game since.
            if host and host.host is None and host.title == session.title and host.started_at <= session.started_at:
                session.party = host.party
            if session.console.together == "lan":
                # Still connected to a friend: keep it that way.
                control = self.docker.seeder.control_dir(session.slug, session.console)
                friend = await asyncio.to_thread(lan.joined_slug, control)
                if friend:
                    self._join(session, friend)
        self._plug()  # friends without a console of their own have to join again
        self.reconciled = True
        self.hub.notify()

    async def pull(self, image: str) -> None:
        async with self._pull_lock:
            self.pulling = True
            try:
                await asyncio.to_thread(self.docker.pull_image, image)
                log.info("%s is up to date", image)
            finally:
                self.pulling = False

    # --- play and stop -----------------------------------------------------------------

    def play(
        self,
        user: User,
        game: Game,
        options: LaunchOptions = LaunchOptions(),
        join: str | None = None,
        save: str | None = None,
        relay: bool = False,
    ) -> PlaySession:
        """Start a game, replacing whatever the user has running.

        `join` is a player whose party to join, if they play the same game. `save` is one of the
        player's saves for it, or slots.NEW. Without it, the one used last.

        There is no await between the capacity check and the reservation, so two
        simultaneous requests cannot both take the last slot.
        """
        slug = user.storage_slug
        if self.blocked:
            raise PlayError(self.blocked, 503)
        if game.status == "archived":
            raise PlayError("This ROM is still in an archive. Extract it and sync the library.")
        if rom_file(self.settings, game.rel_path) is None:
            raise PlayError("The ROM file is no longer in the library folder.", 404)
        console, title = console_of(game.rel_path), title_of(self.settings, game.rel_path)
        if console.emulator is None:
            raise PlayError(f"{console.name} games can only be played offline.")
        if not self.settings.host_roms_of(console):
            raise PlayError(f"Set HOST_{console.id.upper()}_ROMS_PATH to play {console.name} games on the server.", 503)
        lan_console = console.together == "lan"
        host = self._host_for(slug, title, join, options.players) if join and not lan_console else None

        current = self.sessions.get(slug)
        same_save = save is None or (current is not None and save == current.save)
        if current and current.rom == game.rel_path and current.status != "stopping" and same_save and not current.spectator:
            if lan_console:
                if join:
                    self._join(current, join)
                self._route(current, relay)
                return current
            if self._host_of(current) is host and (host or current.host is None):
                self._route(current, relay)
                return current
        if host is None or console.together != "shared":
            self._check_slot(slug)

        session = PlaySession(slug, user.username, game.rel_path, game.id, game.name, utcnow(), options=options, user_id=user.id)
        session.title, session.save, session.relay = title, save, relay
        if host:
            self._attach(session, host)
        elif join:
            self._join(session, join)
        self._begin(session)
        return session

    def _begin(self, session: PlaySession) -> None:
        current = self.sessions.get(session.slug)
        self.sessions[session.slug] = session
        self.errors.pop(session.slug, None)
        if current:
            self._cut(current)
            self._end_guests(current)
        self._plug()
        self.hub.notify()
        self._spawn(self._launch(session, current))

    def _plug(self) -> None:
        """Give every running console the controllers of the friends who are there now."""
        for s in self.sessions.values():
            if s.console.together not in ("netplay", "shared") or s.shares or s.status == "stopping":
                continue
            guests = self._guests(s)
            devices = controllers.ports(
                s.console, {g.slot for g in guests}, bool(guests) or self._host_of(s) is not None, s.options.players
            )
            # Before the console's folder is there, _launch does it.
            try:
                controllers.plug(self.docker.seeder.control_dir(s.slug, s.console), devices)
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning("%s: cannot plug in controllers: %s", s.slug, e)

    def reset_console(self, slug: str) -> None:
        """The reset button, for games that only look for controllers when they start."""
        session = self.sessions.get(slug)
        if session is None or session.status != "running" or session.console.together != "shared" or session.host:
            raise PlayError("You have no console running that friends play on.")
        devices = controllers.ports(session.console, {g.slot for g in self._guests(session)}, False, None)
        try:
            controllers.plug(self.docker.seeder.control_dir(slug, session.console), devices, reset=True)
        except OSError as e:
            raise PlayError(f"The console could not be reset: {e.strerror}", 500) from e

    def change_disc(self, slug: str, disc: int) -> None:
        """For PlayStation games with several. The core swaps it, see controllers/playstation.c."""
        session = self.sessions.get(slug)
        if session is None or session.status != "running" or session.shares or disc > session.options.discs:
            raise PlayError("You have no game running that has this disc.")
        try:
            lan.write(self.docker.seeder.control_dir(slug, session.console), str(disc), controllers.DISC)
        except OSError as e:
            raise PlayError(f"The disc could not be changed: {e.strerror}", 500) from e
        session.disc = disc
        self.hub.notify()

    def _attach(self, session: PlaySession, host: PlaySession) -> None:
        session.host, session.party = host.slug, host.party
        if session.shares:
            session.slot = self.free_slot(host, session.slug)

    def seats(self, host: PlaySession) -> int:
        """How many can play on this shared console, with the host."""
        return min(max(host.options.players or SHARED_PLAYERS, 2), SHARED_PLAYERS)

    def free_slot(self, host: PlaySession, slug: str = "") -> int | None:
        """The next controller nobody but `slug` holds."""
        held = {s.slot for s in self._guests(host) if s.slug != slug}
        return next((n for n in range(2, self.seats(host) + 1) if n not in held), None)

    def _guests(self, host: PlaySession) -> list[PlaySession]:
        """Everyone who joined this player's game to play."""
        return [s for s in self._visitors(host) if not s.spectator]

    def _visitors(self, host: PlaySession) -> list[PlaySession]:
        """The same with spectators."""
        return [s for s in self.sessions.values() if s.host == host.slug and s.party == host.party and s is not host]

    def wanted(self, session: PlaySession) -> str | None:
        """The player this spectator asks for their controller, as long as that player has one."""
        other = self.sessions.get(session.wants or "")
        host = self._host_of(session)
        return other.slug if session.spectator and host and other in self._guests(host) and other.shares else None

    def _end_guests(self, host: PlaySession) -> None:
        """The console is gone, and with it the game of everyone who played on it."""
        for guest in self._visitors(host):
            if guest.shares:
                self._cut(guest)
                guest.status = "stopping"
                del self.sessions[guest.slug]
                self.errors[guest.slug] = f"{host.username} has ended the game."

    def _host_of(self, session: PlaySession) -> PlaySession | None:
        """Whose game this player is connected to, while that game goes on."""
        host = self.sessions.get(session.host or "")
        # A new game of the host has a new party.
        return host if host and host.party == session.party and host.status != "stopping" else None

    def _host_for(self, slug: str, title: str, join: str, players: int | None) -> PlaySession:
        """The player to connect to in order to play with `join`."""
        other = self.sessions.get(join)
        if other is None or other.slug == slug or other.status == "stopping" or other.title != title:
            raise PlayError("That player is no longer in this game.")
        host = other if other.host is None else self._host_of(other)
        if host is None:
            raise PlayError(f"The host of {other.username}'s game has left.")
        if host.slug == slug:
            raise PlayError(f"{other.username} is already in your game.")
        others = sum(s.slug != slug for s in self._guests(host))
        limit = self.seats(host) if host.console.together == "shared" else max(players or 2, 2)
        if others + 1 >= limit:
            raise PlayError(f"{host.username}'s game is full.")
        return host

    def _check_slot(self, slug: str) -> None:
        taken = sum(s.slug != slug and not s.shares for s in self.sessions.values())
        if taken >= self.settings.max_concurrent_containers:
            raise PlayError(f"All {self.settings.max_concurrent_containers} player slots are in use. Try again later.")

    def _live(self, session: PlaySession) -> bool:
        return self.sessions.get(session.slug) is session and session.status != "stopping"

    def _sync_after(self, session: PlaySession) -> None:
        """The game has closed its save."""
        if self.sync_saves and session.keeps_save:
            self._spawn(self.sync_saves(session.slug, session.rom))

    async def _launch(self, session: PlaySession, before: PlaySession | None = None) -> None:
        slug = session.slug
        async with self._locks[slug]:
            if not self._live(session):
                return
            try:
                self._detail(session, "Saving your previous game")
                await asyncio.to_thread(self.docker.teardown, slug)
                if before and (before.rom != session.rom or not session.keeps_save):
                    self._sync_after(before)
                if session.shares:
                    await self._wait_for_host(session)
                    return
                image = self.settings.image_of(session.console)
                if not await asyncio.to_thread(self.docker.image_present, image):
                    self._detail(session, "Downloading the emulator. This only happens once.")
                    async with self._pull_lock:
                        pass  # the startup pull may be the one fetching it
                    if not await asyncio.to_thread(self.docker.image_present, image):
                        await self.pull(image)
                if not self._live(session):
                    return
                self._detail(session, "Starting the console")
                session.started_at = utcnow()
                await self._choose_save(session)
                await asyncio.to_thread(
                    self.docker.launch,
                    slug,
                    session.username,
                    session.rom,
                    session.started_at,
                    session.options,
                    session.host,
                    self._try_webrtc(session),
                )
                self._plug()  # friends can have joined in the meantime
                await self._wait_ready(session)
                await self._ask_transport(session)
                await self._started(session)
            except Exception as e:
                if isinstance(e, (OrchestratorError, SaveError, NoSuchSave)):
                    log.error("launch for %s failed: %s", slug, e)
                    message = str(e)
                else:
                    log.exception("launch for %s failed", slug)
                    message = "Something went wrong while starting the game."
                try:
                    await asyncio.to_thread(self.docker.teardown, slug)
                except OrchestratorError as cleanup:
                    log.error("cleanup for %s failed: %s", slug, cleanup)
                if self.sessions.get(slug) is session:
                    del self.sessions[slug]
                    self.errors[slug] = message
                    self._end_guests(session)
                    self._plug()
            finally:
                self.hub.notify()

    async def _slots(self, slug: str, rom: str) -> Slots | None:
        """None for a game that does not tell where it keeps its save."""
        name = await asyncio.to_thread(save_name, self.settings, rom)
        return self.docker.seeder.slots(slug, name, console_of(rom)) if name else None

    async def with_slots(self, slug: str, rom: str, action: Callable[[Slots], T]) -> T:
        """Runs `action` on a player's saves for a game. Raises NoSuchSave if it cannot have any."""
        slots = await self._slots(slug, rom)
        if slots is None:
            raise NoSuchSave()
        async with self._slot_locks[slug]:
            return await asyncio.to_thread(action, slots)

    async def _choose_save(self, session: PlaySession) -> None:
        """Puts the player's choice where the emulator looks. Only while none of their games run."""
        if not session.keeps_save:
            session.save = None
            return
        if self.sync_saves:
            self._detail(session, "Checking your saves")
            await self.sync_saves(session.slug, session.rom, True)
            self._detail(session, "Starting the console")
        try:
            wanted = session.save
            session.save = await self.with_slots(session.slug, session.rom, lambda s: s.select(wanted))
        except NoSuchSave:
            if session.save is not None:
                raise
        except OSError as e:
            raise OrchestratorError(f"Your saves could not be read: {e.strerror}") from e

    async def _adopt_save(self, session: PlaySession) -> None:
        if session.keeps_save:
            try:
                session.save = await self.with_slots(session.slug, session.rom, lambda s: s.active())
            except (NoSuchSave, OSError):
                pass  # only the picture is missing then

    async def _started(self, session: PlaySession) -> None:
        if self._live(session):
            session.status, session.detail = "running", ""
            session.last_active = time.monotonic()
            log.info("%s is playing %s", session.slug, session.game_name)
            if not session.spectator:
                await self._remember(session.user_id, session.rom)

    async def _wait_for_host(self, session: PlaySession) -> None:
        """A friend can join while the host's console is still starting."""
        self._detail(session, "Connecting to the console")
        while self._live(session):
            host = self._host_of(session)
            if host is None:
                raise OrchestratorError("The host has left.")
            if host.status == "running":
                return await self._started(session)
            await asyncio.sleep(0.2)

    async def _remember(self, user_id: int | None, rom: str) -> None:
        """Count a started game. Never gets in the way of playing it."""
        if user_id is None:
            return
        try:
            async with self.db.session() as db:
                play = await db.get(Play, (user_id, rom))
                if play is None:
                    play = Play(user_id=user_id, rel_path=rom, count=0)
                    db.add(play)
                play.count += 1
                play.last_played = utcnow()
                await db.commit()
            self.hub.library += 1
        except SQLAlchemyError:
            log.exception("could not record that user %s played %s", user_id, rom)

    def _detail(self, session: PlaySession, text: str) -> None:
        session.detail = text
        self.hub.notify()

    async def _wait_ready(self, session: PlaySession) -> None:
        url = f"http://{self.docker.upstream(session.slug)}/play/{session.slug}/api/health"
        deadline = time.monotonic() + self.settings.start_timeout_seconds
        while self._live(session):
            try:
                if (await self._http.get(url)).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            if not await asyncio.to_thread(self.docker.is_running, session.slug):
                raise OrchestratorError("The game container stopped while it was starting.")
            if time.monotonic() > deadline:
                raise OrchestratorError("The game took too long to start.")
            await asyncio.sleep(0.5)

    # --- transport ---------------------------------------------------------------------

    def _try_webrtc(self, session: PlaySession) -> bool:
        failed = self._unreachable.get(session.slug)
        # Someone who asks for the relay wants it tried again.
        again = failed is None or session.relay or time.monotonic() - failed > WITHOUT_WEBRTC
        return bool(self.settings.ice_servers) and again

    def _route(self, session: PlaySession, relay: bool) -> None:
        """Changes the way of a stream that is there already. The player's page opens it again."""
        if session.relay != relay:
            session.relay = relay
            self.hub.notify()

    def _api(self, session: PlaySession, path: str) -> str:
        return f"http://{self.docker.upstream(session.slug)}/play/{session.slug}/api/{path}"

    async def _ask_transport(self, session: PlaySession) -> None:
        """What the container uses. After a restart of the portal, that need not be what it was started with."""
        try:
            mode = (await self._http.get(self._api(session, "status"))).json()["current_mode"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            mode = None
        session.transport = "webrtc" if mode == "webrtc" else "websockets"

    async def fall_back(self, slug: str) -> None:
        """WebRTC does not get through to this person, not even with the TURN server.

        Selkies has one transport for everyone, so all who see this console change to WebSockets.
        """
        session = self.sessions.get(slug)
        owner = self._host_of(session) if session and session.shares else session
        if owner is None or owner.status != "running":
            raise PlayError("You have no game running.")
        async with self._switch_locks[owner.slug]:
            if owner.transport != "webrtc" or not self._live(owner):
                return  # someone else on this console was first
            self._unreachable[slug] = time.monotonic()
            try:
                response = await self._http.post(self._api(owner, "switch"), json={"mode": "websockets"}, timeout=20)
                response.raise_for_status()
            except httpx.HTTPError as e:
                log.warning("%s: cannot switch the stream to WebSockets: %s", owner.slug, type(e).__name__)
                raise PlayError("The stream could not be switched.", 502) from e
            owner.transport = "websockets"
        log.info("%s: WebRTC does not reach %s, using WebSockets", owner.slug, slug)
        self.hub.notify()

    async def stop(self, slug: str) -> None:
        session = self.sessions.get(slug)
        if session:
            session.status, session.detail = "stopping", "Saving your game"
            self.hub.notify()
        async with self._locks[slug]:
            if self.sessions.get(slug) is not session:
                return  # a newer launch took over and does its own cleanup
            try:
                await asyncio.to_thread(self.docker.teardown, slug)
            except OrchestratorError:
                if session:
                    session.status, session.detail = "running", ""
                self.hub.notify()
                raise
            if session:
                self._cut(session)
                self.sessions.pop(slug, None)
                self._end_guests(session)
                self._plug()
                self._sync_after(session)
        self.hub.library += 1  # there can be a new save
        self.hub.notify()

    def _join(self, session: PlaySession, slug: str) -> bool:
        other = self.sessions.get(slug)
        if other is None or other is session or other.status == "stopping" or other.title != session.title:
            return False
        if other.party != session.party:
            self._move(session, other.party)
        return True

    def _move(self, session: PlaySession, party: str) -> None:
        """To another party, on the DS and 3DS. Those who watch this player go with them."""
        for s in self._visitors(session):
            if s.spectator:
                s.party = party
        session.party, session.party_since = party, utcnow()
        self.hub.notify()

    def watch(self, user: User, player: str, relay: bool = False) -> None:
        """See a player's game without playing. Ends this user's own, as every new game does."""
        slug = user.storage_slug
        other = self.sessions.get(player)
        if other and other.shares:
            other = self._host_of(other)  # the console they are on
        if other is None or other.status == "stopping" or other.console.together is None:
            raise PlayError("That player is no longer in a game you can watch.")
        if other.slug == slug:
            raise PlayError("That player is in your own game.")
        current = self.sessions.get(slug)
        if current and current.status != "stopping" and current.shares and self._host_of(current) is other:
            if not current.spectator:
                raise PlayError("You are playing in this game. Give up your controller to watch.")
            self._route(current, relay)
            return
        if len(self._visitors(other)) - len(self._guests(other)) >= MAX_SPECTATORS:
            raise PlayError(f"{MAX_SPECTATORS} people are watching {other.username} already.")
        self._begin(
            PlaySession(
                slug, user.username, other.rom, other.game_id, other.game_name, utcnow(),
                options=other.options, user_id=user.id, title=other.title,
                party=other.party, host=other.slug, slot=0, spectator=True, relay=relay,
            )
        )  # fmt: skip

    def change_party(self, slug: str, join: str | None) -> None:
        """Move a player to another player's party, or to one of their own.

        Only DS and 3DS consoles connect while they run. On the others, the player's game starts again.
        """
        session = self.sessions.get(slug)
        if session is None or session.status == "stopping":
            raise PlayError("You have no game running.")
        if session.spectator:
            raise PlayError("You are watching. Stop watching first.")
        if session.console.together != "lan":
            host = self._host_for(slug, session.title, join, session.options.players) if join else None
            if host is self._host_of(session) and (host or session.host is None):
                return
            again = PlaySession(
                slug, session.username, session.rom, session.game_id, session.game_name, utcnow(),
                options=session.options, title=session.title, relay=session.relay,
            )  # fmt: skip
            if host:
                self._attach(again, host)
            elif session.shares:
                self._check_slot(slug)
            self._begin(again)
            return
        if join is None:
            self._move(session, secrets.token_hex(8))
        elif not self._join(session, join):
            raise PlayError("That player is no longer in this game.")

    async def play_offline(
        self, user: User, game: Game, stop: bool, wanted: str | None = None
    ) -> tuple[bytes | None, str]:
        """Get ready for a game that runs in the player's browser. Returns its save and the id of that.

        The player's container is stopped first: it would write to the same saves.
        """
        slug = user.storage_slug
        if not self.reconciled:
            raise PlayError("Emu-Portal is still connecting to Docker. Try again in a moment.", 503)
        rom = rom_file(self.settings, game.rel_path)
        if rom is None:
            raise PlayError("The ROM file is no longer in the library folder.", 404)
        console = console_of(game.rel_path)
        size = await asyncio.to_thread(discs.size, rom) if console is PSX else rom.stat().st_size
        if not self.settings.fits_browser(console, size):
            raise PlayError("This game is too large to run in a browser. Choose Internet play.", 413)
        if current := self.sessions.get(slug):
            if not stop and current.status != "stopping" and not current.spectator:
                raise PlayError(f"{current.game_name} is still running on the server.")
            await self.stop(slug)
        async with self._locks[slug]:
            if slug in self.sessions:
                raise PlayError("Another game was started in the meantime.")

            def choose(slots: Slots) -> tuple[bytes | None, str]:
                chosen = slots.select(wanted)
                return slots.read(chosen), chosen

            if self.sync_saves:
                await self.sync_saves(slug, game.rel_path, True)
            try:
                save, chosen = await self.with_slots(slug, game.rel_path, choose)
            except NoSuchSave:
                if wanted is not None:
                    raise
                save, chosen = None, ""
        await self._remember(user.id, game.rel_path)
        self.hub.notify()
        log.info("%s is playing %s offline", slug, game.name)
        return save, chosen

    def check_save(self, slug: str, rom: str, slot: str) -> None:
        """Raises PlayError while a game on the server uses this save."""
        current = self.sessions.get(slug)
        if current and current.rom == rom and current.keeps_save and current.save in (None, slot):
            raise PlayError("Stop this game first. It is using this save.")

    async def replace_save(
        self, slug: str, rom: str, data: bytes, base: str | None = None, backup_old: bool = True, slot: str | None = None
    ) -> str | None:
        """Put an uploaded save in place. Returns the name of the old save's backup, if any.

        With `base`, only over the save of that version. `slot` is the save to replace, or None for
        the active one.
        """
        if not self.reconciled:
            raise PlayError("Emu-Portal is still connecting to Docker. Try again in a moment.", 503)
        lock = self._locks[slug]
        current = self.sessions.get(slug)
        if current and current.rom == rom and (slot is None or current.save in (None, slot)):
            raise PlayError("Stop this game first. It would write its own save over yours.")
        if lock.locked():
            raise PlayError("Your game is starting or stopping. Try again in a moment.")
        async with lock:
            kept = await self.with_slots(slug, rom, lambda s: s.write(slot, data, base, backup_old))
        if self.sync_soon:
            self.sync_soon(slug, rom)
        return kept

    def rename(self, slug: str, username: str) -> None:
        if (session := self.sessions.get(slug)) and session.username != username:
            session.username = username
            self.hub.notify()

    # --- streams -----------------------------------------------------------------------

    def open_stream(self, slug: str, token_hash: str) -> tuple[PlaySession, Stream] | None:
        session = self.sessions.get(slug)
        if session is None or session.status != "running":
            return None
        stream = Stream(token_hash, session.slot)
        session.streams.add(stream)
        self.hub.notify()
        return session, stream

    def close_stream(self, session: PlaySession, stream: Stream) -> None:
        session.streams.discard(stream)
        if session.spectator:
            session.last_active = time.monotonic()
        self.hub.notify()

    def _cut(self, session: PlaySession, token_hash: str | None = None, code: int = 1008) -> None:
        for stream in session.streams:
            if token_hash is None or stream.token_hash == token_hash:
                stream.code = code
                stream.closed.set()

    def cut_streams(self, slug: str, token_hash: str | None = None) -> None:
        """End live streams after a logout, password reset or disabled account."""
        if session := self.sessions.get(slug):
            self._cut(session, token_hash)

    # --- inactive players --------------------------------------------------------------

    async def load_idle(self) -> None:
        async with self.db.session() as db:
            if meta := await db.get(Meta, IDLE):
                self.idle_minutes = float(meta.value)

    async def set_idle(self, minutes: int) -> None:
        async with self.db.session() as db:
            await db.merge(Meta(key=IDLE, value=str(minutes)))
            await db.commit()
        self.idle_minutes = float(minutes)
        # With less time than before, nobody is closed without the warning.
        latest = time.monotonic() - minutes * 60 + self._warning
        for session in self.sessions.values():
            session.last_active = max(session.last_active, latest)
        self.hub.notify()

    @property
    def _warning(self) -> float:
        """How many seconds before the end players are asked whether they are still there."""
        return min(120.0, self.idle_minutes * 30)

    def active(self, slug: str) -> None:
        """This player has just pressed something."""
        if session := self.sessions.get(slug):
            session.last_active = time.monotonic()
            self._warn()

    def _closes_in(self, session: PlaySession) -> float:
        # Friends who play on this console keep it running.
        idle = min(s.idle_seconds for s in (session, *(g for g in self._guests(session) if g.shares)))
        return self.idle_minutes * 60 - idle

    def _warn(self) -> None:
        changed = False
        for session in self.sessions.values():
            warned = session.status == "running" and self._closes_in(session) <= self._warning
            changed |= warned != session.warned
            session.warned = warned
        if changed:
            self.hub.notify()

    async def close_inactive(self) -> None:
        """Save and end the games of players who are away, so that others can have their place."""
        self._warn()
        for session in list(self.sessions.values()):
            if self._live(session) and session.status == "running" and self._closes_in(session) < 0:
                log.info("stopping %s after %g minutes without input", session.slug, self.idle_minutes)
                await self.stop(session.slug)
                if session.slug not in self.sessions:
                    what = "Your game was closed" if session.keeps_save else "You left the game"
                    self.errors[session.slug] = f"{what} because you were inactive for {self.idle_minutes:g} minutes."
                    self.hub.notify()

    # --- housekeeping ------------------------------------------------------------------

    async def reap(self) -> None:
        """Clear up containers that died or lost their session."""
        containers = {m.slug: m for m in await asyncio.to_thread(self.docker.managed)}
        for session in list(self.sessions.values()):
            found = containers.get(session.slug)
            if session.shares:
                continue
            if session.status == "running" and self._live(session) and not (found and found.running):
                # The listing may predate a launch that has only just finished.
                if await asyncio.to_thread(self.docker.is_running, session.slug):
                    continue
                log.warning("the container of %s is gone", session.slug)
                await self.stop(session.slug)
                self.errors[session.slug] = "Your game stopped unexpectedly."
        for slug in containers:
            async with self._locks[slug]:
                if slug not in self.sessions:
                    log.info("removing the leftover container of %s", slug)
                    await asyncio.to_thread(self.docker.teardown, slug)
        self.hub.notify()

    # --- views -------------------------------------------------------------------------

    def party_hosts(self) -> dict[str, str]:
        """On the DS and 3DS, the player who has been in each party the longest opens its LAN game."""
        hosts: dict[str, str] = {}
        for s in sorted(self.sessions.values(), key=lambda s: (s.party_since, s.started_at)):
            if s.status == "running" and not s.spectator:
                hosts.setdefault(s.party, s.slug)
        return hosts

    def renumber(self, ids: dict[str, int]) -> None:
        """After a library sync, which can give a running game another id."""
        for s in self.sessions.values():
            s.game_id = ids.get(s.rom, s.game_id)

    def snapshot(self, slug: str) -> dict:
        ordered = sorted(self.sessions.values(), key=lambda s: s.started_at)
        hosts = self.party_hosts()

        def view(s: PlaySession) -> dict:
            return {
                "slug": s.slug,
                "username": s.username,
                "game_id": s.game_id,
                "game_name": s.game_name,
                "started_at": s.started_at.isoformat(),
                "status": s.status,
                "detail": s.detail if s.slug == slug else "",
                "platform": s.console.id,
                "is_host": hosts.get(s.party) == s.slug if s.console.together == "lan" else s.host is None,
                # This player joined someone else's game as it started, even if that one has left since.
                "guest": s.host is not None,
                "host_left": s.host is not None and self._host_of(s) is None,
                "title": s.title,
                "party": s.party,
                "link": s.link,
                "slot": s.slot,
                "spectator": s.spectator,
                "host": s.host,
                "wants": self.wanted(s),
                "seats": self.seats(s) if s.console.together == "shared" and s.host is None else None,
                "connected": bool(s.streams),
                "transport": (self._host_of(s) or s).transport if s.shares else s.transport,
                "disc": s.disc,
                "discs": s.options.discs,
                "remote": s.options.remote,
                "save": s.save if s.slug == slug else None,
                "closes_in": max(0, round(self._closes_in(s))) if s.slug == slug and s.warned else None,
                "relay": s.relay if s.slug == slug else False,
            }

        return {
            "sessions": [view(s) for s in ordered],
            "online": sorted(self.hub.online),
            "error": self.errors.get(slug),
            "blocked": self.blocked,
            "library": self.hub.library,
            "relay": bool(self.settings.ice_servers),
            "max_sessions": self.settings.max_concurrent_containers,
        }
