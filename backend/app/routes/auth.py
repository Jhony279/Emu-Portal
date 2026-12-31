from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .. import accounts
from ..deps import DB, CurrentUser
from ..models import LOCAL, AuthSession, User
from ..romm_auth import RommUnreachable
from ..security import COOKIE, MIN_PASSWORD, create_session, hash_password, hash_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Login(BaseModel):
    username: str = Field(max_length=255)  # as long as RomM allows
    password: str = Field(max_length=256)


class PasswordChange(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(min_length=MIN_PASSWORD, max_length=256)


def me(user: User) -> dict:
    return {
        "username": user.username,
        "slug": user.storage_slug,
        "is_admin": user.is_admin,
        "auth_source": user.auth_source,
    }


@router.get("/options")
async def options(request: Request):
    return {"romm": request.app.state.romm_auth.enabled}


@router.post("/login")
async def login(body: Login, request: Request, response: Response, db: DB):
    state = request.app.state
    limiter, settings = state.limiter, state.settings
    typed = body.username.strip()
    username = typed.lower()
    ip = request.client.host if request.client else "unknown"
    if limiter.blocked(username, ip):
        raise HTTPException(429, "Too many failed attempts. Wait a few minutes and try again.")

    local = await db.scalar(select(User).where(User.username == username, User.auth_source == LOCAL))
    user = local if await verify_password(local.password_hash if local else None, body.password) else None
    if user is None and state.romm_auth.enabled:
        # Also tried when a local account has this name: a RomM user whose name is taken
        # gets told so, and one who was linked before a rename still gets in.
        try:
            profile = await state.romm_auth.sign_in(typed, body.password)
            if profile:
                user = await accounts.for_romm_profile(state, db, profile)
        except RommUnreachable as e:
            if local is None:
                raise HTTPException(503, "RomM authentication server is currently unreachable") from e
        except accounts.SignInRefused as e:
            raise HTTPException(e.status, str(e)) from e
    if user is None or user.disabled:
        limiter.fail(username, ip)
        raise HTTPException(401, "Wrong username or password")
    limiter.clear(username)
    token = await create_session(db, user, settings.session_days)
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure == "always" or request.url.scheme == "https",
        path="/",
    )
    return me(user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, user: CurrentUser, db: DB):
    token_hash = hash_token(request.cookies[COOKIE])
    await db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash))
    await db.commit()
    request.app.state.sessions.cut_streams(user.storage_slug, token_hash)
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
async def whoami(user: CurrentUser):
    return me(user)


@router.post("/password", status_code=204)
async def change_password(body: PasswordChange, request: Request, user: CurrentUser, db: DB):
    if user.auth_source != LOCAL:
        raise HTTPException(409, "Your password is managed in RomM")
    limiter = request.app.state.limiter
    ip = request.client.host if request.client else "unknown"
    if limiter.blocked(user.username, ip):
        raise HTTPException(429, "Too many failed attempts. Wait a few minutes and try again.")
    if not await verify_password(user.password_hash, body.current):
        limiter.fail(user.username, ip)
        raise HTTPException(400, "The current password is wrong")
    user.password_hash = await hash_password(body.new)
    # Every other device has to sign in again.
    await db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.token_hash != hash_token(request.cookies[COOKIE])
        )
    )
    await db.commit()
