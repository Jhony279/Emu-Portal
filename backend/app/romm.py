"""Read-only client for the RomM REST API (written against 5.4)."""

from collections.abc import AsyncIterator

import httpx

from .config import Settings
from .consoles import Console

RESOURCES = "/assets/romm/resources/"
PAGE = 200
MAX_COVER = 15 * 1024 * 1024


class RommError(Exception):
    pass


class ScanBusy(RommError):
    """RomM is already scanning."""


class RommClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        headers, auth = {"Accept": "application/json"}, None
        if settings.romm_api_token:
            headers["Authorization"] = f"Bearer {settings.romm_api_token}"
        elif settings.romm_username:
            auth = httpx.BasicAuth(settings.romm_username, settings.romm_password)
        self.configured = bool(settings.romm_url and (settings.romm_api_token or settings.romm_username))
        self._http = httpx.AsyncClient(
            base_url=settings.romm_url, headers=headers, auth=auth, timeout=30, transport=transport, trust_env=False
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _json(self, path: str, params: dict | None = None):
        if not self.configured:
            raise RommError("RomM is not configured: set ROMM_URL and ROMM_API_TOKEN")
        try:
            response = await self._http.get(path, params=params)
        except httpx.HTTPError as e:
            raise RommError(f"Cannot reach RomM: {type(e).__name__}") from e
        if response.status_code in (401, 403):
            raise RommError("RomM refused the credentials (it needs the roms.read and platforms.read scopes)")
        if response.status_code != 200:
            raise RommError(f"RomM answered HTTP {response.status_code} for {path}")
        try:
            return response.json()
        except ValueError as e:
            raise RommError(f"RomM sent something other than JSON for {path}; check ROMM_URL") from e

    async def platforms(self) -> list[dict]:
        """Everything RomM has, also what cannot be played here."""
        return await self._json("/api/platforms")

    async def _platforms(self) -> dict[int, Console]:
        platforms = await self.platforms()
        found = {}
        for console in self.settings.consoles:
            for p in platforms:
                if self.settings.is_platform(console, p):
                    found[p["id"]] = console
        if not found:
            raise RommError("RomM has no platform matching any of the ROMM_*_PLATFORM_SLUGS settings")
        return found

    async def roms(self) -> AsyncIterator[tuple[Console, dict]]:
        found = await self._platforms()
        for platform_id, console in found.items():
            offset = 0
            while True:
                page = await self._json(
                    "/api/roms",
                    {
                        "platform_ids": platform_id,
                        "limit": PAGE,
                        "offset": offset,
                        "order_by": "id",
                        "with_files": "true",
                    },
                )
                items = page["items"]
                for rom in items:
                    yield console, rom
                offset += len(items)
                if not items or offset >= (page.get("total") or 0):
                    break

    async def start_scan(self) -> str:
        """Have RomM look for new files, only for consoles whose folder we have too. Returns the id of its task."""
        # RomM scans everything if it gets an empty list.
        wanted = sorted(i for i, console in (await self._platforms()).items() if self.settings.reachable(console))
        if not wanted:
            raise RommError("the portal cannot read any of the ROM folders")
        body = {"type": "quick", "platforms": wanted}
        try:
            response = await self._http.post("/api/tasks/scan", json=body)
        except httpx.HTTPError as e:
            raise RommError(f"Cannot reach RomM: {type(e).__name__}") from e
        if response.status_code == 409:
            raise ScanBusy("RomM is already scanning")
        reasons = {
            401: "its token does not have the tasks.run scope",
            403: "its token does not have the tasks.run scope",
            404: "this RomM version does not support it",
            405: "this RomM version does not support it",
            503: "RomM's scan worker is not running",
        }
        if response.status_code not in (200, 202):
            raise RommError(reasons.get(response.status_code, f"RomM answered HTTP {response.status_code}"))
        try:
            return str(response.json()["task_id"])
        except (ValueError, KeyError, TypeError) as e:
            raise RommError("RomM's answer was not in the expected format") from e

    async def scan_state(self, task_id: str) -> tuple[str, dict]:
        """RomM's status for the task (queued, started, finished, failed ...) and its counters so far."""
        task = await self._json(f"/api/tasks/{task_id}")
        return str(task.get("status")), (task.get("meta") or {}).get("scan_stats") or {}

    async def streamed(self) -> set[str]:
        """The consoles RomM plays in its own streaming containers instead of the browser."""
        config = await self._json("/api/streaming/config")
        if not config.get("enabled"):
            return set()
        platforms = {str(c.get("platform")).lower() for c in config.get("containers") or []}
        return {c.id for c in self.settings.consoles if platforms & self.settings.platform_slugs(c)}

    async def cover(self, path: str) -> bytes:
        """Fetch cover art. Only RomM's own resource files are ever requested."""
        path = path.split("?", 1)[0]
        if not path.startswith(RESOURCES):
            path = RESOURCES + path.lstrip("/")
        if ".." in path or "://" in path:
            raise RommError("Unexpected cover path")
        try:
            async with self._http.stream("GET", path) as response:
                if response.status_code != 200:
                    raise RommError(f"RomM answered HTTP {response.status_code} for a cover")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_COVER:
                        raise RommError("Cover is too large")
                return bytes(data)
        except httpx.HTTPError as e:
            raise RommError(f"Cannot reach RomM: {type(e).__name__}") from e
