"""Datasource protocol shared by every telemetry adapter."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class LogEntry:
    timestamp: datetime
    component: str
    level: str
    message: str
    extra: dict[str, Any] | None = None


@dataclass(frozen=True)
class MetricPoint:
    timestamp: datetime
    component: str
    kpi: str
    value: float


@dataclass(frozen=True)
class TraceEntry:
    timestamp: datetime
    trace_id: str
    span_id: str
    parent_span_id: str | None
    component: str
    operation: str
    duration_ms: float
    status: str


@runtime_checkable
class DataSource(Protocol):
    """Protocol implemented by every telemetry backend."""

    name: str

    def list_components(self) -> list[str]: ...

    def query_logs(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        pattern: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]: ...

    def query_metrics(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        kpi: str | None = None,
        limit: int = 500,
    ) -> list[MetricPoint]: ...

    def query_traces(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        min_duration_ms: float | None = None,
        limit: int = 100,
    ) -> list[TraceEntry]: ...

    def describe(self) -> dict[str, Any]: ...


def iter_dates(start: datetime, end: datetime) -> Iterable[str]:
    """Yield YYYY_MM_DD strings between start and end (inclusive)."""
    cur = datetime(start.year, start.month, start.day)
    last = datetime(end.year, end.month, end.day)
    while cur <= last:
        yield cur.strftime("%Y_%m_%d")
        # increment one day without depending on dateutil
        cur = datetime.fromordinal(cur.toordinal() + 1)


__all__ = [
    "DataSource",
    "LogEntry",
    "MetricPoint",
    "TraceEntry",
    "iter_dates",
]
