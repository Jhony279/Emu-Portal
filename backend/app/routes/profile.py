import hashlib

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import profiles
from ..deps import DB, CurrentUser
from ..models import Profile, User
from ..romm_saves import SyncError

router = APIRouter(prefix="/api", tags=["profile"])


class ProfileChange(BaseModel):
    color: int | None = Field(ge=0, le=15)  # one of the sixteen of the DS
    preferences: profiles.Preferences


async def _own(db, user: User) -> Profile:
    profile = await db.get(Profile, user.id)
    if profile is None:
        profile = Profile(user_id=user.id, preferences="{}")
        db.add(profile)
    return profile


@router.get("/profile")
async def read(user: CurrentUser, db: DB):
    return profiles.view(await db.get(Profile, user.id))


@router.put("/profile")
async def change(body: ProfileChange, request: Request, user: CurrentUser, db: DB):
    wanted = (body.preferences.nickname or "").lower()
    if wanted and wanted != user.username:
        # Two 3DS players with the same name cannot be in one room.
        taken = await db.scalar(select(User.id).where(User.username == wanted, User.id != user.id)) is not None
        for other in await db.scalars(select(Profile).where(Profile.user_id != user.id)):
            taken = taken or (profiles.preferences(other).nickname or "").lower() == wanted
        if taken:
            raise HTTPException(409, "Another player already uses that console name")
    profile = await _own(db, user)
    profile.color = body.color
    profile.preferences = body.preferences.model_dump_json()
    await db.commit()
    request.app.state.hub.notify()
    return profiles.view(profile)


@router.put("/profile/picture")
async def set_picture(request: Request, user: CurrentUser, db: DB):
    """The request body is a small JPEG, which the browser makes from any picture."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > profiles.MAX_PICTURE:
            raise HTTPException(413, "That picture is too large")
    size = profiles.jpeg_size(bytes(data))
    if size is None or not all(0 < side <= profiles.MAX_SIDE for side in size):
        raise HTTPException(422, "That is not a picture Emu-Portal can use")
    profile = await _own(db, user)
    profile.picture = bytes(data)
    profile.picture_version = hashlib.sha256(data).hexdigest()[:12]
    await db.commit()
    request.app.state.hub.notify()
    return profiles.view(profile)


@router.delete("/profile/picture")
async def remove_picture(request: Request, user: CurrentUser, db: DB):
    profile = await _own(db, user)
    profile.picture = profile.picture_version = None
    await db.commit()
    request.app.state.hub.notify()
    return profiles.view(profile)


class RommKeyChange(BaseModel):
    key: str = Field(min_length=1, max_length=600)


@router.get("/profile/romm-sync")
async def romm_sync(request: Request, user: CurrentUser):
    return await request.app.state.romm_saves.view(user)


@router.put("/profile/romm-sync")
async def turn_on_romm_sync(body: RommKeyChange, request: Request, user: CurrentUser):
    try:
        await request.app.state.romm_saves.connect(user, body.key.strip())
    except SyncError as e:
        raise HTTPException(422, str(e)) from e
    return await request.app.state.romm_saves.view(user)


@router.delete("/profile/romm-sync")
async def turn_off_romm_sync(request: Request, user: CurrentUser):
    await request.app.state.romm_saves.disconnect(user)
    return await request.app.state.romm_saves.view(user)


@router.get("/users/{slug}/picture")
async def picture(slug: str, db: DB, _: CurrentUser):
    data = await db.scalar(
        select(Profile.picture).join(User, User.id == Profile.user_id).where(User.storage_slug == slug)
    )
    if data is None:
        raise HTTPException(404, "No picture")
    # The address has the version in it, so a new picture gets a new address.
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})
