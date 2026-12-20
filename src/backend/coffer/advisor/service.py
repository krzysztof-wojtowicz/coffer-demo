from collections.abc import Iterator
from dataclasses import asdict, dataclass
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from coffer.accounts import service as accounts
from coffer.advisor import guard, legal_sources, loop, mcp, runs, sandbox, sources, specialists
from coffer.advisor.llm import LLM, LLMUnavailable, ModelInfo
from coffer.advisor.models import Chart, Chat, LlmCall, Message, ToolCall
from coffer.advisor.prompt import (
    COORDINATOR_PROMPT,
    KNOWLEDGE_DOWN,
    PROMPT_VERSION,
    build_messages,
    with_snapshot,
)
from coffer.advisor.schemas import (
    AdvancedOut,
    ChatDetailOut,
    ChatOut,
    ChatPatch,
    LegalSourceOut,
    LlmCallOut,
    McpServerOut,
    MessageOut,
    ModelOut,
    SendIn,
    SourceOut,
    SpecialistInfoOut,
    StatusOut,
    ToolCallOut,
    ToolInfoOut,
    UsageOut,
)
from coffer.advisor.snapshot import build as build_snapshot
from coffer.advisor.tools import KNOWLEDGE_TOOLS, REGISTRY, SANDBOX_TOOLS, ToolContext
from coffer.analytics.usage import LlmCallUsage, ToolCallUsage, chat_usage
from coffer.core.clock import today
from coffer.core.config import get_settings
from coffer.core.db import get_owned
from coffer.knowledge import service as knowledge

COORDINATOR_TEMPERATURE = 0.2  # steadier tool choice for the small local model
NOT_FOUND = "Nie znaleziono czatu."
BUSY = "Stocky wciąż odpowiada. Poczekaj albo zatrzymaj odpowiedź."
OFFLINE = "Stocky jest offline. Uruchom Ollamę (`ollama serve`) i odśwież stronę."
NO_MODEL = "Brak modelu obsługującego narzędzia. Zainstaluj np. `ollama pull qwen3:8b`."
FAILED = "Stocky nie mógł dokończyć odpowiedzi. Spróbuj ponownie."
UNKNOWN_MODEL = "Wybrany model jest niedostępny"
TITLE_LENGTH = 60


class AdvisorError(Exception):
    """A request refused before streaming; the router turns it into an HTTP error."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def title_from(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= TITLE_LENGTH else title[:TITLE_LENGTH] + "…"


def _models(llm: LLM) -> list[ModelInfo]:
    try:
        models = llm.models()
    except LLMUnavailable as exc:
        raise AdvisorError(503, OFFLINE) from exc
    if not models:
        raise AdvisorError(503, NO_MODEL)
    return models


def _default_model(models: list[ModelInfo]) -> ModelInfo:
    wanted = get_settings().ollama_model
    return next((m for m in models if m.name == wanted), models[0])


def status(llm: LLM, db: Session) -> StatusOut:
    hub = mcp.current_hub()
    servers = hub.status() if hub else []
    law = knowledge.status(db)
    box = sandbox.status()
    tools = {
        "mcp_servers": [
            McpServerOut(
                name=s.name,
                status=s.status,
                tools=[ToolInfoOut(name=n, label=label) for n, label in s.tools],
            )
            for s in servers
        ],
        "builtin_tools": [ToolInfoOut(name=t.name, label=t.label_pl) for t in REGISTRY.values()],
        "specialists": [
            SpecialistInfoOut(
                name=sp.name,
                label=sp.label_pl,
                status="unavailable" if sp.name == "legal" and not law.available else "available",
                reason=None if sp.name != "legal" else law.reason,
                tools=[
                    *(
                        ToolInfoOut(name=t.name, label=t.label_pl)
                        for t in REGISTRY.values()
                        if sp.gets(t)
                    ),
                    *(
                        ToolInfoOut(name=t.name, label=t.label_pl)
                        for t in KNOWLEDGE_TOOLS.values()
                        if sp.gets(t)
                    ),
                    *(
                        ToolInfoOut(
                            name=t.name,
                            label=t.label_pl,
                            status="available" if box.available else "unavailable",
                            reason=box.reason,
                        )
                        for t in SANDBOX_TOOLS.values()
                        if sp.gets(t)
                    ),
                    *(
                        ToolInfoOut(name=n, label=label)
                        for srv in servers
                        for n, label in srv.tools
                        if sp.mcp_tools
                    ),
                ],
            )
            for sp in specialists.SPECIALISTS.values()
        ],
    }
    try:
        models = _models(llm)
    except AdvisorError as exc:
        return StatusOut(available=False, error=exc.message, models=[], default_model=None, **tools)
    return StatusOut(
        available=True,
        error=None,
        models=[ModelOut(name=m.name, thinking=m.thinking) for m in models],
        default_model=_default_model(models).name,
        **tools,
    )


# ---- chats ----


def list_chats(db: Session, user_id: int) -> list[ChatOut]:
    rows = db.scalars(
        select(Chat).where(Chat.user_id == user_id).order_by(Chat.updated_at.desc(), Chat.id.desc())
    )
    return [_chat_out(c) for c in rows]


def _chat_out(chat: Chat) -> ChatOut:
    out = ChatOut.model_validate(chat)
    out.running = runs.is_running(chat.user_id, chat.id)
    return out


def _tool_call_out(row: ToolCall, charts: dict[int, int]) -> ToolCallOut:
    tool = (
        REGISTRY.get(row.name)
        or KNOWLEDGE_TOOLS.get(row.name)
        or SANDBOX_TOOLS.get(row.name)
        or specialists.TOOLS.get(row.name)
    )
    label = tool.label_pl if tool else mcp.label_for(row.name) or row.name
    return ToolCallOut(
        id=row.id,
        message_id=row.message_id,
        llm_call_id=row.llm_call_id,
        call_id=row.call_id,
        name=row.name,
        label=label,
        source=row.source,
        args=row.args,
        result=row.result,
        status=row.status,
        duration_ms=row.duration_ms,
        text_offset=row.text_offset,
        specialist=row.specialist,
        parent_call_id=row.parent_call_id,
        chart_id=charts.get(row.id),
        created_at=row.created_at,
    )


def _delegated_to(tool_name: str) -> str | None:
    tool = specialists.TOOLS.get(tool_name)
    return tool.specialist if tool else None


def _chart_ids(db: Session, chat_id: int) -> dict[int, int]:
    """Tool call id -> chart id for the chat (no PNG bytes are loaded)."""
    rows = db.execute(
        select(Chart.tool_call_id, Chart.id)
        .join(ToolCall, ToolCall.id == Chart.tool_call_id)
        .where(ToolCall.chat_id == chat_id)
    )
    return {t: c for t, c in rows}


def chart_png(db: Session, user_id: int, chart_id: int) -> bytes | None:
    return db.scalar(select(Chart.png).where(Chart.id == chart_id, Chart.user_id == user_id))


def _tool_calls(db: Session, chat_id: int) -> list[ToolCall]:
    return list(
        db.scalars(select(ToolCall).where(ToolCall.chat_id == chat_id).order_by(ToolCall.id))
    )


def owns(db: Session, user_id: int, chat_id: int) -> bool:
    return get_owned(db, Chat, user_id, chat_id) is not None


def get_chat(db: Session, user_id: int, chat_id: int) -> ChatDetailOut | None:
    chat = get_owned(db, Chat, user_id, chat_id)
    if chat is None:
        return None
    by_message: dict[int, list[ToolCallOut]] = {}
    charts = _chart_ids(db, chat_id)
    for row in _tool_calls(db, chat_id):
        by_message.setdefault(row.message_id, []).append(_tool_call_out(row, charts))
    messages = db.scalars(select(Message).where(Message.chat_id == chat_id).order_by(Message.seq))
    return ChatDetailOut(
        **_chat_out(chat).model_dump(),
        messages=[
            MessageOut.model_validate(m).model_copy(
                update={
                    "tool_calls": by_message.get(m.id, []),
                    "sources": _sources_out(
                        sources.collect(
                            (t.args, t.result, t.status, _local_date(t.created_at))
                            for t in by_message.get(m.id, [])
                        )
                    ),
                    "legal_sources": _legal_out(
                        legal_sources.collect(
                            (t.name, t.result, t.status) for t in by_message.get(m.id, [])
                        )
                    ),
                }
            )
            for m in messages
        ],
    )


def _local_date(moment: Any) -> Any:
    """The app's local date, as `ctx.today` is when the answer is live."""
    return moment.astimezone(ZoneInfo(get_settings().timezone)).date()


def _sources_out(found: list[sources.Source]) -> list[SourceOut]:
    return [SourceOut(url=s.url, fetched_at=s.fetched_at) for s in found]


def _legal_out(found: list[legal_sources.LegalSource]) -> list[LegalSourceOut]:
    return [LegalSourceOut(**asdict(s)) for s in found]


def patch_chat(db: Session, user_id: int, chat_id: int, data: ChatPatch) -> ChatOut | None:
    chat = get_owned(db, Chat, user_id, chat_id)
    if chat is None:
        return None
    if data.title is not None:
        chat.title = data.title
    if data.model is not None:
        chat.model = data.model
    if data.thinking is not None:
        chat.thinking = data.thinking
    db.commit()
    db.refresh(chat)
    return _chat_out(chat)


def delete_chat(db: Session, user_id: int, chat_id: int) -> bool:
    chat = get_owned(db, Chat, user_id, chat_id)
    if chat is None:
        return False
    db.execute(delete(Chat).where(Chat.id == chat_id))
    db.commit()
    return True


def advanced(db: Session, user_id: int, chat_id: int) -> AdvancedOut | None:
    if get_owned(db, Chat, user_id, chat_id) is None:
        return None
    calls = list(db.scalars(select(LlmCall).where(LlmCall.chat_id == chat_id).order_by(LlmCall.id)))
    tools = _tool_calls(db, chat_id)
    charts = _chart_ids(db, chat_id)
    usage = chat_usage(
        [
            LlmCallUsage(
                c.model,
                c.prompt_tokens,
                c.completion_tokens,
                c.total_ms,
                c.load_ms,
                c.eval_ms,
                c.specialist,
            )
            for c in calls
        ],
        [ToolCallUsage(t.name, t.source, t.status, _delegated_to(t.name)) for t in tools],
    )
    return AdvancedOut(
        usage=UsageOut(**asdict(usage)),
        llm_calls=[LlmCallOut.model_validate(c) for c in calls],
        tool_calls=[_tool_call_out(t, charts) for t in tools],
    )


# ---- sending ----


@dataclass(frozen=True)
class SendPlan:
    model: str
    think: bool | None  # what to ask the model; None when it has no thinking switch
    handle: runs.RunHandle  # the claimed run; the caller must release it with `runs.finish`


def check_send(db: Session, user_id: int, body: SendIn, llm: LLM) -> SendPlan:
    """Every refusal that must happen before the stream starts (404, 409, 503, 422)."""
    chat = None
    if body.chat_id is not None:
        chat = get_owned(db, Chat, user_id, body.chat_id)
        if chat is None:
            raise AdvisorError(404, NOT_FOUND)
    models = _models(llm)
    by_name = {m.name: m for m in models}
    wanted = body.model or (chat.model if chat else None)
    if body.model and body.model not in by_name:
        raise AdvisorError(422, UNKNOWN_MODEL)
    info = by_name.get(wanted) if wanted else None
    info = info or _default_model(models)
    thinking = body.thinking if body.thinking is not None else bool(chat and chat.thinking)
    handle = runs.start(user_id)
    if handle is None:
        raise AdvisorError(409, BUSY)
    return SendPlan(info.name, thinking if info.thinking else None, handle)


def check_model(llm: LLM, model: str) -> None:
    if model not in {m.name for m in _models(llm)}:
        raise AdvisorError(422, UNKNOWN_MODEL)


def clean(value: Any) -> Any:
    """Drops NUL characters, which PostgreSQL text and JSONB reject."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def _history(db: Session, chat_id: int) -> list[tuple[str, str]]:
    rows = db.execute(
        select(Message.role, Message.content)
        .where(Message.chat_id == chat_id, Message.content != "")
        .order_by(Message.seq)
    )
    return [(role, content) for role, content in rows]


def stream(
    factory: sessionmaker[Session], llm: LLM, user_id: int, body: SendIn, plan: SendPlan
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Runs one answer and yields (event, data) pairs for the SSE stream.

    Opens short DB sessions only, never one that spans an LLM call (design D8). Whatever
    happens (stop, disconnect, failure) the assistant message ends up saved.
    """
    handle = plan.handle
    settings = get_settings()
    ctx = ToolContext(user_id, today(), factory)
    state = {"assistant_id": 0, "chat_id": 0, "status": "stopped", "done": False}
    text, thinking = "", ""
    offsets: dict[str, int] = {}
    llm_ids: dict[str | None, int] = {}  # latest LLM call per delegation (None: Stocky)
    llm_seq = 0
    tokens = [0, 0]
    finished: list[tuple[dict[str, Any], dict[str, Any], str, Any]] = []
    law_calls: list[tuple[str, dict[str, Any], str]] = []

    def finalize() -> None:
        if state["done"] or not state["assistant_id"]:
            return
        state["done"] = True
        with factory() as db:
            message = db.get(Message, state["assistant_id"])
            if message is not None:
                message.content, message.thinking = clean(text), clean(thinking) or None
                message.status = state["status"]
            db.execute(
                update(Chat).where(Chat.id == state["chat_id"]).values(updated_at=func.now())
            )
            db.commit()

    events = None
    try:
        with factory() as db:
            chat = get_owned(db, Chat, user_id, body.chat_id) if body.chat_id else None
            if chat is None:
                chat = Chat(
                    user_id=user_id,
                    title=title_from(body.content),
                    model=plan.model,
                    thinking=False,
                )
                db.add(chat)
            chat.model = plan.model
            if body.thinking is not None:
                chat.thinking = body.thinking
            db.flush()
            seq = db.scalar(select(func.max(Message.seq)).where(Message.chat_id == chat.id)) or 0
            history = _history(db, chat.id)
            user_msg = Message(
                user_id=user_id, chat_id=chat.id, seq=seq + 1, role="user", content=body.content
            )
            assistant = Message(
                user_id=user_id, chat_id=chat.id, seq=seq + 2, role="assistant", status="streaming"
            )
            db.add_all([user_msg, assistant])
            db.commit()
            state["assistant_id"], state["chat_id"] = assistant.id, chat.id
            title, user_msg_id = chat.title, user_msg.id
        handle.chat_id = state["chat_id"]
        yield "chat", {"chat_id": state["chat_id"], "title": title}
        yield "user_message", {"id": user_msg_id}

        with factory() as db:
            snapshot = build_snapshot(db, user_id, ctx.today)
        # may wait briefly for MCP servers that are still starting
        registry = mcp.registry() | KNOWLEDGE_TOOLS
        if sandbox.status().available:
            registry |= SANDBOX_TOOLS
        with factory() as db:
            law_up = knowledge.status(db).available
        # Stocky is not offered a specialist whose knowledge base is missing (design D8).
        coordinator_tools = {
            n: t for n, t in specialists.TOOLS.items() if law_up or n != "ask_legal"
        }
        taint = guard.Taint()
        taint.add_text(snapshot)
        with factory() as db:
            taint.email, taint.display_name = accounts.identity(db, user_id) or (None, None)
        schemas = [t.schema() for t in coordinator_tools.values()]
        messages = build_messages(
            with_snapshot(COORDINATOR_PROMPT + ("" if law_up else KNOWLEDGE_DOWN), snapshot),
            history,
            body.content,
            schemas,
            settings.ollama_num_ctx,
        )
        events = loop.run(
            ctx,
            llm,
            coordinator_tools,
            messages,
            model=plan.model,
            think=plan.think,
            num_ctx=settings.ollama_num_ctx,
            max_rounds=settings.advisor_max_tool_rounds,
            cancel=handle.cancel,
            temperature=COORDINATOR_TEMPERATURE,
            taint=taint,
            delegate=specialists.make_delegate(
                ctx,
                llm,
                registry,
                snapshot,
                model=plan.model,
                think=plan.think,
                num_ctx=settings.ollama_num_ctx,
                cancel=handle.cancel,
                taint=taint,
            ),
        )
        for event in events:
            match event:
                case loop.ThinkingDelta():
                    thinking += event.delta
                    yield "thinking", {"delta": event.delta}
                case loop.TextDelta():
                    text += event.delta
                    yield "text", {"delta": event.delta}
                case loop.ToolStarted():
                    offsets[event.call_id] = len(text)
                    yield (
                        "tool_call",
                        {
                            "call_id": event.call_id,
                            "name": event.name,
                            "label": event.label,
                            "args": event.args,
                            "source": event.source,
                            "specialist": event.specialist,
                            "parent_call_id": event.parent_call_id,
                        },
                    )
                case loop.LlmCallEnded():
                    llm_seq += 1  # the specialists' own rounds restart at 1: number them here
                    llm_ids[event.parent_call_id] = _save_llm_call(
                        factory, user_id, state, plan.model, llm_seq, event
                    )
                    tokens[0] += event.stats.prompt_tokens
                    tokens[1] += event.stats.completion_tokens
                case loop.ToolFinished():
                    chart_id = _save_tool_call(
                        factory,
                        user_id,
                        state,
                        llm_ids.get(event.parent_call_id, 0),
                        offsets[event.call_id],
                        event,
                    )
                    finished.append((event.args, event.result, event.status, ctx.today))
                    law_calls.append((event.name, event.result, event.status))
                    yield (
                        "tool_result",
                        {
                            "call_id": event.call_id,
                            "status": event.status,
                            "duration_ms": event.duration_ms,
                            "result": event.result,
                            "specialist": event.specialist,
                            "parent_call_id": event.parent_call_id,
                            "chart_id": chart_id,
                        },
                    )
                case loop.Finished():
                    state["status"] = event.status
                    if event.status == "failed":
                        yield "error", {"message": FAILED}
    except GeneratorExit:  # the client went away
        raise
    except Exception:
        state["status"] = "failed"
        finalize()
        yield "error", {"message": FAILED}
    else:
        finalize()
        yield (
            "done",
            {
                "message_id": state["assistant_id"],
                "status": state["status"],
                "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]},
                "sources": [
                    s.model_dump(mode="json") for s in _sources_out(sources.collect(finished))
                ],
                "legal_sources": [
                    s.model_dump(mode="json") for s in _legal_out(legal_sources.collect(law_calls))
                ],
            },
        )
    finally:
        if events is not None:
            events.close()
        finalize()
        runs.finish(user_id, handle)


def _save_llm_call(
    factory: sessionmaker[Session],
    user_id: int,
    state: dict[str, Any],
    model: str,
    seq: int,
    e: loop.LlmCallEnded,
) -> int:
    with factory() as db:
        row = LlmCall(
            user_id=user_id,
            chat_id=state["chat_id"],
            message_id=state["assistant_id"],
            seq=seq,
            model=model,
            prompt_version=PROMPT_VERSION,
            request=clean(e.request),
            response=clean(e.response),
            prompt_tokens=e.stats.prompt_tokens,
            completion_tokens=e.stats.completion_tokens,
            total_ms=e.stats.total_ms,
            load_ms=e.stats.load_ms,
            eval_ms=e.stats.eval_ms,
            status=e.status,
            specialist=e.specialist,
            parent_call_id=e.parent_call_id,
        )
        db.add(row)
        db.commit()
        return row.id


def _save_tool_call(
    factory: sessionmaker[Session],
    user_id: int,
    state: dict[str, Any],
    llm_call_id: int,
    offset: int,
    e: loop.ToolFinished,
) -> int | None:
    """Stores the call (and its chart in the same transaction); returns the chart id."""
    with factory() as db:
        row = ToolCall(
            user_id=user_id,
            chat_id=state["chat_id"],
            message_id=state["assistant_id"],
            llm_call_id=llm_call_id,
            call_id=clean(e.call_id)[:64],
            name=clean(e.name)[:100],
            source=e.source,
            args=clean(e.args),
            result=clean(e.result),
            status=e.status,
            duration_ms=e.duration_ms,
            text_offset=offset,
            specialist=e.specialist,
            parent_call_id=e.parent_call_id,
        )
        db.add(row)
        chart = None
        if e.png:
            db.flush()
            chart = Chart(user_id=user_id, tool_call_id=row.id, png=e.png)
            db.add(chart)
        db.commit()
        return chart.id if chart else None
