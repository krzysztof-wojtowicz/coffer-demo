"""The specialists Stocky delegates to, and the `ask_*` tools that run them.

A specialist is one more `loop.run` over a fresh message list with a subset of the tools. It
never sees the chat history, and the explorer sees no user data at all (design D1, D2).
"""

import threading
import time
from collections.abc import Generator
from dataclasses import dataclass, replace
from typing import Any

from pydantic import BaseModel, Field

from coffer.advisor import guard, loop
from coffer.advisor.llm import LLM
from coffer.advisor.prompt import (
    ANALYST_PROMPT,
    CHARTS_DOWN,
    EXPLORER_PROMPT,
    LEGAL_PROMPT,
    with_snapshot,
)
from coffer.advisor.tools import REGISTRY, Tool, ToolContext, ToolError, ToolOutcome

MAX_DELEGATIONS = 3  # per answer
SPECIALIST_ROUNDS = 4  # tool rounds per delegation
MAX_REPORT_CHARS = 4000


@dataclass(frozen=True)
class Specialist:
    name: str
    label_pl: str  # what the panel and the advanced view call it
    working_pl: str  # what the delegation row says while it runs
    description: str  # shown to Stocky's model
    prompt: str
    builtin_tools: bool  # gets the built-in user-data tools
    mcp_tools: bool  # gets the MCP (market and web) tools
    snapshot: bool  # whether it gets the user's financial snapshot
    network_input: bool  # whether the task goes through the outbound privacy guard
    knowledge_tools: bool = False  # gets `search_law` (the legal knowledge base)
    sandbox_tools: bool = False  # gets `run_python` (charts from code)

    def gets(self, tool: Tool) -> bool:
        return (
            (self.builtin_tools and tool.source == "builtin")
            or (self.mcp_tools and tool.source.startswith("mcp:") and tool.network)
            or (self.knowledge_tools and tool.source == "knowledge")
            or (self.sandbox_tools and tool.source == "sandbox")
        )

    @property
    def tool_name(self) -> str:
        return f"ask_{self.name}"


SPECIALISTS = {
    s.name: s
    for s in (
        Specialist(
            "analyst",
            "Analityk",
            "Analityk analizuje dane…",
            "Specjalista od danych użytkownika: wydatki, transakcje, portfel, budżet, "
            "obliczenia. Opisz zadanie jednym samodzielnym zdaniem.",
            ANALYST_PROMPT,
            builtin_tools=True,
            mcp_tools=False,
            snapshot=True,
            network_input=False,
            sandbox_tools=True,
        ),
        Specialist(
            "explorer",
            "Eksplorator",
            "Eksplorator szuka w internecie…",
            "Specjalista od świata zewnętrznego: notowania, kursy walut, wiadomości, spółki. "
            "Zadanie ma być publiczne, bez kwot i danych użytkownika.",
            EXPLORER_PROMPT,
            builtin_tools=False,
            mcp_tools=True,
            snapshot=False,
            network_input=True,
        ),
        Specialist(
            "legal",
            "Doradca prawny",
            "Doradca prawny szuka w ustawach…",
            "Specjalista od przepisów: podatki (PIT, podatek Belki), IKE, IKZE, OKI, PPK. "
            "Opisz pytanie prawne jednym samodzielnym zdaniem, bez kwot i danych użytkownika.",
            LEGAL_PROMPT,
            builtin_tools=False,
            mcp_tools=False,
            snapshot=False,
            network_input=False,  # the knowledge base is local
            knowledge_tools=True,
        ),
    )
}


class _TaskParams(BaseModel):
    task: str = Field(min_length=1, max_length=2000, description="Zadanie dla specjalisty")


def _not_available(_ctx: ToolContext, _p: Any) -> dict[str, Any]:
    raise ToolError("Delegacja jest niedostępna")  # the loop handles delegations itself


# Stocky's registry: the delegations plus the two calculation tools (D1). The rest of the
# built-in data tools belong to the analyst.
COORDINATOR_BUILTINS = ("calculate", "savings_plan")
TOOLS: dict[str, Tool] = {
    s.tool_name: Tool(
        s.tool_name,
        s.working_pl,
        s.description,
        _TaskParams,
        _not_available,
        source="specialist",
        network=s.network_input,
        specialist=s.name,
    )
    for s in SPECIALISTS.values()
} | {n: REGISTRY[n] for n in COORDINATOR_BUILTINS}


def label_of(specialist: str) -> str:
    return SPECIALISTS[specialist].label_pl


def make_delegate(
    ctx: ToolContext,
    llm: LLM,
    registry: dict[str, Tool],
    snapshot: str,
    *,
    model: str,
    think: bool | None,
    num_ctx: int,
    cancel: threading.Event,
    taint: guard.Taint,
) -> loop.Delegate:
    """The delegation runner of one answer; it counts the delegations against the limit."""
    count = 0

    def delegate(name: str, task: str, call_id: str) -> Generator[loop.Event, None, ToolOutcome]:
        nonlocal count
        if count >= MAX_DELEGATIONS:
            error = "Limit delegacji w jednej odpowiedzi został osiągnięty. Odpowiedz sam."
            return ToolOutcome("blocked", {"error": error}, 0)
        count += 1
        spec = SPECIALISTS[name]
        started = time.monotonic()
        system = with_snapshot(spec.prompt, snapshot) if spec.snapshot else spec.prompt
        if spec.sandbox_tools and not any(t.source == "sandbox" for t in registry.values()):
            system += CHARTS_DOWN
        messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        tools = {n: t for n, t in registry.items() if spec.gets(t)}
        report, end = "", loop.Finished("failed")
        for event in loop.run(
            ctx,
            llm,
            tools,
            messages,
            model=model,
            think=think,
            num_ctx=num_ctx,
            max_rounds=SPECIALIST_ROUNDS,
            cancel=cancel,
            taint=taint,
        ):
            match event:
                case loop.TextDelta():
                    report += event.delta  # the report is for Stocky, not for the user
                case loop.ThinkingDelta():
                    pass
                case loop.Finished():
                    end = event
                case _:
                    if isinstance(event, loop.LlmCallEnded) and event.response["tool_calls"]:
                        report = ""  # text before a tool call is not the report
                    yield replace(event, specialist=name, parent_call_id=call_id)
        ms = int((time.monotonic() - started) * 1000)
        if end.status == "complete":
            if spec.snapshot:
                taint.add_text(report)  # a number the analyst derived stays out of the explorer
            result: dict[str, Any] = {"report": report.strip()[:MAX_REPORT_CHARS]}
            if spec.network_input:
                result["external_content"] = True  # web text: the untrusted-content rules apply
            return ToolOutcome("ok", result, ms)
        error = "Zatrzymano." if end.status == "stopped" else "Specjalista nie dokończył zadania."
        return ToolOutcome("error", {"error": error}, ms)

    return delegate
