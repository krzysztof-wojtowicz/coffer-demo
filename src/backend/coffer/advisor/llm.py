"""The LLM behind the advisor: a narrow protocol, the Ollama client and a scripted fake."""

import json
import re
import socket
import threading
import time
import uuid
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

import httpx

from coffer.core.config import get_settings

MODELS_TTL_S = 60.0
KEEP_ALIVE = "10m"


class LLMError(Exception):
    """The LLM failed or timed out."""


class LLMUnavailable(LLMError):
    """The LLM server cannot be reached."""


@dataclass(frozen=True)
class ModelInfo:
    name: str
    thinking: bool


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    think: bool | None  # None = the model has no thinking switch
    num_ctx: int
    temperature: float | None = None  # None = the server's default

    def body(self) -> dict[str, Any]:
        """The JSON sent to the server; also what the advanced view stores."""
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self.messages,
            "stream": True,
            "options": {"num_ctx": self.num_ctx},
            "keep_alive": KEEP_ALIVE,
        }
        if self.temperature is not None:
            body["options"]["temperature"] = self.temperature
        if self.tools:
            body["tools"] = self.tools
        if self.think is not None:
            body["think"] = self.think
        return body


@dataclass(frozen=True)
class ToolRequest:
    call_id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Stats:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_ms: int = 0
    load_ms: int = 0
    eval_ms: int = 0


@dataclass(frozen=True)
class Final:
    tool_calls: list[ToolRequest] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)


@dataclass(frozen=True)
class Chunk:
    """A delta of thinking or text, or (last) the final chunk with tool calls and statistics."""

    thinking: str = ""
    text: str = ""
    final: Final | None = None


class LLM(Protocol):
    def chat(self, request: ChatRequest) -> Generator[Chunk]:
        """Streams the answer; closing the iterator closes the connection."""
        ...

    def models(self) -> list[ModelInfo]:
        """Installed models that support tool calling; raises LLMUnavailable when offline."""
        ...

    def abort(self, request: ChatRequest) -> None:
        """Drops the connection of an in-flight `chat(request)` from another thread."""
        ...


_THINK_TAGS = re.compile(r"<(/?)think>")


class _ThinkSplitter:
    """Moves `<think>...</think>` that a model leaks into its content to the thinking stream."""

    def __init__(self) -> None:
        self.inside = False
        self.pending = ""  # text that may be the start of a tag

    def feed(self, text: str) -> tuple[str, str]:
        """(thinking, text) ready to be emitted."""
        data, self.pending = self.pending + text, ""
        thinking, out = "", ""
        pos = 0
        for m in _THINK_TAGS.finditer(data):
            piece = data[pos : m.start()]
            if self.inside:
                thinking += piece
            else:
                out += piece
            self.inside = m.group(1) == ""
            pos = m.end()
        rest = data[pos:]
        cut = rest.rfind("<")
        if cut != -1 and len(rest) - cut < len("</think>"):
            rest, self.pending = rest[:cut], rest[cut:]
        if self.inside:
            thinking += rest
        else:
            out += rest
        return thinking, out

    def flush(self) -> tuple[str, str]:
        rest, self.pending = self.pending, ""
        return ("", rest) if not self.inside else (rest, "")


def _ms(ns: Any) -> int:
    return int(ns or 0) // 1_000_000


class OllamaLLM:
    def __init__(self, url: str, timeout_s: float) -> None:
        self._url = url.rstrip("/")
        self._timeout = httpx.Timeout(connect=5.0, read=timeout_s, write=10.0, pool=5.0)
        self._models: tuple[float, list[ModelInfo]] | None = None
        self._lock = threading.Lock()
        self._open: dict[int, httpx.Client] = {}  # in-flight responses by id(request)

    def abort(self, request: ChatRequest) -> None:
        client = self._open.get(id(request))
        if client is None:
            return
        try:
            # Ollama sends no headers until the first token, so the request may still be waiting
            # for them. close() alone does not wake a thread blocked in recv; shutting the
            # sockets down does. Reaches into httpcore's pool because httpx has no public way.
            for conn in list(client._transport._pool.connections):  # type: ignore[attr-defined]
                sock = conn._connection._network_stream.get_extra_info("socket")
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
        except Exception:  # nothing in flight any more
            pass

    def models(self) -> list[ModelInfo]:
        with self._lock:
            if self._models and time.monotonic() - self._models[0] < MODELS_TTL_S:
                return self._models[1]
        try:
            with httpx.Client(base_url=self._url, timeout=self._timeout) as client:
                tags = client.get("/api/tags")
                tags.raise_for_status()
                found: list[ModelInfo] = []
                for item in tags.json().get("models", []):
                    name = item["name"]
                    show = client.post("/api/show", json={"model": name})
                    show.raise_for_status()
                    caps = show.json().get("capabilities", [])
                    if "tools" in caps:
                        found.append(ModelInfo(name, "thinking" in caps))
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise LLMUnavailable(str(exc)) from exc
        with self._lock:
            self._models = (time.monotonic(), found)
        return found

    def chat(self, request: ChatRequest) -> Generator[Chunk]:
        splitter = _ThinkSplitter()
        calls: list[ToolRequest] = []
        stats = Stats()
        try:
            with httpx.Client(base_url=self._url, timeout=self._timeout) as client:
                self._open[id(request)] = client
                with client.stream("POST", "/api/chat", json=request.body()) as response:
                    if response.status_code >= 400:
                        response.read()
                        raise LLMError(f"HTTP {response.status_code}: {response.text[:200]}")
                    for line in response.iter_lines():
                        if not line:
                            continue
                        data = json.loads(line)
                        if "error" in data:
                            raise LLMError(str(data["error"]))
                        message = data.get("message", {})
                        thinking, text = splitter.feed(message.get("content", ""))
                        thinking = message.get("thinking", "") + thinking
                        if thinking or text:
                            yield Chunk(thinking=thinking, text=text)
                        for call in message.get("tool_calls", []):
                            fn = call["function"]
                            args = fn.get("arguments")
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except ValueError:
                                    args = None
                            calls.append(
                                ToolRequest(
                                    f"call_{uuid.uuid4().hex[:12]}",
                                    fn["name"],
                                    args if isinstance(args, dict) else {},
                                )
                            )
                        if data.get("done"):
                            stats = Stats(
                                data.get("prompt_eval_count", 0),
                                data.get("eval_count", 0),
                                _ms(data.get("total_duration")),
                                _ms(data.get("load_duration")),
                                _ms(data.get("eval_duration")),
                            )
        except httpx.ConnectError as exc:
            raise LLMUnavailable(str(exc)) from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise LLMError(str(exc)) from exc
        finally:
            self._open.pop(id(request), None)
        thinking, text = splitter.flush()
        if thinking or text:
            yield Chunk(thinking=thinking, text=text)
        yield Chunk(final=Final(calls, stats))


class FakeLLM:
    """Scripted LLM for tests: one list of items per `chat` call, consumed in order.

    An item is a Chunk, an exception (raised there) or a callable (called, e.g. to block
    until a test sets an event). `requests` records every ChatRequest received.
    """

    def __init__(
        self,
        turns: list[list[Chunk | Exception | Callable[[], None]]] | None = None,
        models: list[ModelInfo] | None = None,
        offline: bool = False,
    ) -> None:
        self.turns = list(turns or [])
        self._models = [ModelInfo("qwen3:8b", True)] if models is None else models
        self.offline = offline
        self.requests: list[ChatRequest] = []
        self.aborted: list[ChatRequest] = []

    def abort(self, request: ChatRequest) -> None:
        self.aborted.append(request)

    def models(self) -> list[ModelInfo]:
        if self.offline:
            raise LLMUnavailable("offline")
        return self._models

    def chat(self, request: ChatRequest) -> Generator[Chunk]:
        self.requests.append(request)
        if self.offline:
            raise LLMUnavailable("offline")
        for item in self.turns.pop(0) if self.turns else [Chunk(final=Final())]:
            if isinstance(item, Exception):
                raise item
            if callable(item):
                item()
            else:
                yield item


@lru_cache
def _ollama() -> OllamaLLM:
    settings = get_settings()
    return OllamaLLM(settings.ollama_url, settings.ollama_timeout_s)


def get_llm() -> LLM:
    """FastAPI dependency; tests override it with a FakeLLM."""
    return _ollama()
