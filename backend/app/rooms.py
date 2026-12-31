"""Players and spectators of one game, and how they change places.

A spectator sees another player's stream and holds no controller, see proxy.py. On a console that
friends share, taking a controller or giving it up only changes who may send input: the game goes on,
and only the stream of that person connects again.
"""

import logging
import time

from .sessions import PlayError, PlaySession, SessionManager

log = logging.getLogger("emu-portal.rooms")


class Rooms:
    def __init__(self, manager: SessionManager):
        self.manager = manager

    def _mine(self, slug: str) -> tuple[PlaySession, PlaySession]:
        """This person's session and the shared console they are on."""
        manager = self.manager
        session = manager.sessions.get(slug)
        host = manager._host_of(session) if session else None
        if session is None or host is None or session.status != "running" or not session.shares:
            raise PlayError("You are not on a friend's console.")
        if session.console.together != "shared":
            raise PlayError("Everyone has their own console in this game. Join it to play.")
        return session, host

    def _place(self, session: PlaySession, slot: int) -> None:
        """Slot 0 is a spectator's."""
        session.spectator, session.slot, session.wants = slot == 0, slot, None
        session.last_active = time.monotonic()
        self.manager._cut(session, code=1012)  # it comes back by itself, with the new role

    def _done(self) -> None:
        self.manager._plug()
        self.manager.hub.notify()

    def sit(self, slug: str) -> None:
        """Take a free controller."""
        session, host = self._mine(slug)
        if not session.spectator:
            return
        slot = self.manager.free_slot(host)
        if slot is None:
            raise PlayError("All controllers are taken. Ask a player to swap.")
        self._place(session, slot)
        self._done()
        self.manager._spawn(self.manager._remember(session.user_id, session.rom))
        log.info("%s plays on %s's console as player %d", slug, host.slug, slot)

    def stand(self, slug: str) -> None:
        """Give the controller up and watch."""
        session, _ = self._mine(slug)
        if not session.spectator:
            self._place(session, 0)
            self._done()

    def ask(self, slug: str, player: str | None) -> None:
        """Ask a player to swap, or take the question back."""
        session, _ = self._mine(slug)
        if not session.spectator:
            raise PlayError("You already have a controller.")
        before, session.wants = session.wants, player
        if player is not None and self.manager.wanted(session) is None:
            session.wants = before
            raise PlayError("That player has no controller to give.")
        self.manager.hub.notify()

    def answer(self, slug: str, spectator: str, accept: bool) -> None:
        session, _ = self._mine(slug)
        other = self.manager.sessions.get(spectator)
        if other is None or self.manager.wanted(other) != slug:
            raise PlayError("They no longer ask to swap.")
        if not accept:
            other.wants = None
            self.manager.hub.notify()
            return
        slot = session.slot
        self._place(session, 0)
        self._place(other, slot)
        self._done()
        self.manager._spawn(self.manager._remember(other.user_id, other.rom))
        log.info("%s has given controller %d to %s", slug, slot, spectator)
