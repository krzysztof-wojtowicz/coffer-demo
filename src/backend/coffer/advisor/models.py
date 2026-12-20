import datetime as dt
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from coffer.core.db import Base

MESSAGE_STATUSES = ("complete", "streaming", "stopped", "failed")


def _user_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


def _now() -> Mapped[dt.datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Chat(Base):
    __tablename__ = "advisor_chats"
    __table_args__ = (Index("ix_advisor_chats_user_id_updated_at", "user_id", "updated_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(100))
    thinking: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[dt.datetime] = _now()
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Message(Base):
    __tablename__ = "advisor_messages"
    __table_args__ = (
        UniqueConstraint("chat_id", "seq", name="uq_advisor_messages_chat_id_seq"),
        CheckConstraint("role IN ('user','assistant')", name="ck_advisor_messages_role"),
        CheckConstraint(
            "status IN ('complete','streaming','stopped','failed')",
            name="ck_advisor_messages_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    chat_id: Mapped[int] = mapped_column(ForeignKey("advisor_chats.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text, server_default="")
    thinking: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), server_default="complete")
    created_at: Mapped[dt.datetime] = _now()


class LlmCall(Base):
    """One request to the LLM with its raw request and response (the advanced view)."""

    __tablename__ = "advisor_llm_calls"
    __table_args__ = (
        UniqueConstraint("message_id", "seq", name="uq_advisor_llm_calls_message_id_seq"),
        CheckConstraint("status IN ('ok','error')", name="ck_advisor_llm_calls_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    chat_id: Mapped[int] = mapped_column(
        ForeignKey("advisor_chats.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[int] = mapped_column(ForeignKey("advisor_messages.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(20))
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prompt_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    completion_tokens: Mapped[int] = mapped_column(Integer, server_default="0")
    total_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    load_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    eval_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(String(16), server_default="ok")
    specialist: Mapped[str | None] = mapped_column(String(32))  # None: the coordinator's call
    parent_call_id: Mapped[str | None] = mapped_column(String(64))  # the delegation it ran for
    created_at: Mapped[dt.datetime] = _now()


class ToolCall(Base):
    __tablename__ = "advisor_tool_calls"
    __table_args__ = (
        CheckConstraint("status IN ('ok','error','blocked')", name="ck_advisor_tool_calls_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    chat_id: Mapped[int] = mapped_column(
        ForeignKey("advisor_chats.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[int] = mapped_column(
        ForeignKey("advisor_messages.id", ondelete="CASCADE"), index=True
    )
    llm_call_id: Mapped[int] = mapped_column(ForeignKey("advisor_llm_calls.id", ondelete="CASCADE"))
    call_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(100))  # builtin | specialist | mcp:<server>
    args: Mapped[dict[str, Any]] = mapped_column(JSONB)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))
    duration_ms: Mapped[int] = mapped_column(Integer)
    # Length of the message text when the call started, so the UI renders the row in place.
    text_offset: Mapped[int] = mapped_column(Integer, server_default="0")
    specialist: Mapped[str | None] = mapped_column(String(32))
    parent_call_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = _now()


class Chart(Base):
    """A PNG drawn by `run_python`; it lives and dies with its tool call."""

    __tablename__ = "advisor_charts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    tool_call_id: Mapped[int] = mapped_column(
        ForeignKey("advisor_tool_calls.id", ondelete="CASCADE"), unique=True
    )
    png: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[dt.datetime] = _now()
