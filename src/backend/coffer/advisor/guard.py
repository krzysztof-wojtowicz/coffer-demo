"""The privacy guard for tools that reach the internet (N03): pure checks, no DB, no I/O but DNS.

It stops literal leaks only: the user's identity, transaction descriptions and money amounts
seen in this answer. A paraphrase gets through; that is accepted and documented in the design.
"""

import html
import ipaddress
import json
import re
import socket
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any
from urllib.parse import unquote_plus, urlsplit

MAX_TEXT = 200
MAX_URL = 2000
MIN_AMOUNT = Decimal(10)
MIN_DESCRIPTION = 4
MIN_NAME = 3
DNS_TIMEOUT_S = 3.0
BARE_WHOLE_MIN = 1000  # smaller whole parts ("12" of 12.30) are too common in URLs and dates

PRIVACY = "Argumenty zawierają dane użytkownika"
LOCAL = "Adres sieci lokalnej"
TOO_LONG = "Argument jest zbyt długi"
BAD_URL = "Nieprawidłowy adres URL"

_URL_KEYS = {"url", "link", "href"}
# Money in the snapshot is always "<number> PLN"; dates and percentages are not amounts.
_PLN = re.compile(
    r"(?<![\d.,])(-?\d+(?: \d{3})*(?:[.,]\d+)?) ?(?:PLN|zł|zl|złotych|złote|złoty)\b", re.IGNORECASE
)
_PLAIN_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_NOT_MONEY = ("_pct", "_pp")  # shares and gaps in results are percentages, not amounts
_dns = ThreadPoolExecutor(max_workers=4, thread_name_prefix="guard-dns")


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""

    @property
    def blocked(self) -> bool:
        return not self.ok


OK = Verdict(True)


def _spaces(text: str) -> str:
    return text.replace("\u00a0", " ").replace("\u202f", " ")


def _norm(text: str) -> str:
    """Lower case, one kind of space, collapsed whitespace."""
    # NFKC folds fullwidth digits and "＠"; html.unescape turns "&#64;" into "@".
    folded = unicodedata.normalize("NFKC", html.unescape(text))
    return " ".join(_spaces(folded).lower().split())


def _spellings(amount: Decimal) -> set[str]:
    """How a model might write the amount: 4321.50, 4,321.50, 4.321,50, 4 321,50, 4321.5.

    The bare whole part ("4321" of 4321.50) counts only from 1000 up, or for a whole amount.
    """
    amount = abs(amount)
    whole, _, frac = f"{amount:f}".partition(".")
    frac = frac.rstrip("0")
    out: set[str] = set()
    for group in ("", " ", ",", "."):
        w = f"{int(whole):,}".replace(",", group)
        if not frac:
            out.add(w)
            continue
        if int(whole) >= BARE_WHOLE_MIN:
            out.add(w)
        for dec in ".,":
            if dec != group:
                out.add(f"{w}{dec}{frac}")
                if len(frac) == 1:
                    out.add(f"{w}{dec}{frac}0")
    return out


@dataclass
class Taint:
    """What this answer must not send out. Grows as user-data tool results arrive."""

    email: str | None = None
    display_name: str | None = None
    descriptions: list[str] = field(default_factory=list)  # transaction descriptions
    amounts: list[Decimal] = field(default_factory=list)  # money amounts, any sign

    def add_text(self, text: str) -> None:
        """Every "<number> PLN/zł" amount of free text (the snapshot, an analyst report)."""
        for match in _PLN.finditer(_spaces(text)):
            try:
                self.amounts.append(Decimal(match.group(1).replace(" ", "").replace(",", ".")))
            except InvalidOperation:
                continue

    def add_result(self, result: Any) -> None:
        """Descriptions and decimal-string amounts found anywhere in a user-data tool result."""
        if isinstance(result, dict):
            for key, value in result.items():
                if key == "description" and isinstance(value, str):
                    self.descriptions.append(value)
                elif key == "quantity" or key.endswith(_NOT_MONEY):
                    continue
                else:
                    self.add_result(value)
        elif isinstance(result, list):
            for value in result:
                self.add_result(value)
        elif isinstance(result, str) and _PLAIN_NUMBER.fullmatch(result):
            self.amounts.append(Decimal(result))

    def leaks_into(self, text: str, url: bool = False) -> bool:
        """Checks the text as written and URL-decoded ("jan%40x.pl", "Jan+Kowalski").

        In a URL, whole amounts under 1000 are not checked: "18" of 18.00 PLN is everywhere in
        dates and ids of news links.
        """
        variants = {_norm(text)}
        decoded = text
        for _ in range(2):  # also a double-encoded value
            decoded = unquote_plus(decoded)
            variants.add(_norm(decoded))
        return any(self._leaks_into(v, url) for v in variants)

    def _leaks_into(self, low: str, url: bool) -> bool:
        if self.email and len(self.email) >= MIN_NAME and _norm(self.email) in low:
            return True
        name = _norm(self.display_name or "")
        if len(name) >= MIN_NAME and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", low):
            return True
        if any(len(d) >= MIN_DESCRIPTION and d in low for d in map(_norm, self.descriptions)):
            return True
        big = {
            a
            for a in self.amounts
            if abs(a) >= MIN_AMOUNT
            and not (url and abs(a) < BARE_WHOLE_MIN and a == a.to_integral_value())
        }
        return any(_amount_pattern(a).search(low) for a in big)


@lru_cache(maxsize=512)
def _amount_pattern(amount: Decimal) -> re.Pattern[str]:
    spellings = sorted(_spellings(amount), key=len, reverse=True)
    forms = "|".join(re.escape(s) for s in spellings)
    # Whole-number boundaries: "4321" must not match inside "14321" or "4321.75".
    return re.compile(rf"(?<!\d)(?<!\d[.,])(?:{forms})(?!\d)(?![.,]\d)")


def _strings(value: Any, key: str = "") -> list[tuple[str, str]]:
    """Every string of the arguments as (key, text), nested values included."""
    if isinstance(value, str):
        return [(key, value)]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in _strings(v, str(k))]
    if isinstance(value, list | tuple):
        return [s for v in value for s in _strings(v, key)]
    if isinstance(value, bool) or value is None:
        return []
    return [(key, json.dumps(value))]  # numbers are checked as text too


def _is_url(key: str, text: str) -> bool:
    return key.lower() in _URL_KEYS or text.lower().startswith(("http://", "https://"))


def check_url(url: str) -> Verdict:
    """http(s) only, no credentials, and every address the host resolves to is public."""
    if len(url) > MAX_URL:
        return Verdict(False, TOO_LONG)
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
    except ValueError:
        return Verdict(False, BAD_URL)
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return Verdict(False, BAD_URL)
    try:
        future = _dns.submit(lambda: socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP))
        infos = future.result(DNS_TIMEOUT_S)
    except (OSError, FutureTimeout):
        return Verdict(False, BAD_URL)  # fail closed: an unresolvable host cannot be checked
    for info in infos:
        ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_unspecified:  # also 100.64/10 (CGNAT)
            return Verdict(False, LOCAL)
    return OK


def check_args(args: dict[str, Any], taint: Taint, network: bool = True) -> Verdict:
    """Leaks and length limits of one call's arguments; `network=False` tools are not checked.

    URLs are resolved separately (`check_url`), see `check_call`.
    """
    if not network:
        return OK
    texts = _strings(args)
    for key, text in texts:
        if taint.leaks_into(text, _is_url(key, text)):
            return Verdict(False, PRIVACY)
    for key, text in texts:
        if len(text) > (MAX_URL if _is_url(key, text) else MAX_TEXT):
            return Verdict(False, TOO_LONG)
    return OK


def check_call(args: dict[str, Any], taint: Taint, network: bool = True) -> Verdict:
    """Everything the loop checks before a tool call: `check_args`, then every URL argument."""
    verdict = check_args(args, taint, network)
    if verdict.blocked or not network:
        return verdict
    for key, text in _strings(args):
        if _is_url(key, text) and (verdict := check_url(text)).blocked:
            return verdict
    return OK
