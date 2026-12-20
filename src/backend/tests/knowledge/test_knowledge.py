"""Knowledge base: corpus, search in force on a date, refresh. Sections follow
openspec/specs/legal-knowledge. A fake hashed bag-of-words embedder replaces Ollama; no network."""

import datetime as dt
import hashlib
import math
import re
import shutil
import socket
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from coffer.knowledge import ingest
from coffer.knowledge import service as knowledge

FIXTURES = Path(__file__).parent / "fixtures"
MANIFEST = FIXTURES / "manifest.toml"
DIM = 1024

PIT_TITLE = "Ustawa o podatku dochodowym od osób fizycznych"
OKI_QUERY = "osobiste konto inwestycyjne limit wpłat"
BELKA_QUERY = "podatek Belki od zysków kapitałowych dywidend"


class FakeEmbedder:
    """Deterministic 1024-dim hashed bag of words; counts the texts it embedded."""

    model = "fake-bge-m3"

    def __init__(self) -> None:
        self.embedded = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.embedded += len(texts)
        return [self._vec(t) for t in texts]

    @staticmethod
    def _vec(t: str) -> list[float]:
        v = [0.0] * DIM
        for w in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]


@pytest.fixture
def embedder(monkeypatch) -> FakeEmbedder:
    fake = FakeEmbedder()
    monkeypatch.setattr(knowledge, "get_embedder", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def _clean_knowledge(test_engine):
    """The knowledge tables are global (no user), so the shared cleanup does not touch them."""
    stmt = text("TRUNCATE knowledge_passages, knowledge_documents RESTART IDENTITY CASCADE")
    with test_engine.begin() as conn:
        conn.execute(stmt)
    yield
    with test_engine.begin() as conn:
        conn.execute(stmt)


@pytest.fixture
def corpus(db: Session, embedder: FakeEmbedder):
    report = ingest.refresh(db, embedder, MANIFEST)
    db.commit()
    return report


def _search(db: Session, embedder, query: str, as_of: dt.date, **kw):
    return knowledge.search(db, embedder, query, as_of, **kw)


def _copy_corpus(tmp_path: Path) -> Path:
    dest = tmp_path / "corpus"
    shutil.copytree(FIXTURES, dest)
    return dest / "manifest.toml"


NEW_PIT_VERSION = """
[[acts.versions]]
dz_u_ref = "Dz.U. 2026 poz. 500"
version_date = 2026-06-01
in_force_from = 2026-06-01
source_url = "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20260000500"
file = "acts/pit-2026-06-01.txt"
"""


def _add_new_pit_version(manifest: Path) -> None:
    """Insert a second PIT version right after the first one (before the IKE act)."""
    src = manifest.read_text()
    marker = '[[acts]]\nkey = "ike"'
    assert marker in src
    manifest.write_text(src.replace(marker, NEW_PIT_VERSION + "\n" + marker, 1))


def _by_key(report) -> dict:
    return {a.act_key: a for a in report.acts}


# --- Corpus of acts ---


def test_passage_metadata(db, embedder, corpus) -> None:
    passages = _search(db, embedder, BELKA_QUERY, dt.date(2026, 1, 1))
    art = [p for p in passages if p.act_key == "pit" and p.unit.startswith("art. 30a")]
    assert art, [p.unit for p in passages]
    p = art[0]
    assert p.act_title == PIT_TITLE
    assert p.dz_u_ref == "Dz.U. 2025 poz. 163"
    assert p.version_date == dt.date(2025, 2, 13)
    assert p.in_force_from == dt.date(2025, 2, 13)
    assert p.in_force_to is None
    assert p.source_url.startswith("https://isap.sejm.gov.pl/")
    assert "Belki" in p.text or "zryczałtowany" in p.text


def test_all_manifest_acts_are_ingested(corpus) -> None:
    assert set(_by_key(corpus)) == {"pit", "ike", "oki", "ppk"}
    assert all(a.passages > 0 for a in corpus.acts)


def test_passages_are_split_by_article(db, embedder, corpus) -> None:
    units = {
        p.unit.split(" ust.")[0]
        for p in _search(db, embedder, "podatek PIT-38", dt.date(2026, 1, 1))
    }
    assert "art. 30b" in units or "art. 30a" in units


# --- Search in force on a date ---


def test_act_not_yet_in_force_returns_no_oki_passage(db, embedder, corpus) -> None:
    passages = _search(db, embedder, OKI_QUERY, dt.date(2026, 12, 19))
    assert all(p.act_key != "oki" for p in passages)


def test_same_question_for_a_future_date_returns_oki_passages(db, embedder, corpus) -> None:
    passages = _search(db, embedder, OKI_QUERY, dt.date(2027, 3, 1))
    oki = [p for p in passages if p.act_key == "oki"]
    assert oki
    assert all(p.unit.startswith("art. ") for p in oki)
    assert all(p.in_force_from == dt.date(2027, 1, 1) for p in oki)
    assert oki[0].dz_u_ref == "Dz.U. 2026 poz. 1098"


def test_oki_is_in_force_on_its_first_day_but_not_the_day_before(db, embedder, corpus) -> None:
    before = _search(db, embedder, OKI_QUERY, dt.date(2026, 12, 31))
    first = _search(db, embedder, OKI_QUERY, dt.date(2027, 1, 1))
    assert all(p.act_key != "oki" for p in before)
    assert any(p.act_key == "oki" for p in first)


def test_search_returns_at_most_eight_passages(db, embedder, tmp_path) -> None:
    manifest = _copy_corpus(tmp_path)
    arts = "\n\n".join(
        f"Art. {n}.\nPodatek od zysku kapitałowego, reguła numer {n}." for n in range(1, 15)
    )
    (manifest.parent / "acts" / "ike.txt").write_text(arts)
    ingest.refresh(db, embedder, manifest)
    db.commit()
    assert len(_search(db, embedder, "podatek od zysku kapitałowego", dt.date(2026, 1, 1))) <= 8
    assert (
        len(_search(db, embedder, "podatek od zysku kapitałowego", dt.date(2026, 1, 1), limit=3))
        <= 3
    )


def test_search_on_an_empty_corpus_returns_nothing(db, embedder) -> None:
    assert _search(db, embedder, OKI_QUERY, dt.date(2027, 3, 1)) == []


def test_offline_search_still_returns_results(db, embedder, corpus, monkeypatch) -> None:
    real_getaddrinfo = socket.getaddrinfo
    attempts: list[str] = []

    def no_dns(host, *a, **kw):
        if host in ("localhost", "127.0.0.1", "::1", None) or str(host).startswith("/"):
            return real_getaddrinfo(host, *a, **kw)
        attempts.append(str(host))
        raise OSError("network is down")

    def no_http(self, request, **kw):
        attempts.append(str(request.url))
        raise httpx.ConnectError("network is down")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    monkeypatch.setattr(httpx.Client, "send", no_http)
    monkeypatch.setattr(httpx.AsyncClient, "send", no_http)
    passages = _search(db, embedder, BELKA_QUERY, dt.date(2026, 1, 1))
    assert any(p.act_key == "pit" for p in passages)
    assert attempts == []


# --- Corpus refresh ---


def test_first_refresh_reports_every_act_as_new(db, embedder) -> None:
    report = ingest.refresh(db, embedder, MANIFEST)
    db.commit()
    assert {a.status for a in report.acts} == {"new"}
    assert all(a.versions_added for a in report.acts)
    assert embedder.embedded > 0


def test_unchanged_sources_add_nothing_and_embed_nothing(db, embedder) -> None:
    ingest.refresh(db, embedder, MANIFEST)
    db.commit()
    before = embedder.embedded
    n_before = db.scalar(text("SELECT count(*) FROM knowledge_passages"))
    second = ingest.refresh(db, embedder, MANIFEST)
    db.commit()
    assert embedder.embedded == before
    assert {a.status for a in second.acts} == {"unchanged"}
    assert all(a.versions_added == [] for a in second.acts)
    assert db.scalar(text("SELECT count(*) FROM knowledge_passages")) == n_before


def test_new_version_of_an_act_is_added_and_old_one_stays_searchable(
    db, embedder, tmp_path
) -> None:
    manifest = _copy_corpus(tmp_path)
    ingest.refresh(db, embedder, manifest)
    db.commit()
    before = embedder.embedded
    _add_new_pit_version(manifest)
    report = ingest.refresh(db, embedder, manifest)
    db.commit()
    acts = _by_key(report)
    assert acts["pit"].versions_added == [dt.date(2026, 6, 1)]
    assert acts["pit"].status == "updated"
    assert acts["ike"].status == acts["oki"].status == acts["ppk"].status == "unchanged"
    assert 0 < embedder.embedded - before <= 10  # only the new version was embedded

    old = [
        p for p in _search(db, embedder, BELKA_QUERY, dt.date(2026, 5, 31)) if p.act_key == "pit"
    ]
    assert old and all(p.version_date == dt.date(2025, 2, 13) for p in old)
    assert all(p.in_force_to == dt.date(2026, 6, 1) for p in old)  # defaults to the next start
    assert any("19%" in p.text for p in old)

    new = [p for p in _search(db, embedder, BELKA_QUERY, dt.date(2026, 6, 1)) if p.act_key == "pit"]
    assert new and all(p.version_date == dt.date(2026, 6, 1) for p in new)
    assert any("20%" in p.text for p in new) and not any("19%" in p.text for p in new)
    assert new[0].dz_u_ref == "Dz.U. 2026 poz. 500"


def test_changed_text_of_a_version_is_rebuilt(db, embedder, tmp_path) -> None:
    manifest = _copy_corpus(tmp_path)
    ingest.refresh(db, embedder, manifest)
    db.commit()
    pit = manifest.parent / "acts" / "pit-2025-02-13.txt"
    pit.write_text(pit.read_text().replace("19%", "21%"))
    report = ingest.refresh(db, embedder, manifest)
    db.commit()
    acts = _by_key(report)
    assert acts["pit"].status == "updated" and acts["ike"].status == "unchanged"
    passages = [
        p for p in _search(db, embedder, BELKA_QUERY, dt.date(2026, 1, 1)) if p.act_key == "pit"
    ]
    assert any("21%" in p.text for p in passages) and not any("19%" in p.text for p in passages)
    # the version is replaced, not duplicated
    assert (
        db.scalar(
            text("SELECT count(*) FROM knowledge_documents WHERE version_date = '2025-02-13'")
        )
        == 1
    )


def test_explicit_in_force_to_in_the_manifest_ends_the_version(db, embedder, tmp_path) -> None:
    manifest = _copy_corpus(tmp_path)
    src = manifest.read_text().replace(
        "in_force_from = 2027-01-01", "in_force_from = 2027-01-01\nin_force_to = 2027-06-30"
    )
    manifest.write_text(src)
    ingest.refresh(db, embedder, manifest)
    db.commit()
    assert any(p.act_key == "oki" for p in _search(db, embedder, OKI_QUERY, dt.date(2027, 6, 29)))
    assert all(p.act_key != "oki" for p in _search(db, embedder, OKI_QUERY, dt.date(2027, 6, 30)))


# --- Knowledge base unavailable: status ---


def test_status_reports_missing_model_first(db, monkeypatch) -> None:
    monkeypatch.setattr(knowledge, "model_installed", lambda: False)
    s = knowledge.status(db)
    assert s.available is False and s.reason == "Zainstaluj model `bge-m3`"


def test_status_reports_an_empty_corpus(db, monkeypatch) -> None:
    monkeypatch.setattr(knowledge, "model_installed", lambda: True)
    s = knowledge.status(db)
    assert s.available is False and s.reason == "Uruchom `make knowledge`"


def test_status_is_available_with_model_and_corpus(db, corpus, monkeypatch) -> None:
    monkeypatch.setattr(knowledge, "model_installed", lambda: True)
    s = knowledge.status(db)
    assert s.available is True and s.reason is None


def test_missing_model_wins_over_an_empty_corpus(db, monkeypatch) -> None:
    monkeypatch.setattr(knowledge, "model_installed", lambda: False)
    assert knowledge.status(db).reason == "Zainstaluj model `bge-m3`"
