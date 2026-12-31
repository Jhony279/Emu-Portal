"""Links RomM users to portal accounts, and gives every account its permanent folder name.

Callers that add or rename users hold `accounts_lock`, so two first logins at once cannot
create two accounts or pick the same folder.
"""

import asyncio
import logging
import re

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .models import LOCAL, NO_PASSWORD, ROMM, Meta, User
from .romm_auth import RommProfile

log = logging.getLogger("emu-portal.accounts")

SLUG_LENGTH = 32
# Meta rows that remember whose saves were kept when a RomM user was deleted.
KEPT = "folder:"


class SignInRefused(Exception):
    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


def slugify(name: str) -> str:
    """A name that is safe as a folder, container name and URL segment."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")[:SLUG_LENGTH].rstrip("-_")
    return slug if len(slug) >= 2 else f"player-{slug}".rstrip("-")


async def _slug_in_use(db: AsyncSession, slug: str) -> bool:
    return await db.scalar(select(User.id).where(User.storage_slug == slug)) is not None


async def _free_slug(db: AsyncSession, settings: Settings, base: str) -> str:
    """Skips folders left by deleted users, so nobody is handed someone else's saves."""
    slug, n = base, 1
    while await _slug_in_use(db, slug) or (settings.users_dir / slug).exists():
        n += 1
        slug = base[: SLUG_LENGTH - len(str(n)) - 1].rstrip("-_") + f"-{n}"
    return slug


async def local_slug(db: AsyncSession, settings: Settings, username: str) -> str:
    """An admin who re-creates a deleted name gets that name's folder back."""
    if await _slug_in_use(db, username):
        return await _free_slug(db, settings, username)
    await db.execute(delete(Meta).where(Meta.key == KEPT + username))
    return username


async def _romm_slug(db: AsyncSession, settings: Settings, profile: RommProfile) -> str:
    kept = select(Meta).where(Meta.key.startswith(KEPT, autoescape=True), Meta.value == f"romm:{profile.id}")
    for row in list(await db.scalars(kept.order_by(Meta.key))):
        slug = row.key.removeprefix(KEPT)
        await db.delete(row)
        if not await _slug_in_use(db, slug):
            return slug
    return await _free_slug(db, settings, slugify(profile.username))


async def remember_folder(db: AsyncSession, user: User) -> None:
    """Called when a user is deleted but their saves stay."""
    if user.auth_source == ROMM:
        await db.merge(Meta(key=KEPT + user.storage_slug, value=f"romm:{user.romm_user_id}"))


async def prepare_profile(state, user: User) -> None:
    """Seed the folder now. Each launch does it again, so a failure here is not fatal."""
    try:
        await asyncio.to_thread(state.orchestrator.seeder.prepare, user.storage_slug, user.username)
    except OSError as e:
        log.warning("could not prepare the profile of %s yet: %s (%s)", user.storage_slug, e.strerror, e.filename)


async def for_romm_profile(state, db: AsyncSession, profile: RommProfile) -> User:
    """The portal account of a RomM user whose password was just verified."""
    settings: Settings = state.settings
    if not profile.enabled:
        raise SignInRefused("Your RomM account is disabled")
    name = profile.username.strip().lower()

    async with state.accounts_lock:
        user = await db.scalar(select(User).where(User.romm_user_id == profile.id))
        if user and user.disabled:
            raise SignInRefused("Account disabled by administrator")
        if settings.romm_auth_roles and profile.role not in settings.romm_auth_roles:
            raise SignInRefused("Your RomM role is not allowed to use Emu-Portal")

        same_name = await db.scalar(select(User).where(User.username == name))
        if user is None:
            if same_name:
                # Local, or linked to a different RomM user who used to have this name.
                kind = "A local" if same_name.auth_source == LOCAL else "Another"
                raise SignInRefused(f"{kind} Emu-Portal account already uses this name. Contact the administrator.", 409)
            user = User(
                username=name,
                password_hash=NO_PASSWORD,
                is_admin=settings.romm_auto_promote_admins and profile.role == "admin",
                auth_source=ROMM,
                romm_user_id=profile.id,
                storage_slug=await _romm_slug(db, settings, profile),
            )
            db.add(user)
            await db.commit()
            log.info("created an account for RomM user %d, folder %s", profile.id, user.storage_slug)
        else:
            if user.username != name:
                if same_name:
                    log.warning("RomM user %d is now %r, but that name is taken here", profile.id, name)
                else:
                    user.username = name
                    await db.commit()
                    state.sessions.rename(user.storage_slug, name)
            return user
    await prepare_profile(state, user)
    return user
