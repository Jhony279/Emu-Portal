"""Connects the consoles of DS and 3DS players who are in one party.

The helpers in melonds-link and azahar-link run inside melonDS and Azahar and carry out one
instruction at a time. Both sides talk through two small files in the player's control folder:

  lan         "host ID", "join ID CONTAINER" or "off ID"; a new ID makes it a new instruction
  lan-status  that same line, then for example "host 2", "joined 2", "lost 0" or "failed 0"
"""

import asyncio
import contextlib
import logging
import os
import secrets
import time
from pathlib import Path

from .consoles import NDS
from .orchestrator import PREFIX, container_name

log = logging.getLogger("emu-portal.lan")

SILENCE = 20  # seconds without an answer after which players are shown the steps to do it by hand
RETRY = 3  # seconds between attempts
ATTEMPTS = 3


@contextlib.contextmanager
def _folder(control: Path):
    # The game container can write here too, so links are never followed.
    fd = os.open(control, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def read(control: Path, name: str) -> str:
    try:
        with _folder(control) as folder:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            try:
                return os.read(fd, 500).decode(errors="replace").strip()
            finally:
                os.close(fd)
    except OSError:
        return ""


def write(control: Path, line: str, name: str = "lan") -> None:
    tmp = f"{name}.tmp"
    with _folder(control) as folder:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp, dir_fd=folder)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
        try:
            os.write(fd, line.encode() + b"\n")
        finally:
            os.close(fd)
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)


def order(line: str) -> tuple[str, str]:
    """What an instruction asks for: the kind, and the container to join."""
    words = line.split()
    return (words[0] if words else "", words[2] if len(words) > 2 else "")


def joined_slug(control: Path) -> str | None:
    """The player this one was last told to connect to."""
    kind, target = order(read(control, "lan"))
    return target.removeprefix(PREFIX) if kind == "join" else None


class LanLink:
    def __init__(self, manager):
        self.manager = manager

    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:
                log.exception("could not connect players")
            await asyncio.sleep(1)

    def _control(self, session) -> Path:
        return self.manager.docker.seeder.control_dir(session.slug, session.console)

    def _read(self, sessions) -> dict[str, tuple[str, str, int]]:
        """The current instruction of each player, and the state and players reported for it."""
        found = {}
        for s in sessions:
            line = read(self._control(s), "lan")
            answer = read(self._control(s), "lan-status").splitlines()
            state, players = "", 0
            if line and len(answer) == 2 and answer[0] == line:
                state, _, count = answer[1].partition(" ")
                players = int(count) if count.isascii() and count.isdigit() else 0
            found[s.slug] = (line, state, players)
        return found

    async def step(self) -> None:
        manager = self.manager
        if not manager.reconciled:
            return  # parties are not known yet after a restart
        sessions = [s for s in manager.sessions.values() if s.console.together == "lan" and s.status == "running" and not s.spectator]
        before = {s.slug: s.link for s in sessions}
        seen = await asyncio.to_thread(self._read, sessions)
        hosts = manager.party_hosts()
        parties: dict[str, list] = {}
        for s in sessions:
            if s.console is NDS and not manager.settings.melonds_auto_lan:
                s.link = "manual"
            elif manager._live(s):
                parties.setdefault(s.party, []).append(s)
        for party, members in parties.items():
            await self._connect(members, hosts.get(party), seen)
        if any(s.link != before[s.slug] for s in sessions):
            manager.hub.notify()

    async def _connect(self, members: list, host_slug: str | None, seen: dict) -> None:
        if len(members) == 1:
            only = members[0]
            only.link = None
            # A host keeps its LAN game open: that disturbs nothing, and a friend who
            # comes back connects sooner.
            if order(seen[only.slug][0])[0] == "join":
                await self._tell(only, "off")
            return
        host = next((s for s in members if s.slug == host_slug), None)
        if host is None:
            return
        await self._advance(host, "host", "", seen)
        line, state, _ = seen[host.slug]
        hosting = order(line)[0] == "host" and state == "host"
        for guest in members:
            if guest is host:
                continue
            if hosting:
                await self._advance(guest, "join", container_name(host.slug), seen)
            else:
                # Joining a game that is not there yet would freeze the guest's picture for seconds.
                guest.link = "manual" if host.link == "manual" else "connecting"

    async def _advance(self, session, kind: str, target: str, seen: dict) -> None:
        line, state, players = seen[session.slug]
        waited = time.monotonic() - session.link_since
        if order(line) != (kind, target):
            session.link_attempts = 0
            await self._tell(session, kind, target)
        elif state in ("host", "joined"):
            session.link, session.link_attempts = "connected" if players > 1 else "connecting", 0
        elif not state:
            session.link = "manual" if waited > SILENCE else "connecting"
        elif session.link_attempts >= ATTEMPTS:
            session.link = "manual"
        else:
            session.link = "connecting"
            if waited > RETRY:
                await self._tell(session, kind, target)

    async def _tell(self, session, kind: str, target: str = "") -> None:
        line = f"{kind} {secrets.token_hex(4)} {target}".strip()
        session.link_since = time.monotonic()
        session.link_attempts += 1
        if kind != "off":
            session.link = "connecting"
        log.info("%s: %s", session.slug, f"{kind} {target}".strip())
        try:
            await asyncio.to_thread(write, self._control(session), line)
        except OSError as e:
            log.warning("%s: cannot reach the emulator: %s", session.slug, e)
            if session.link_attempts > ATTEMPTS:
                session.link = "manual"
