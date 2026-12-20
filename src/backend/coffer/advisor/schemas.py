import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from coffer.core.money import PctStr

MAX_MESSAGE = 4000
MAX_TITLE = 80


class SendIn(BaseModel):
    chat_id: int | None = None
    content: str
    model: str | None = Field(None, max_length=100)
    thinking: bool | None = None

    @field_validator("content")
    @classmethod
    def _content(cls, value: str) -> str:
        value = value.strip()
        if "\x00" in value or not 1 <= len(value) <= MAX_MESSAGE:
            raise ValueError(f"Wiadomość musi mieć od 1 do {MAX_MESSAGE} znaków")
        return value


class ChatPatch(BaseModel):
    title: str | None = None
    model: str | None = Field(None, max_length=100)
    thinking: bool | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if "\x00" in value or not 1 <= len(value) <= MAX_TITLE:
            raise ValueError(f"Tytuł musi mieć od 1 do {MAX_TITLE} znaków")
        return value


class ModelOut(BaseModel):
    name: str
    thinking: bool


class ToolInfoOut(BaseModel):
    name: str
    label: str
    status: Literal["available", "unavailable"] | None = None  # set when the tool can be down
    reason: str | None = None


class McpServerOut(BaseModel):
    name: str
    status: str  # "available" | "unavailable" | "connecting" (still starting)
    tools: list[ToolInfoOut]


class SpecialistInfoOut(BaseModel):
    name: str
    label: str
    status: Literal["available", "unavailable"] = "available"
    reason: str | None = None  # Polish explanation when unavailable
    tools: list[ToolInfoOut]


class StatusOut(BaseModel):
    available: bool
    error: str | None  # Polish explanation when not available
    models: list[ModelOut]
    default_model: str | None
    mcp_servers: list[McpServerOut] = []
    builtin_tools: list[ToolInfoOut] = []
    specialists: list[SpecialistInfoOut] = []


class ChatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    model: str
    thinking: bool
    created_at: dt.datetime
    updated_at: dt.datetime
    running: bool = False


class ToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    message_id: int
    llm_call_id: int
    call_id: str
    name: str
    label: str
    source: str
    args: dict[str, Any]
    result: dict[str, Any]
    status: str
    duration_ms: int
    text_offset: int
    specialist: str | None  # who made the call; None for Stocky
    parent_call_id: str | None  # the delegation it belongs to
    chart_id: int | None = None  # the chart the call drew (GET /api/advisor/charts/{id})
    created_at: dt.datetime


class SourceOut(BaseModel):
    url: str
    fetched_at: dt.date


class LegalSourceOut(BaseModel):
    act: str
    dz_u_ref: str
    unit: str
    version_date: dt.date
    source_url: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    seq: int
    role: str
    content: str
    thinking: str | None
    status: str
    created_at: dt.datetime
    tool_calls: list[ToolCallOut] = []
    sources: list[SourceOut] = []  # internet pages the answer used
    legal_sources: list[LegalSourceOut] = []  # passages of the acts the answer cited


class ChatDetailOut(ChatOut):
    messages: list[MessageOut]


class LlmCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    message_id: int
    seq: int
    model: str
    prompt_version: str
    request: dict[str, Any]
    response: dict[str, Any]
    prompt_tokens: int
    completion_tokens: int
    total_ms: int
    load_ms: int
    eval_ms: int
    status: str
    specialist: str | None
    parent_call_id: str | None
    created_at: dt.datetime


class ToolStatOut(BaseModel):
    name: str
    source: str
    calls: int
    failures: int


class ServerStatOut(BaseModel):
    name: str
    calls: int
    failed: int
    blocked: int


class SpecialistStatOut(BaseModel):
    name: str
    delegations: int
    llm_calls: int


class UsageOut(BaseModel):
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    total_ms: int
    eval_ms: int
    tokens_per_second: PctStr | None
    models: list[str]
    tools: list[ToolStatOut]
    servers: list[ServerStatOut]
    specialists: list[SpecialistStatOut]


class AdvancedOut(BaseModel):
    usage: UsageOut
    llm_calls: list[LlmCallOut]
    tool_calls: list[ToolCallOut]
