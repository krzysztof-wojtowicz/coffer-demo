"""The "Podstawa prawna" list of an answer, built from its `search_law` calls, not its text."""

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

_CITE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")


@dataclass(frozen=True)
class LegalSource:
    act: str
    dz_u_ref: str
    unit: str
    version_date: dt.date
    source_url: str


def _cited(report: str) -> set[int]:
    return {int(n) for m in _CITE.findall(report) for n in re.split(r"[,;]\s*", m)}


def collect(calls: Iterable[tuple[str, dict[str, Any], str]]) -> list[LegalSource]:
    """`calls` are (tool name, result, status) of one answer's tool calls, in order.

    Only the passages the legal report cites by number ([n]); a report that cites none lists
    nothing (an answer without a source must not show loose passages). One entry
    per (act, unit, version date).
    """
    returned: dict[int, dict[str, Any]] = {}  # numbers are unique within an answer
    reports: list[str] = []
    for name, result, status in calls:
        if status != "ok":
            continue
        if name == "search_law":
            for p in result.get("passages", []):
                if isinstance(p, dict) and isinstance(p.get("n"), int):
                    returned.setdefault(p["n"], p)
        elif name == "ask_legal":
            reports.append(str(result.get("report", "")))
    cited = set().union(*map(_cited, reports)) if reports else set()
    chosen = [returned[n] for n in sorted(cited) if n in returned]
    found: dict[tuple[str, str, str], LegalSource] = {}
    for p in chosen:
        key = (p["act"], p["unit"], p["version_date"])
        found.setdefault(
            key,
            LegalSource(
                p["act"],
                p["dz_u_ref"],
                p["unit"],
                dt.date.fromisoformat(p["version_date"]),
                p["source_url"],
            ),
        )
    return list(found.values())
