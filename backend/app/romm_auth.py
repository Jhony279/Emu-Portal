"""Checks a RomM username and password. Written against RomM 5.4.1.

POST /api/token (form, OAuth2 password grant) answers 401 for wrong credentials and 403
for a disabled account. GET /api/users/me then returns the user record. Neither the
password nor the tokens are stored or logged.
"""

import logging
from dataclasses import dataclass

import httpx

from .config import Settings

log = logging.getLogger("emu-portal.romm-auth")


class RommUnreachable(Exception):
    """No usable answer, so the credentials are neither right nor wrong."""


@dataclass(frozen=True)
class RommProfile:
    id: int
    username: str
    role: str
    enabled: bool


class RommAuth:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings, self.transport = settings, transport

    @property
    def enabled(self) -> bool:
        return self.settings.romm_auth_enabled and bool(self.settings.romm_url)

    async def sign_in(self, username: str, password: str) -> RommProfile | None:
        """The user these credentials belong to, or None if RomM rejects them."""
        if not username or not password:
            return None
        # A new client each time. RomM trusts a session cookie over the bearer token, so
        # a shared cookie jar, or the library's own token, could return the wrong user.
        async with httpx.AsyncClient(
            base_url=self.settings.romm_url,
            headers={"Accept": "application/json"},
            timeout=10,
            transport=self.transport,
            trust_env=False,
        ) as http:
            try:
                answer = await http.post(
                    "/api/token",
                    data={"grant_type": "password", "username": username, "password": password, "scope": "me.read"},
                )
                if answer.status_code in (400, 401, 422):
                    return None
                if answer.status_code == 403 and "disabled" in answer.text.lower():
                    # Only sent once the password was right. Other 403s are about scopes.
                    return RommProfile(0, username, "", enabled=False)
                if answer.status_code != 200:
                    raise RommUnreachable(f"HTTP {answer.status_code} from /api/token")
                token = answer.json()["access_token"]
                answer = await http.get("/api/users/me", headers={"Authorization": f"Bearer {token}"})
                if answer.status_code != 200:
                    raise RommUnreachable(f"HTTP {answer.status_code} from /api/users/me")
                user = answer.json()
                profile = RommProfile(
                    int(user["id"]), str(user["username"]), str(user["role"]).lower(), user["enabled"] is True
                )
                # In kiosk mode RomM answers unauthenticated requests as user -1.
                if profile.id <= 0 or not profile.username.strip():
                    raise RommUnreachable("/api/users/me did not return a real user")
                return profile
            except RommUnreachable as e:
                log.warning("RomM sign-in failed: %s", e)
                raise
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                log.warning("RomM sign-in failed: %s", type(e).__name__)
                raise RommUnreachable(type(e).__name__) from e
            except (ValueError, KeyError, TypeError) as e:
                log.warning("RomM sign-in failed: unexpected reply; check ROMM_URL")
                raise RommUnreachable("unexpected reply") from e
