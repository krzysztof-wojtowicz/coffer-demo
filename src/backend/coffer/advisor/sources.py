"""The "Źródła" list of an answer, built from its internet tool calls (never from the text)."""

import datetime as dt
import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Source:
    url: str
    fetched_at: dt.date


def _http(value: Any) -> str | None:
    return value if isinstance(value, str) and value.startswith(("http://", "https://")) else None


def _returned(data: Any) -> list[str]:
    """URLs a tool handed back: its own `source_url` and the `url`/`link` of listed items."""
    urls: list[str] = []
    if isinstance(data, dict):
        urls += [u for k in ("source_url", "url", "link") if (u := _http(data.get(k)))]
        urls += [u for v in data.values() if isinstance(v, list) for u in _returned(v)]
    elif isinstance(data, list):
        urls += [u for v in data for u in _returned(v)]
    return urls


def collect(
    calls: Iterable[tuple[dict[str, Any], dict[str, Any], str, dt.date]],
) -> list[Source]:
    """`calls` are (args, result, status, date) of one answer's tool calls, in order.

    Pages the model read (a `url` argument) win; without any, what the tools returned is listed
    (news items, quote pages). Only calls whose result is marked as external content count.
    """
    read: dict[str, dt.date] = {}
    returned: dict[str, dt.date] = {}
    for args, result, status, day in calls:
        if status != "ok" or not result.get("external_content"):
            continue
        if url := _http(args.get("url")):
            read.setdefault(url, day)
        try:
            data = json.loads(result.get("text", ""))
        except (TypeError, ValueError):
            continue
        for url in _returned(data):
            returned.setdefault(url, day)
    return [Source(u, d) for u, d in (read or returned).items()]
