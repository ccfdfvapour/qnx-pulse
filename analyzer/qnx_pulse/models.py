"""Public interchange and report contracts; all times are microseconds."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EventKind = Literal[
    "thread_create", "running", "ready", "blocked", "unblocked", "thread_exit",
    "priority", "msg_send", "msg_receive", "msg_reply", "mutex_lock",
    "mutex_unlock", "job_release", "job_complete", "marker",
]


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    ts_us: float = Field(ge=0)
    event: EventKind
    pid: int = Field(default=1, ge=0)
    tid: int = Field(default=1, ge=0)
    cpu: int | None = Field(default=None, ge=0, le=4095)
    priority: int | None = Field(default=None, ge=0, le=255)
    name: str | None = Field(default=None, max_length=256)
    state: str | None = Field(default=None, max_length=64)
    target_pid: int | None = Field(default=None, ge=0)
    target_tid: int | None = Field(default=None, ge=0)
    resource: str | None = Field(default=None, max_length=256)
    message_id: str | None = Field(default=None, max_length=128)
    job_id: str | None = Field(default=None, max_length=128)
    deadline_us: float | None = Field(default=None, ge=0)
    release_us: float | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def thread(self) -> str:
        return f"{self.pid}:{self.tid}"

    @property
    def target(self) -> str | None:
        if self.target_tid is None:
            return None
        return f"{self.target_pid if self.target_pid is not None else self.pid}:{self.target_tid}"


class Trace(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: str = "qnx-pulse.trace/v1"
    source: str = "interchange"
    cpu_count: int = Field(default=1, ge=1, le=4096)
    start_us: float = Field(default=0.0, ge=0)
    end_us: float | None = Field(default=None, ge=0)
    events: list[Event] = Field(min_length=1, max_length=100_000)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_bounds(self) -> "Trace":
        if self.schema_version != "qnx-pulse.trace/v1":
            raise ValueError("unsupported schema_version")
        if any(e.cpu is not None and e.cpu >= self.cpu_count for e in self.events):
            raise ValueError("event CPU is outside cpu_count")
        if self.start_us > min(e.ts_us for e in self.events):
            raise ValueError("start_us is after an event")
        if self.end_us is None:
            self.end_us = float(max(e.ts_us for e in self.events))
        if self.end_us < max(e.ts_us for e in self.events):
            raise ValueError("end_us is before an event")
        return self


class AnalysisOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    ipc_threshold_us: float = Field(default=2000.0, ge=0)
    imbalance_threshold: float = Field(default=0.5, ge=0, le=1)
    inversion_min_us: float = Field(default=100.0, ge=0)


class Finding(BaseModel):
    id: str
    kind: str
    severity: Literal["error", "warning", "info"]
    title: str
    detail: str
    start_us: float | None = None
    end_us: float | None = None
    threads: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    recommendation: str


class Report(BaseModel):
    schema_version: str = "qnx-pulse.report/v1"
    source: str
    start_us: float = 0.0
    duration_us: float
    events: list[Event]
    threads: list[dict[str, Any]]
    spans: list[dict[str, Any]]
    ipc: list[dict[str, Any]]
    findings: list[Finding]
    metrics: dict[str, Any]
    boot: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
