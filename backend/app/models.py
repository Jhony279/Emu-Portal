from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """SQLite drops time zones; store UTC and hand back aware values."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value else None

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value else None


class Base(DeclarativeBase):
    pass


LOCAL, ROMM = "local", "romm"
# Not a valid Argon2 hash, so no password ever matches it.
NO_PASSWORD = "!"


class User(Base):
    __tablename__ = "users"
    # Named here because db.upgrade() creates the same indexes on older databases.
    __table_args__ = (
        Index("ux_users_romm_user_id", "romm_user_id", unique=True),
        Index("ux_users_storage_slug", "storage_slug", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)  # lowercase; follows RomM renames
    password_hash: Mapped[str] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(default=False)
    disabled: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    auth_source: Mapped[str] = mapped_column(String(16), default=LOCAL, server_default=LOCAL)
    romm_user_id: Mapped[int | None] = mapped_column(default=None)
    # Names the profile folder, container and stream path. Never changes.
    storage_slug: Mapped[str] = mapped_column(String(32))


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Game(Base):
    __tablename__ = "games"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)  # RomM rom id
    name: Mapped[str] = mapped_column(Text)
    fs_name: Mapped[str] = mapped_column(Text)
    platform: Mapped[str] = mapped_column(String(16), default="nds", server_default="nds")  # an id in consoles.py
    rel_path: Mapped[str] = mapped_column(Text, default="")  # relative to the console's ROM folder
    size: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16))  # ready | archived | missing
    regions: Mapped[str] = mapped_column(Text, default="")
    cover_path: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[float | None] = mapped_column(default=None)  # RomM's average, on its own scale
    added: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)  # to RomM
    genres: Mapped[str] = mapped_column(Text, default="", server_default="")  # RomM's, in our words


class Play(Base):
    """How often and when a user started a game. By file, because RomM can renumber games."""

    __tablename__ = "plays"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    rel_path: Mapped[str] = mapped_column(Text, primary_key=True)
    count: Mapped[int] = mapped_column(default=0)
    last_played: Mapped[datetime] = mapped_column(UTCDateTime)


class Profile(Base):
    """What a user set for themselves. There is none until they do."""

    __tablename__ = "profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    color: Mapped[int | None] = mapped_column(default=None)  # the DS's number for it
    preferences: Mapped[str] = mapped_column(Text, default="{}")  # JSON, see profiles.Preferences
    picture: Mapped[bytes | None] = mapped_column(LargeBinary, default=None, deferred=True)  # JPEG
    picture_version: Mapped[str | None] = mapped_column(String(12), default=None)


class RommKey(Base):
    """The API key of a player who keeps their saves in step with RomM, see romm_saves.py."""

    __tablename__ = "romm_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(Text)
    account: Mapped[str] = mapped_column(String(64))  # changes with the RomM account
    username: Mapped[str | None] = mapped_column(Text, default=None)  # in RomM, for display


class RomFile(Base):
    """Checksums of ROM files, kept so that each file is only read once."""

    __tablename__ = "rom_files"

    rel_path: Mapped[str] = mapped_column(Text, primary_key=True)
    size: Mapped[int]
    mtime_ns: Mapped[int]
    crc32: Mapped[str] = mapped_column(String(8))


class Meta(Base):
    __tablename__ = "meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
