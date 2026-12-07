"""
Database engine and async session factory.
Supports PostgreSQL 16 + TimescaleDB with fallback to SQLite for local development.
"""

import os
import logging
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base

logger = logging.getLogger("Database")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://quant_admin:quant_super_secret_2026@127.0.0.1:5432/trading_db"
)

# Convert standard postgres:// URLs to asyncpg
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://", 1)

Base = declarative_base()

# Connection pool limits tuned for 12GB Mini PC to prevent resource exhaustion
engine = None
AsyncSessionLocal = None

try:
    engine = create_async_engine(
        DATABASE_URL,
        echo=False,
        pool_size=10,
        max_overflow=5,
        pool_recycle=1800,
        pool_pre_ping=True,
    )
    AsyncSessionLocal = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
except Exception as err:
    logger.warning(f"[DB] Could not initialize asyncpg engine with {DATABASE_URL}: {err}")
    # SQLite fallback
    fallback_url = "sqlite+aiosqlite:///config/local_trading.db"
    engine = create_async_engine(fallback_url, echo=False)
    AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for FastAPI or runner tasks."""
    if AsyncSessionLocal is None:
        raise RuntimeError("Database session factory is not initialized.")
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
