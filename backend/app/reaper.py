import asyncio
import logging

from .orchestrator import OrchestratorError
from .sessions import SessionManager

log = logging.getLogger("emu-portal.reaper")

INTERVAL = 60


async def run(manager: SessionManager) -> None:
    while True:
        await asyncio.sleep(INTERVAL)
        try:
            await manager.reap()
        except OrchestratorError as e:
            log.warning("skipped: %s", e)
        except Exception:
            log.exception("reaper pass failed")
