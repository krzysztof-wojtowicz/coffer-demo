"""advisor orchestration: which specialist made a call and which delegation it belongs to

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

TABLES = ("advisor_llm_calls", "advisor_tool_calls")


def upgrade() -> None:
    # Nullable: old rows and the coordinator's own calls have neither.
    for table in TABLES:
        op.add_column(table, sa.Column("specialist", sa.String(32), nullable=True))
        op.add_column(table, sa.Column("parent_call_id", sa.String(64), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "parent_call_id")
        op.drop_column(table, "specialist")
