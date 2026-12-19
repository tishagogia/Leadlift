"""Shared test fixtures.

DB tests use TEST_DATABASE_URL (the leadlift_test database), never the main one.
The schema is created with the real Alembic migration, so tests also prove the migration works.
Each DB test starts with empty tables (TRUNCATE; the audit trigger only blocks UPDATE/DELETE).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from leadlift.core.config import get_settings
from leadlift.db.models import Base
from leadlift.db.session import get_engine

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def db_url() -> str:
    url = get_settings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    return url


@pytest.fixture(scope="session")
def engine(db_url: str) -> Engine:
    cfg = Config(str(REPO / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    return get_engine(db_url)


@pytest.fixture
def clean_db(engine: Engine) -> Engine:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    return engine


@pytest.fixture
def session_factory(clean_db: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=clean_db, expire_on_commit=False)


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as s:
        yield s
