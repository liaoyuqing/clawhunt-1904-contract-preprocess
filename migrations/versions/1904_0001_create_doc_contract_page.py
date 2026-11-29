"""create doc_contract_page

Revision ID: 1904_0001
Revises:
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "1904_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doc_contract_page",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_id", sa.String(36)),
        sa.Column("site_id", sa.String(36)),
        sa.Column("contract_id", sa.String(36), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("page_no", sa.Integer, nullable=False),
        sa.Column("width_px", sa.Integer, nullable=False),
        sa.Column("height_px", sa.Integer, nullable=False),
        sa.Column("image_key", sa.String(512), nullable=False),
        sa.Column("binary_image_key", sa.String(512), nullable=False),
        sa.Column("rotated_deg", sa.Integer, nullable=False),
        sa.Column("rotation_direction", sa.String(8), nullable=False, server_default="none"),
        sa.Column("skew_detected_deg", sa.Float, nullable=False),
        sa.Column("skew_applied_deg", sa.Float, nullable=False),
        sa.Column("has_text_layer", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "contract_id", "page_no", name="uq_doc_contract_page_contract_page"
        ),
    )
    op.create_index("ix_doc_contract_page_contract_id", "doc_contract_page", ["contract_id"])


def downgrade() -> None:
    op.drop_index("ix_doc_contract_page_contract_id", table_name="doc_contract_page")
    op.drop_table("doc_contract_page")