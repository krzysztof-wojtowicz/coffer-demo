"""advisor charts: PNGs drawn by the analyst's run_python tool

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "advisor_charts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "tool_call_id",
            sa.Integer,
            sa.ForeignKey("advisor_tool_calls.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("png", sa.LargeBinary, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_advisor_charts_user_id", "advisor_charts", ["user_id"])


def downgrade() -> None:
    op.drop_table("advisor_charts")
