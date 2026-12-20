"""Builds the corpus from `manifest.toml`: split acts into passages, embed, store by version."""

import datetime as dt
import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from coffer.knowledge.models import KnowledgeDocument, KnowledgePassage
from coffer.knowledge.service import Embedder

MAX_ARTICLE_CHARS = 1200  # longer articles are split on their paragraphs (ust.)
MAX_PASSAGE_CHARS = 3000  # a longer paragraph is cut on its points, to stay embeddable

_ARTICLE = re.compile(r"^Art\. (\d+[a-z]*)\.\s*(.*)$")
_PARAGRAPH = re.compile(r"^(\d+[a-z]*)\.\s")
_POINT = re.compile(r"^(\d+[a-z]*)\)\s")


def _cut_points(unit: str, lines: list[str]) -> list[tuple[str, list[str]]]:
    """One passage per run of lines up to MAX_PASSAGE_CHARS, labelled with its points."""
    chunks: list[list[str]] = [[]]
    for line in lines:
        if chunks[-1] and sum(map(len, chunks[-1])) + len(line) > MAX_PASSAGE_CHARS:
            chunks.append([])
        chunks[-1].append(line)
    if len(chunks) == 1:
        return [(unit, lines)]
    result = []
    for n, chunk in enumerate(chunks, 1):
        points = [m.group(1) for line in chunk if (m := _POINT.match(line))]
        if not points:
            result.append((f"{unit} (cz. {n})", chunk))
            continue
        span = points[0] if points[0] == points[-1] else f"{points[0]}–{points[-1]}"
        result.append((f"{unit} pkt {span}", chunk))
    return result


@dataclass(frozen=True)
class ActReport:
    act_key: str
    status: Literal["new", "updated", "unchanged"]
    versions_added: list[dt.date]
    passages: int


@dataclass
class RefreshReport:
    acts: list[ActReport] = field(default_factory=list)


def split_act(text: str) -> list[tuple[str, str]]:
    """(unit, text) passages of one act: an article, or its paragraphs when it is long."""
    articles: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if m := _ARTICLE.match(line):
            articles.append((m.group(1), [m.group(2)] if m.group(2) else []))
        elif articles and line.strip():
            articles[-1][1].append(line.strip())
    passages: list[tuple[str, str]] = []
    for number, lines in articles:
        unit = f"art. {number}"
        body = "\n".join(lines)
        if len(body) <= MAX_ARTICLE_CHARS:
            passages.append((unit, body))
            continue
        parts: list[tuple[str, list[str]]] = []
        for line in lines:
            if m := _PARAGRAPH.match(line):
                parts.append((f"{unit} ust. {m.group(1)}", [line]))
            elif parts:
                parts[-1][1].append(line)
            else:
                parts.append((unit, [line]))
        passages += [(u2, "\n".join(c)) for u, ls in parts for u2, c in _cut_points(u, ls)]
    return [(u, t) for u, t in passages if t]


def _embed_text(title: str, unit: str, text: str) -> str:
    return f"{title}, {unit}\n{text}"  # the prefix helps short passages to be found


def refresh(db: Session, embedder: Embedder, manifest_path: Path) -> RefreshReport:
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    report = RefreshReport()
    for act in manifest["acts"]:
        versions = sorted(act["versions"], key=lambda v: v["in_force_from"])
        added: list[dt.date] = []
        changed = False
        had_documents = bool(
            db.scalar(
                select(func.count())
                .select_from(KnowledgeDocument)
                .where(KnowledgeDocument.act_key == act["key"])
            )
        )
        for i, v in enumerate(versions):
            raw = (manifest_path.parent / v["file"]).read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            nxt = versions[i + 1]["in_force_from"] if i + 1 < len(versions) else None
            fields = {
                "title": act["title"],
                "dz_u_ref": v["dz_u_ref"],
                "in_force_from": v["in_force_from"],
                "in_force_to": v.get("in_force_to", nxt),
                "source_url": v["source_url"],
            }
            doc = db.scalar(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.act_key == act["key"],
                    KnowledgeDocument.version_date == v["version_date"],
                )
            )
            if doc is not None and doc.sha256 == digest:
                for k, value in fields.items():
                    setattr(doc, k, value)  # dates move when a newer version is added
                continue
            if doc is None:
                doc = KnowledgeDocument(
                    act_key=act["key"], version_date=v["version_date"], sha256=digest, **fields
                )
                db.add(doc)
                added.append(v["version_date"])
            else:
                db.execute(delete(KnowledgePassage).where(KnowledgePassage.document_id == doc.id))
                doc.sha256 = digest
                for k, value in fields.items():
                    setattr(doc, k, value)
            changed = True
            db.flush()
            passages = split_act(raw.decode("utf-8"))
            vectors = embedder.embed([_embed_text(act["title"], u, t) for u, t in passages])
            db.add_all(
                KnowledgePassage(document_id=doc.id, ord=n, unit=u, text=t, embedding=vec)
                for n, ((u, t), vec) in enumerate(zip(passages, vectors, strict=True))
            )
        db.commit()
        count = db.scalar(
            select(func.count())
            .select_from(KnowledgePassage)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgePassage.document_id)
            .where(KnowledgeDocument.act_key == act["key"])
        )
        state = "unchanged" if not changed else ("updated" if had_documents else "new")
        report.acts.append(ActReport(act["key"], state, added, count or 0))
    return report
