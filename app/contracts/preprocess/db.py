"""Database wiring for ``doc_contract_page``.

Production runs on PostgreSQL 16 through ``DATABASE_URL`` (SQLAlchemy 2 syntax,
e.g. ``postgresql+psycopg://user:pass@db.example.internal:5432/member_portal``).
Tests and local smoke runs use SQLite so the suite is hermetic and needs no
server. Both paths use the same SQLAlchemy Core table definition, and the
idempotency guarantee (one row per contract/page pair) is enforced twice: by a
unique index in the DDL and by an explicit upsert in ``records.py``.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine

DEFAULT_DATABASE_URL = "sqlite+pysqlite:///:memory:"

METADATA = MetaData()

doc_contract_page = Table(
    "doc_contract_page",
    METADATA,
    Column("id", String(36), primary_key=True),
    Column("org_id", String(36), nullable=True),
    Column("site_id", String(36), nullable=True),
    Column("contract_id", String(36), nullable=False, index=True),
    Column("source_sha256", String(64), nullable=False, server_default=""),
    Column("page_no", Integer, nullable=False),
    Column("width_px", Integer, nullable=False),
    Column("height_px", Integer, nullable=False),
    Column("image_key", String(512), nullable=False),
    Column("binary_image_key", String(512), nullable=False),
    Column("rotated_deg", Integer, nullable=False),
    Column("rotation_direction", String(8), nullable=False, server_default="none"),
    Column("skew_detected_deg", Float, nullable=False),
    Column("skew_applied_deg", Float, nullable=False),
    Column("has_text_layer", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("created_by", String(64), nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("deleted_at", DateTime(timezone=True), nullable=True),
    UniqueConstraint("contract_id", "page_no", name="uq_doc_contract_page_contract_page"),
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


def make_engine(database_url: str | None = None) -> Engine:
    """Build an engine; ``DATABASE_URL`` is read from the environment."""
    url = database_url or os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL
    if url.startswith("sqlite") and ":memory:" in url:
        from sqlalchemy.pool import StaticPool

        return create_engine(
            url,
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    return create_engine(url, future=True)


def create_schema(engine: Engine) -> None:
    METADATA.create_all(engine, tables=[doc_contract_page])