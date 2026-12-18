"""advisor: tool calls may be blocked by the privacy guard

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

NAME = "ck_advisor_tool_calls_status"


def _replace(allowed: str) -> None:
    # NOT VALID then VALIDATE scans the rows under a weaker lock; the DROP above still holds
    # ACCESS EXCLUSIVE until commit, which is fine for this small table.
    op.drop_constraint(NAME, "advisor_tool_calls", type_="check")
    op.create_check_constraint(
        NAME, "advisor_tool_calls", f"status IN ({allowed})", postgresql_not_valid=True
    )
    op.execute(f"ALTER TABLE advisor_tool_calls VALIDATE CONSTRAINT {NAME}")


def upgrade() -> None:
    _replace("'ok','error','blocked'")


def downgrade() -> None:
    # Lossy: a blocked call becomes a plain error.
    op.execute("UPDATE advisor_tool_calls SET status = 'error' WHERE status = 'blocked'")
    _replace("'ok','error'")
