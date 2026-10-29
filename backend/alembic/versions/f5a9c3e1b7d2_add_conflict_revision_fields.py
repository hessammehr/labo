"""add conflict revision fields (base_version, base_content_blocks, base_at)

Supports kind="conflict" revisions: a version set aside when two editors
diverged, together with the shared ancestor it diverged from. All columns
are nullable and only populated for conflict revisions. The new enum value
needs no DDL on SQLite (VARCHAR without CHECK constraint).

Revision ID: f5a9c3e1b7d2
Revises: d4e8f1a2c3b7
Create Date: 2026-10-29
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f5a9c3e1b7d2"
down_revision: str | None = "d4e8f1a2c3b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("base_version", sa.Integer()),
    ("base_content_blocks", sa.JSON()),
    ("base_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("entry_revisions")}
    with op.batch_alter_table("entry_revisions") as batch_op:
        for name, type_ in _COLUMNS:
            if name not in existing:
                batch_op.add_column(sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("entry_revisions")}
    with op.batch_alter_table("entry_revisions") as batch_op:
        for name, _ in _COLUMNS:
            if name in existing:
                batch_op.drop_column(name)
