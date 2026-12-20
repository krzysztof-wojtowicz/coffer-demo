"""Global tables (no user data): the acts and their passages."""

import datetime as dt

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from coffer.core.db import Base

EMBEDDING_DIM = 1024


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = (UniqueConstraint("act_key", "version_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    act_key: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(300))
    dz_u_ref: Mapped[str] = mapped_column(String(64))
    version_date: Mapped[dt.date] = mapped_column(Date)
    in_force_from: Mapped[dt.date] = mapped_column(Date)
    in_force_to: Mapped[dt.date | None] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgePassage(Base):
    __tablename__ = "knowledge_passages"
    __table_args__ = (Index("ix_knowledge_passages_tsv", "tsv", postgresql_using="gin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True
    )
    ord: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    embedding = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    tsv = mapped_column(TSVECTOR, Computed("to_tsvector('simple', text)", persisted=True))
