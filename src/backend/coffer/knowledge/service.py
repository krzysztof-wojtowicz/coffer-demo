"""Hybrid search (semantic + full-text) over the acts in force on a date, and availability."""

import datetime as dt
import re
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from coffer.core.config import get_settings
from coffer.knowledge.models import KnowledgeDocument, KnowledgePassage

CANDIDATES = 20  # per ranking, before fusion
RRF_K = 60
EMBED_BATCH = 32
EMBED_TIMEOUT_S = 120


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbedder:
    def __init__(self, url: str, model: str) -> None:
        self.url = url.rstrip("/")
        self.model = model

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), EMBED_BATCH):
            r = httpx.post(
                f"{self.url}/api/embed",
                json={"model": self.model, "input": texts[i : i + EMBED_BATCH]},
                timeout=EMBED_TIMEOUT_S,
            )
            r.raise_for_status()
            vectors += r.json()["embeddings"]
        return vectors


def get_embedder() -> Embedder:
    s = get_settings()
    return OllamaEmbedder(s.ollama_url, s.embed_model)


def model_installed() -> bool:
    s = get_settings()
    try:
        r = httpx.get(f"{s.ollama_url.rstrip('/')}/api/tags", timeout=5)
        r.raise_for_status()
        names = {m["name"] for m in r.json().get("models", [])}
    except (httpx.HTTPError, ValueError, KeyError):
        return False
    return s.embed_model in names or f"{s.embed_model}:latest" in names


@dataclass(frozen=True)
class Passage:
    act_key: str
    act_title: str
    dz_u_ref: str
    unit: str
    text: str
    version_date: dt.date
    in_force_from: dt.date
    in_force_to: dt.date | None
    source_url: str


@dataclass(frozen=True)
class KnowledgeStatus:
    available: bool
    reason: str | None


def status(db: Session) -> KnowledgeStatus:
    if not model_installed():
        return KnowledgeStatus(False, f"Zainstaluj model `{get_settings().embed_model}`")
    if db.scalar(select(func.count()).select_from(KnowledgePassage)) == 0:
        return KnowledgeStatus(False, "Uruchom `make knowledge`")
    return KnowledgeStatus(True, None)


def _tsquery(query: str) -> str | None:
    """OR of word prefixes: Polish inflection means exact words rarely match, and 'simple'
    has no stemmer. Prefixes of 5 letters catch most endings."""
    words = {w.lower()[:5] for w in re.findall(r"\w{3,}", query)}
    return " | ".join(f"{w}:*" for w in sorted(words)) or None


def search(
    db: Session, embedder: Embedder, query: str, as_of: dt.date, limit: int = 8
) -> list[Passage]:
    # Filter by date first so other versions never crowd out valid passages.
    in_force = (
        KnowledgeDocument.in_force_from <= as_of,
        or_(KnowledgeDocument.in_force_to.is_(None), as_of < KnowledgeDocument.in_force_to),
    )
    vector = embedder.embed([query])[0]
    base = (
        select(KnowledgePassage.id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgePassage.document_id)
        .where(*in_force)
    )
    semantic = db.scalars(
        base.order_by(KnowledgePassage.embedding.cosine_distance(vector)).limit(CANDIDATES)
    ).all()
    keyword: list[int] = []
    if tsq := _tsquery(query):
        q = func.to_tsquery("simple", tsq)
        keyword = list(
            db.scalars(
                base.where(KnowledgePassage.tsv.op("@@")(q))
                .order_by(func.ts_rank(KnowledgePassage.tsv, q).desc(), KnowledgePassage.id)
                .limit(CANDIDATES)
            )
        )
    score: dict[int, float] = {}
    for ranking in (semantic, keyword):
        for rank, pid in enumerate(ranking):
            score[pid] = score.get(pid, 0.0) + 1 / (RRF_K + rank + 1)
    top = sorted(score, key=lambda i: (-score[i], i))[:limit]
    if not top:
        return []
    rows = {
        p.id: (p, d)
        for p, d in db.execute(
            select(KnowledgePassage, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgePassage.document_id)
            .where(KnowledgePassage.id.in_(top))
        )
    }
    return [
        Passage(
            d.act_key,
            d.title,
            d.dz_u_ref,
            p.unit,
            p.text,
            d.version_date,
            d.in_force_from,
            d.in_force_to,
            d.source_url,
        )
        for p, d in (rows[i] for i in top)
    ]
