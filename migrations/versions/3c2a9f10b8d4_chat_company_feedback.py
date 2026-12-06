"""add company_id to chat tables and feedback to chat_messages

Revision ID: 3c2a9f10b8d4
Revises: 2b19d4ef0a11
Create Date: 2026-12-06 21:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3c2a9f10b8d4"
down_revision: Union[str, None] = "2b19d4ef0a11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for tbl in ("chat_threads", "pending_actions"):
        op.add_column(
            tbl,
            sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index(f"ix_{tbl}_company_id", tbl, ["company_id"])
        op.create_foreign_key(
            f"fk_{tbl}_company_id",
            tbl,
            "companies",
            ["company_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.add_column(
        "chat_messages",
        sa.Column("feedback", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "feedback")

    for tbl in ("pending_actions", "chat_threads"):
        op.drop_constraint(f"fk_{tbl}_company_id", tbl, type_="foreignkey")
        op.drop_index(f"ix_{tbl}_company_id", table_name=tbl)
        op.drop_column(tbl, "company_id")