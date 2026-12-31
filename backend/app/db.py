import os
from collections.abc import AsyncIterator

from sqlalchemy import Connection, event, inspect
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import Settings
from .models import Base


def upgrade(conn: Connection) -> None:
    """Bring a database from an older version up to date. Safe to run on every start."""
    present = {column["name"] for column in inspect(conn).get_columns("users")}
    for name, definition in (
        ("auth_source", "VARCHAR(16) NOT NULL DEFAULT 'local'"),
        ("romm_user_id", "INTEGER"),
        ("storage_slug", "VARCHAR(32)"),
    ):
        if name not in present:
            conn.exec_driver_sql(f"ALTER TABLE users ADD COLUMN {name} {definition}")
    # Until now the username named the folder, so existing saves stay where they are.
    conn.exec_driver_sql("UPDATE users SET storage_slug = username WHERE storage_slug IS NULL")
    for name in ("romm_user_id", "storage_slug"):
        conn.exec_driver_sql(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_users_{name} ON users ({name})")

    present = {column["name"] for column in inspect(conn).get_columns("games")}
    columns = (
        ("rating", "FLOAT"),
        ("added", "DATETIME"),
        ("platform", "VARCHAR(16) NOT NULL DEFAULT 'nds'"),
        ("genres", "TEXT NOT NULL DEFAULT ''"),
    )
    missing = [(n, d) for n, d in columns if n not in present]
    for name, definition in missing:
        conn.exec_driver_sql(f"ALTER TABLE games ADD COLUMN {name} {definition}")
    if missing:
        # Makes the library sync now instead of in a few hours, which fills them in.
        conn.exec_driver_sql("DELETE FROM meta WHERE key = 'last_sync'")


class Database:
    def __init__(self, settings: Settings):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = settings.data_dir / "portal.db"
        self.engine: AsyncEngine = create_async_engine(f"sqlite+aiosqlite:///{self.path}")

        @event.listens_for(self.engine.sync_engine, "connect")
        def _pragmas(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

        self.session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(upgrade)
        # It can hold players' keys for RomM. SQLite gives its other files the same rights.
        for file in self.path.parent.glob("portal.db*"):
            os.chmod(file, 0o600)

    async def close(self) -> None:
        await self.engine.dispose()

    async def get(self) -> AsyncIterator[AsyncSession]:
        async with self.session() as session:
            yield session
