"""The agent loop: one LLM call per round, tools run between rounds, events out."""

import json
import queue
import threading
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, replace
from typing import Any

from pydantic import ValidationError

from coffer.advisor import guard
from coffer.advisor.llm import LLM, ChatRequest, Chunk, Final, LLMError, Stats, ToolRequest
from coffer.advisor.prompt import FINAL_NOTE
from coffer.advisor.tools import Tool, ToolContext, ToolOutcome, call

CANCEL_POLL_S = 0.25  # how often a silent LLM call is checked for a stop request
_END = object()


@dataclass(frozen=True)
class ThinkingDelta:
    delta: str


@dataclass(frozen=True)
class TextDelta:
    delta: str


@dataclass(frozen=True)
class ToolStarted:
    call_id: str
    name: str
    label: str
    args: dict[str, Any]
    source: str
    specialist: str | None = None  # who made the call; None for the coordinator
    parent_call_id: str | None = None  # the delegation a specialist's call belongs to


@dataclass(frozen=True)
class ToolFinished:
    call_id: str
    name: str
    source: str
    args: dict[str, Any]
    status: str
    duration_ms: int
    result: dict[str, Any]
    specialist: str | None = None
    parent_call_id: str | None = None
    png: bytes | None = None  # a chart the call drew; saved with the call, not sent to the model


@dataclass(frozen=True)
class LlmCallEnded:
    """Emitted when an LLM call ends; tool events that follow belong to it."""

    seq: int
    request: dict[str, Any]
    response: dict[str, Any]
    stats: Stats
    status: str  # "ok" | "error"
    specialist: str | None = None
    parent_call_id: str | None = None


@dataclass(frozen=True)
class Finished:
    status: str  # "complete" | "stopped" | "failed"
    error: str | None = None


# Runs a delegation: yields the specialist's events and returns what the coordinator sees.
Delegate = Callable[[str, str, str], Generator["Event", None, ToolOutcome]]

Event = ThinkingDelta | TextDelta | ToolStarted | ToolFinished | LlmCallEnded | Finished


def run(
    ctx: ToolContext,
    llm: LLM,
    registry: dict[str, Tool],
    messages: list[dict[str, Any]],
    *,
    model: str,
    think: bool | None,
    num_ctx: int,
    max_rounds: int,
    cancel: threading.Event,
    taint: guard.Taint | None = None,
    delegate: Delegate | None = None,
    temperature: float | None = None,
) -> Generator[Event]:
    """Runs until the model answers in text only, `cancel` is set, or the LLM fails.

    `messages` is extended in place with the tool exchange of the answer. `taint` is what the
    privacy guard keeps out of internet tools; it grows with every user-data tool result.
    `delegate` runs the tools whose `specialist` is set (only the coordinator has those).
    """
    taint = guard.Taint() if taint is None else taint
    schemas = [t.schema() for t in registry.values()]
    for seq in range(1, max_rounds + 2):
        with_tools = seq <= max_rounds  # the extra last call asks for the final answer
        request = ChatRequest(
            model,
            [*messages] if with_tools else [*messages, {"role": "system", "content": FINAL_NOTE}],
            schemas if with_tools else [],
            think,
            num_ctx,
            temperature,
        )
        text, thinking = "", ""
        final = Final()
        error: str | None = None
        abandoned = threading.Event()
        items: queue.Queue[Any] = queue.Queue()
        threading.Thread(
            target=_pump, args=(llm.chat(request), items, abandoned), daemon=True
        ).start()
        try:
            while True:
                try:
                    item = items.get(timeout=CANCEL_POLL_S)
                except queue.Empty:
                    if cancel.is_set():
                        break
                    continue
                if item is _END or cancel.is_set():
                    break
                if isinstance(item, LLMError):
                    error = str(item)
                    break
                if isinstance(item, BaseException):
                    raise item
                if item.thinking:
                    thinking += item.thinking
                    yield ThinkingDelta(item.thinking)
                if item.text:
                    text += item.text
                    yield TextDelta(item.text)
                if item.final:
                    final = item.final
        finally:
            abandoned.set()
            llm.abort(request)  # unblocks the worker if it is waiting on a silent LLM
        final = Final([replace(c, args=_args(c.args)) for c in final.tool_calls], final.stats)
        response: dict[str, Any] = {
            "content": text,
            "thinking": thinking,
            "tool_calls": [{"name": c.name, "arguments": c.args} for c in final.tool_calls],
            "stats": final.stats.__dict__,
        }
        if error:
            response["error"] = error
        yield LlmCallEnded(seq, request.body(), response, final.stats, "error" if error else "ok")
        if error:
            yield Finished("failed", error)
            return
        if cancel.is_set():
            yield Finished("stopped")
            return
        if not final.tool_calls or not with_tools:
            yield Finished("complete")
            return
        messages.append(
            {
                "role": "assistant",
                "content": text,
                "tool_calls": [
                    {"function": {"name": c.name, "arguments": c.args}} for c in final.tool_calls
                ],
            }
        )
        for requested in final.tool_calls:
            if cancel.is_set():
                yield Finished("stopped")
                return
            yield from _run_tool(ctx, registry, requested, messages, taint, delegate)
        if cancel.is_set():  # a stopped delegation must not start another LLM call
            yield Finished("stopped")
            return
    yield Finished("complete")  # unreachable: the last round has no tools


def _args(raw: Any) -> dict[str, Any]:
    """Tool arguments are always a dict; anything else becomes {} so validation reports it."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _pump(stream: Generator[Chunk], items: queue.Queue[Any], abandoned: threading.Event) -> None:
    """Reads the LLM stream in a worker so the loop can notice `cancel` while it is silent."""
    try:
        for chunk in stream:
            if abandoned.is_set():
                break
            items.put(chunk)
    except BaseException as exc:  # handed to the loop, which decides what to do with it
        items.put(exc)
    finally:
        stream.close()
        items.put(_END)


def _run_tool(
    ctx: ToolContext,
    registry: dict[str, Tool],
    requested: ToolRequest,
    messages: list[dict[str, Any]],
    taint: guard.Taint,
    delegate: Delegate | None,
) -> Iterator[Event]:
    tool = registry.get(requested.name)
    source = tool.source if tool else "builtin"
    label = tool.label_pl if tool else requested.name
    yield ToolStarted(requested.call_id, requested.name, label, requested.args, source)
    verdict = guard.check_call(requested.args, taint, bool(tool and tool.network))
    if verdict.blocked:  # never reaches the server; the model gets the reason and can rephrase
        outcome = ToolOutcome("blocked", {"error": "blocked", "reason": verdict.reason}, 0)
    else:
        outcome = yield from _execute(ctx, registry, requested, delegate)
        if source == "builtin" and outcome.full is not None and requested.name != "get_quote":
            taint.add_result(outcome.full)  # uncut: a truncated result still shows the model data
    yield ToolFinished(
        requested.call_id,
        requested.name,
        source,
        requested.args,
        outcome.status,
        outcome.duration_ms,
        outcome.result,
        png=outcome.png,
    )
    messages.append(
        {
            "role": "tool",
            "tool_name": requested.name,
            "content": json.dumps(outcome.result, ensure_ascii=False),
        }
    )


def _execute(
    ctx: ToolContext,
    registry: dict[str, Tool],
    requested: ToolRequest,
    delegate: Delegate | None,
) -> Generator[Event, None, ToolOutcome]:
    tool = registry.get(requested.name)
    if tool is None or not tool.specialist or delegate is None:
        return call(registry, ctx, requested.name, requested.args)
    try:
        task = tool.params.model_validate(requested.args).task  # type: ignore[attr-defined]
    except ValidationError:
        return call(registry, ctx, requested.name, requested.args)  # reports the bad arguments
    return (yield from delegate(tool.specialist, task, requested.call_id))
