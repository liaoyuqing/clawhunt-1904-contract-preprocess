"""Persistence of page rows into ``doc_contract_page``, idempotently.

Idempotency strategy: a row is keyed by ``(contract_id, page_no)``. Re-running
``preprocess`` for the same contract deletes nothing and inserts nothing new:
every existing page is updated in place, so the row count always equals the
page count. Pages that no longer exist (a shorter document re-uploaded under the
same contract id) are soft-deleted by setting ``deleted_at``, which keeps the
audit trail while leaving the live count correct.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import func, select, update
from sqlalchemy.engine import Engine

from .db import doc_contract_page, new_id, utcnow


@dataclass(frozen=True)
class PageRecord:
    """Value object written to ``doc_contract_page``."""

    contract_id: str
    source_sha256: str
    page_no: int
    width_px: int
    height_px: int
    image_key: str
    binary_image_key: str
    rotated_deg: int
    rotation_direction: str
    skew_detected_deg: float
    skew_applied_deg: float
    has_text_layer: bool


def count_pages(engine: Engine, contract_id: str, *, include_deleted: bool = False) -> int:
    statement = select(func.count()).select_from(doc_contract_page)
    statement = statement.where(doc_contract_page.c.contract_id == contract_id)
    if not include_deleted:
        statement = statement.where(doc_contract_page.c.deleted_at.is_(None))
    with engine.begin() as connection:
        return int(connection.execute(statement).scalar_one())


def duplicate_page_rows(engine: Engine, contract_id: str) -> int:
    """Rows beyond the first for any (contract_id, page_no) pair; must stay 0."""
    subquery = (
        select(doc_contract_page.c.page_no, func.count().label("n"))
        .where(doc_contract_page.c.contract_id == contract_id)
        .group_by(doc_contract_page.c.page_no)
        .subquery()
    )
    statement = select(func.coalesce(func.sum(subquery.c.n - 1), 0))
    with engine.begin() as connection:
        return int(connection.execute(statement).scalar_one() or 0)


def fetch_pages(engine: Engine, contract_id: str) -> list[dict]:
    statement = (
        select(doc_contract_page)
        .where(doc_contract_page.c.contract_id == contract_id)
        .where(doc_contract_page.c.deleted_at.is_(None))
        .order_by(doc_contract_page.c.page_no)
    )
    with engine.begin() as connection:
        return [dict(row._mapping) for row in connection.execute(statement)]


def upsert_pages(
    engine: Engine,
    contract_id: str,
    pages: Iterable[PageRecord],
    *,
    org_id: str | None = None,
    site_id: str | None = None,
    created_by: str | None = None,
    keep_missing: bool = False,
) -> int:
    """Write every page once; re-running updates instead of inserting.

    Returns the number of live rows for ``contract_id`` after the write.
    """
    materialised = list(pages)
    now = utcnow()
    with engine.begin() as connection:
        existing = {
            row[0]: row[1]
            for row in connection.execute(
                select(doc_contract_page.c.page_no, doc_contract_page.c.id).where(
                    doc_contract_page.c.contract_id == contract_id
                )
            )
        }
        for page in materialised:
            values = {
                "source_sha256": page.source_sha256,
                "width_px": page.width_px,
                "height_px": page.height_px,
                "image_key": page.image_key,
                "binary_image_key": page.binary_image_key,
                "rotated_deg": page.rotated_deg,
                "rotation_direction": page.rotation_direction,
                "skew_detected_deg": page.skew_detected_deg,
                "skew_applied_deg": page.skew_applied_deg,
                "has_text_layer": 1 if page.has_text_layer else 0,
                "updated_at": now,
                "deleted_at": None,
            }
            if page.page_no in existing:
                connection.execute(
                    update(doc_contract_page)
                    .where(doc_contract_page.c.id == existing[page.page_no])
                    .values(**values)
                )
            else:
                connection.execute(
                    doc_contract_page.insert().values(
                        id=new_id(),
                        org_id=org_id,
                        site_id=site_id,
                        contract_id=contract_id,
                        page_no=page.page_no,
                        created_at=now,
                        created_by=created_by,
                        **values,
                    )
                )
        if not keep_missing:
            stale = [no for no in existing if no > len(materialised)]
            if stale:
                connection.execute(
                    update(doc_contract_page)
                    .where(doc_contract_page.c.contract_id == contract_id)
                    .where(doc_contract_page.c.page_no.in_(stale))
                    .values(deleted_at=now)
                )
    return count_pages(engine, contract_id)