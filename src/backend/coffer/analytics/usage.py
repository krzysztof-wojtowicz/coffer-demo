"""Usage totals of an advisor chat: pure functions over plain rows."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class LlmCallUsage:
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_ms: int
    load_ms: int
    eval_ms: int


@dataclass(frozen=True)
class ToolCallUsage:
    name: str
    source: str
    status: str  # "ok" | "error"


@dataclass(frozen=True)
class ToolStat:
    name: str
    source: str
    calls: int
    failures: int


@dataclass(frozen=True)
class ChatUsage:
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    total_ms: int
    eval_ms: int
    tokens_per_second: Decimal | None  # completion tokens over generation time
    models: list[str]  # in order of first use
    tools: list[ToolStat]


def chat_usage(calls: Sequence[LlmCallUsage], tool_calls: Sequence[ToolCallUsage]) -> ChatUsage:
    completion = sum(c.completion_tokens for c in calls)
    eval_ms = sum(c.eval_ms for c in calls)
    tps = (
        (Decimal(completion) * 1000 / eval_ms).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if eval_ms > 0
        else None
    )
    totals: Counter[tuple[str, str]] = Counter()
    failures: Counter[tuple[str, str]] = Counter()
    for t in tool_calls:
        totals[(t.name, t.source)] += 1
        if t.status != "ok":
            failures[(t.name, t.source)] += 1
    return ChatUsage(
        llm_calls=len(calls),
        prompt_tokens=sum(c.prompt_tokens for c in calls),
        completion_tokens=completion,
        total_ms=sum(c.total_ms for c in calls),
        eval_ms=eval_ms,
        tokens_per_second=tps,
        models=list(dict.fromkeys(c.model for c in calls)),
        tools=[ToolStat(n, s, k, failures[(n, s)]) for (n, s), k in totals.items()],
    )
