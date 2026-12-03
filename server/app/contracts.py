"""Public response models shared by Web and native clients through OpenAPI."""

from datetime import date
from typing import Literal
from pydantic import BaseModel, AwareDatetime


class Ok(BaseModel):
    ok: bool


class SessionInfo(BaseModel):
    username: str
    csrf_token: str | None = None
    access_token: str | None = None


class CalendarItem(BaseModel):
    id: str
    task_id: str
    title: str
    kind: Literal["reference", "fixed", "due", "follow_up"]
    start: AwareDatetime | date
    end: AwareDatetime | None
    held: bool = False  # the task is paused or waiting: kept on the calendar, not occupying time
    task_status: str | None = None


class CalendarResponse(BaseModel):
    items: list[CalendarItem]


class Entry(BaseModel):
    id: str
    status: str
    note: str
    actual_minutes: int | None
    created_at: AwareDatetime


class ProgressResponse(BaseModel):
    items: list[Entry]


class ModelInfo(BaseModel):
    configured: bool
    name: str
    protocol: str
    base_url: str
    model: str


class ModelCatalog(BaseModel):
    models: list[str]


class ModelProbe(BaseModel):
    authentication: bool | None
    availability: bool | None
    structured: bool
    message: str | None = None


class Message(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    created_at: AwareDatetime
    request_id: str | None = None
    status: Literal["running", "succeeded", "failed"] | None = None
    stage: str | None = None
    reasoning: str = ""
    error: dict | None = None
    sequence: int = 0


class ChatHistory(BaseModel):
    items: list[Message]


class ChatResult(BaseModel):
    action: str
    text: str


class ChatEvent(BaseModel):
    type: Literal["accepted", "status", "reasoning_delta", "result", "error", "done"]
    request_id: str
    sequence: int
    attempt: int
    data: dict


class ChatRun(BaseModel):
    request_id: str
    status: Literal["running", "succeeded", "failed"]
    stage: str
    attempt: int
    sequence: int
    user_message_id: str
    assistant_message_id: str
    reasoning: str
    result: ChatResult | None
    error: dict | None


class Notice(BaseModel):
    id: str
    task_id: str
    kind: str
    text: str
    created_at: AwareDatetime
    received_at: AwareDatetime | None
    read_at: AwareDatetime | None


class Inbox(BaseModel):
    items: list[Notice]


class ReadReceipt(BaseModel):
    read_at: AwareDatetime


class DiagnosticEntry(BaseModel):
    id: str
    timestamp: AwareDatetime
    level: str
    module: str
    event: str
    version: str
    trace_id: str | None = None
    http_request_id: str | None = None
    fields: dict


class DiagnosticList(BaseModel):
    items: list[DiagnosticEntry]
    truncated: bool
    storage_available: bool
    storage_error: str | None = None
