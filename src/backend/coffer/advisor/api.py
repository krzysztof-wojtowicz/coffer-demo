import json
import threading
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from coffer.accounts.deps import CurrentUser
from coffer.advisor import runs, service
from coffer.advisor.llm import LLM, get_llm
from coffer.advisor.schemas import (
    AdvancedOut,
    ChatDetailOut,
    ChatOut,
    ChatPatch,
    SendIn,
    StatusOut,
)
from coffer.core.db import DbSession, SessionFactory

router = APIRouter(prefix="/api/advisor", tags=["advisor"])

LlmDep = Annotated[LLM, Depends(get_llm)]


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail=service.NOT_FOUND)


def _sse(events: Iterator[tuple[str, dict[str, Any]]], started: threading.Event) -> Iterator[str]:
    started.set()  # from here on the generator releases the run itself
    for name, data in events:
        yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _release_unstarted(started: threading.Event, user_id: int, handle: runs.RunHandle) -> None:
    if not started.is_set():
        runs.finish(user_id, handle)


@router.get("/status", response_model=StatusOut)
def get_status(user: CurrentUser, llm: LlmDep, db: DbSession) -> StatusOut:
    return service.status(llm, db)


@router.get(
    "/charts/{chart_id}", response_class=Response, responses={200: {"content": {"image/png": {}}}}
)
def get_chart(chart_id: int, user: CurrentUser, db: DbSession) -> Response:
    png = service.chart_png(db, user.id, chart_id)
    if png is None:
        raise _not_found()
    return Response(
        png,
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/chats", response_model=list[ChatOut])
def list_chats(user: CurrentUser, db: DbSession) -> list[ChatOut]:
    return service.list_chats(db, user.id)


@router.get("/chats/{chat_id}", response_model=ChatDetailOut)
def get_chat(chat_id: int, user: CurrentUser, db: DbSession) -> ChatDetailOut:
    chat = service.get_chat(db, user.id, chat_id)
    if chat is None:
        raise _not_found()
    return chat


@router.patch("/chats/{chat_id}", response_model=ChatOut)
def patch_chat(
    chat_id: int, data: ChatPatch, user: CurrentUser, db: DbSession, llm: LlmDep
) -> ChatOut:
    if data.model is not None and service.owns(db, user.id, chat_id):
        try:
            service.check_model(llm, data.model)
        except service.AdvisorError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    chat = service.patch_chat(db, user.id, chat_id, data)
    if chat is None:
        raise _not_found()
    return chat


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: int, user: CurrentUser, db: DbSession) -> Response:
    if not service.delete_chat(db, user.id, chat_id):
        raise _not_found()
    return Response(status_code=204)


@router.post("/chats/{chat_id}/stop", status_code=204)
def stop_chat(chat_id: int, user: CurrentUser, db: DbSession) -> Response:
    if not service.owns(db, user.id, chat_id):
        raise _not_found()
    runs.stop(user.id, chat_id)
    return Response(status_code=204)


@router.get("/chats/{chat_id}/advanced", response_model=AdvancedOut)
def get_advanced(chat_id: int, user: CurrentUser, db: DbSession) -> AdvancedOut:
    result = service.advanced(db, user.id, chat_id)
    if result is None:
        raise _not_found()
    return result


@router.post(
    "/messages",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream"}},
)
def send_message(
    body: SendIn, user: CurrentUser, db: DbSession, factory: SessionFactory, llm: LlmDep
) -> StreamingResponse:
    user_id = user.id
    try:
        plan = service.check_send(db, user_id, body, llm)
    except service.AdvisorError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    db.close()  # no connection of the request is held while the answer streams
    started = threading.Event()
    return StreamingResponse(
        _sse(service.stream(factory, llm, user_id, body, plan), started),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        # Only for a stream that never started (client gone); a running one releases itself.
        background=BackgroundTask(_release_unstarted, started, user_id, plan.handle),
    )
