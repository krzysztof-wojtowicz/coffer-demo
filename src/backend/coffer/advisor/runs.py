"""One running answer per user, in process memory (the app runs as a single process)."""

import threading
from dataclasses import dataclass, field

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from coffer.advisor.models import Message


@dataclass
class RunHandle:
    chat_id: int | None = None  # set once the chat exists
    cancel: threading.Event = field(default_factory=threading.Event)


_lock = threading.Lock()
_runs: dict[int, RunHandle] = {}


def is_busy(user_id: int) -> bool:
    with _lock:
        return user_id in _runs


def is_running(user_id: int, chat_id: int) -> bool:
    with _lock:
        handle = _runs.get(user_id)
        return handle is not None and handle.chat_id == chat_id


def start(user_id: int) -> RunHandle | None:
    """The new run, or None when the user already has one."""
    with _lock:
        if user_id in _runs:
            return None
        return _runs.setdefault(user_id, RunHandle())


def finish(user_id: int, handle: RunHandle) -> None:
    """Idempotent; only releases the run it was given."""
    with _lock:
        if _runs.get(user_id) is handle:
            del _runs[user_id]


def stop(user_id: int, chat_id: int) -> None:
    with _lock:
        handle = _runs.get(user_id)
        if handle is not None and handle.chat_id == chat_id:
            handle.cancel.set()


def recover(session_factory: sessionmaker[Session]) -> None:
    """Answers left `streaming` by a crash can never finish: mark them failed."""
    with session_factory() as db:
        db.execute(update(Message).where(Message.status == "streaming").values(status="failed"))
        db.commit()
