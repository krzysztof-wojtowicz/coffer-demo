"""advisor: chats, messages, LLM calls and tool calls

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", sa.Integer(), primary_key=True)


def _user() -> sa.Column:
    return sa.Column(
        "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


def _chat() -> sa.Column:
    return sa.Column(
        "chat_id",
        sa.Integer(),
        sa.ForeignKey("advisor_chats.id", ondelete="CASCADE"),
        nullable=False,
    )


def _message() -> sa.Column:
    return sa.Column(
        "message_id",
        sa.Integer(),
        sa.ForeignKey("advisor_messages.id", ondelete="CASCADE"),
        nullable=False,
    )


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _int(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade() -> None:
    op.create_table(
        "advisor_chats",
        _id(),
        _user(),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("thinking", sa.Boolean(), server_default=sa.false(), nullable=False),
        _created(),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_advisor_chats_user_id_updated_at", "advisor_chats", ["user_id", "updated_at"]
    )

    op.create_table(
        "advisor_messages",
        _id(),
        _user(),
        _chat(),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("thinking", sa.Text()),
        sa.Column("status", sa.String(16), server_default="complete", nullable=False),
        _created(),
        sa.UniqueConstraint("chat_id", "seq", name="uq_advisor_messages_chat_id_seq"),
        sa.CheckConstraint("role IN ('user','assistant')", name="ck_advisor_messages_role"),
        sa.CheckConstraint(
            "status IN ('complete','streaming','stopped','failed')",
            name="ck_advisor_messages_status",
        ),
    )
    op.create_index("ix_advisor_messages_user_id", "advisor_messages", ["user_id"])

    op.create_table(
        "advisor_llm_calls",
        _id(),
        _user(),
        _chat(),
        _message(),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("request", JSONB(), nullable=False),
        sa.Column("response", JSONB(), nullable=False),
        _int("prompt_tokens"),
        _int("completion_tokens"),
        _int("total_ms"),
        _int("load_ms"),
        _int("eval_ms"),
        sa.Column("status", sa.String(16), server_default="ok", nullable=False),
        _created(),
        sa.UniqueConstraint("message_id", "seq", name="uq_advisor_llm_calls_message_id_seq"),
        sa.CheckConstraint("status IN ('ok','error')", name="ck_advisor_llm_calls_status"),
    )
    op.create_index("ix_advisor_llm_calls_user_id", "advisor_llm_calls", ["user_id"])
    op.create_index("ix_advisor_llm_calls_chat_id", "advisor_llm_calls", ["chat_id"])

    op.create_table(
        "advisor_tool_calls",
        _id(),
        _user(),
        _chat(),
        _message(),
        sa.Column(
            "llm_call_id",
            sa.Integer(),
            sa.ForeignKey("advisor_llm_calls.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("call_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("args", JSONB(), nullable=False),
        sa.Column("result", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        _int("text_offset"),
        _created(),
        sa.CheckConstraint("status IN ('ok','error')", name="ck_advisor_tool_calls_status"),
    )
    op.create_index("ix_advisor_tool_calls_user_id", "advisor_tool_calls", ["user_id"])
    op.create_index("ix_advisor_tool_calls_chat_id", "advisor_tool_calls", ["chat_id"])
    op.create_index("ix_advisor_tool_calls_message_id", "advisor_tool_calls", ["message_id"])


def downgrade() -> None:
    op.drop_table("advisor_tool_calls")
    op.drop_table("advisor_llm_calls")
    op.drop_table("advisor_messages")
    op.drop_table("advisor_chats")
