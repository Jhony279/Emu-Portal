import asyncio
import logging

from .orchestrator import OrchestratorError
from .sessions import SessionManager

log = logging.getLogger("emu-portal.reaper")

INTERVAL = 60
INACTIVE = 5  # only looks at what the portal knows, so it can be often


async def _every(seconds: float, action) -> None:
    while True:
        await asyncio.sleep(seconds)
        try:
            await action()
        except OrchestratorError as e:
            log.warning("skipped: %s", e)
        except Exception:
            log.exception("reaper pass failed")


async def run(manager: SessionManager) -> None:
    await asyncio.gather(_every(INTERVAL, manager.reap), _every(INACTIVE, manager.close_inactive))
