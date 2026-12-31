import asyncio
from collections import Counter


class EventHub:
    """Wakes every live-update stream when something visible changed."""

    def __init__(self) -> None:
        self.version = 0
        self.library = 0  # browsers reload the game list when this changes
        self._changed = asyncio.Event()
        self.online: Counter[str] = Counter()

    def notify(self) -> None:
        self.version += 1
        self._changed.set()
        self._changed = asyncio.Event()

    async def wait(self, seen: int, timeout: float) -> int:
        """Return the current version, after a change since `seen` or the timeout."""
        if self.version == seen:
            try:
                await asyncio.wait_for(self._changed.wait(), timeout)
            except TimeoutError:
                pass
        return self.version

    def connect(self, username: str) -> None:
        self.online[username] += 1
        if self.online[username] == 1:
            self.notify()

    def disconnect(self, username: str) -> None:
        self.online[username] -= 1
        if self.online[username] <= 0:
            del self.online[username]
            self.notify()
