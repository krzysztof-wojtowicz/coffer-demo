"""(Re)build the legal knowledge base from data/knowledge/manifest.toml (`make knowledge`)."""

from pathlib import Path

from coffer.core.db import SessionLocal
from coffer.knowledge import ingest, service

MANIFEST = Path(__file__).resolve().parents[4] / "data" / "knowledge" / "manifest.toml"


def main() -> None:
    with SessionLocal() as db:
        report = ingest.refresh(db, service.get_embedder(), MANIFEST)
    for a in report.acts:
        added = ", ".join(map(str, a.versions_added)) or "-"
        print(f"{a.act_key}: {a.status}, new versions: {added}, passages: {a.passages}")


if __name__ == "__main__":
    main()
