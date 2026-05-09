"""OpenRCA dataset adapter.

Reads the CSV-based layout published with the OpenRCA benchmark (ICLR 2025):

    {root}/{system}/
        query.csv           # task descriptions
        record.csv          # ground-truth root cause (UTC+8)
        telemetry/{YYYY_MM_DD}/
            log/*.csv
            metric/*.csv
            trace/*.csv

The root may be a local path *or* any URI ``fsspec`` understands —
``s3://bucket/prefix``, ``gs://bucket/prefix``, etc. Field names vary between
systems / releases, so the adapter probes a small list of synonyms for each
logical column rather than hard-coding one schema.
"""
from __future__ import annotations

import csv
import logging
import posixpath
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import fsspec
from fsspec.spec import AbstractFileSystem

from .base import LogEntry, MetricPoint, TraceEntry, iter_dates

LOG = logging.getLogger("investigation_agent.datasources.openrca")

# logical column name -> candidate header names in the CSV
_TIMESTAMP_KEYS = ("timestamp", "time", "@timestamp", "ts", "datetime")
_COMPONENT_KEYS = ("cmdb_id", "component", "service", "host", "container")
_LEVEL_KEYS = ("level", "log_level", "severity")
_MESSAGE_KEYS = ("message", "msg", "log", "value", "raw")
_KPI_KEYS = ("kpi_name", "kpi", "metric", "metric_name")
_VALUE_KEYS = ("value", "metric_value", "kpi_value")
_DURATION_KEYS = ("duration", "duration_ms", "elapsed_ms", "rt")
_STATUS_KEYS = ("status", "status_code", "result")
_TRACE_ID_KEYS = ("trace_id", "traceid")
_SPAN_ID_KEYS = ("span_id", "spanid")
_PARENT_SPAN_KEYS = ("parent_span_id", "parent_id", "parentid")
_OPERATION_KEYS = ("operation", "operation_name", "endpoint", "rpc")


def _pick(row: dict[str, Any], keys: Iterable[str], default: Any = None) -> Any:
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
        upper = k.upper()
        if upper in row and row[upper] not in (None, ""):
            return row[upper]
    return default


def _parse_ts(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    s = str(value).strip()
    # epoch seconds / millis
    try:
        f = float(s)
        if f > 1e12:
            f /= 1000.0
        return datetime.fromtimestamp(f, tz=timezone.utc)
    except (TypeError, ValueError):
        pass
    # ISO-8601 / generic
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    LOG.debug("unparsable timestamp: %r", s)
    return None


def _resolve_fs(dataset_root: Any) -> tuple[AbstractFileSystem, str]:
    """Pick an fsspec filesystem for a Path / URI / str.

    Returns ``(fs, normalized_root_path)``. The path is in the form the
    filesystem expects — no scheme prefix, forward-slash separated.
    """
    if isinstance(dataset_root, Path):
        # url_to_fs handles native local paths but Path objects need str().
        return fsspec.url_to_fs(str(dataset_root))
    return fsspec.url_to_fs(str(dataset_root))


def _stream_rows(fs: AbstractFileSystem, path: str) -> Iterator[dict[str, Any]]:
    with fs.open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        yield from reader


def _basename(path: str) -> str:
    """fsspec returns paths without scheme; treat them as posix."""
    return posixpath.basename(path.rstrip("/"))


def _protocol_str(fs: AbstractFileSystem) -> str:
    proto = fs.protocol
    if isinstance(proto, str):
        return proto
    return proto[0] if proto else "unknown"


@dataclass
class _DaySlice:
    fs: AbstractFileSystem
    date: str
    log_dir: str
    metric_dir: str
    trace_dir: str

    @classmethod
    def from_root(
        cls,
        fs: AbstractFileSystem,
        system_root: str,
        date: str,
    ) -> _DaySlice | None:
        day = f"{system_root}/telemetry/{date}"
        if not fs.exists(day):
            return None
        return cls(
            fs=fs,
            date=date,
            log_dir=f"{day}/log",
            metric_dir=f"{day}/metric",
            trace_dir=f"{day}/trace",
        )

    def iter_csvs(self, kind: str) -> Iterator[str]:
        directory = {
            "log": self.log_dir,
            "metric": self.metric_dir,
            "trace": self.trace_dir,
        }[kind]
        if not self.fs.exists(directory):
            return iter([])
        return iter(sorted(self.fs.glob(f"{directory}/*.csv")))


class OpenRCADataSource:
    """Read-only access to an OpenRCA system directory.

    The root may be a local path (``Path("/abs/path")`` or ``"/abs/path"``)
    or any URI understood by ``fsspec`` — ``s3://bucket/prefix``,
    ``gs://bucket/prefix``, etc.
    """

    name = "openrca"

    def __init__(self, dataset_root: Path | str, system: str = "Bank") -> None:
        self.dataset_root = dataset_root
        self.system = system
        self._fs, root = _resolve_fs(dataset_root)
        self._root = root.rstrip("/")
        self.system_root = f"{self._root}/{system}" if self._root else system
        if not self._fs.exists(self.system_root):
            LOG.warning(
                "OpenRCA system path %s does not exist on protocol %s; "
                "queries will return empty.",
                self.system_root,
                _protocol_str(self._fs),
            )

    # ------------------------------------------------------------------ public

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "system": self.system,
            "system_root": self.system_root,
            "protocol": _protocol_str(self._fs),
            "available": self._fs.exists(self.system_root),
            "dates": self._available_dates(),
        }

    def list_components(self) -> list[str]:
        components: set[str] = set()
        for date in self._available_dates():
            slice_ = _DaySlice.from_root(self._fs, self.system_root, date)
            if slice_ is None:
                continue
            for kind in ("metric", "log"):
                for csv_path in slice_.iter_csvs(kind):
                    for row in _stream_rows(self._fs, csv_path):
                        component = _pick(row, _COMPONENT_KEYS)
                        if component:
                            components.add(str(component))
                    if len(components) >= 256:
                        break
                if len(components) >= 256:
                    break
            if len(components) >= 256:
                break
        return sorted(components)

    def query_logs(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        pattern: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        results: list[LogEntry] = []
        needle = pattern.lower() if pattern else None
        for slice_ in self._slices(start, end):
            for csv_path in slice_.iter_csvs("log"):
                for row in _stream_rows(self._fs, csv_path):
                    ts = _parse_ts(_pick(row, _TIMESTAMP_KEYS))
                    if ts is None or ts < start or ts > end:
                        continue
                    cmp_ = str(_pick(row, _COMPONENT_KEYS, ""))
                    if component and component.lower() not in cmp_.lower():
                        continue
                    msg = str(_pick(row, _MESSAGE_KEYS, ""))
                    if needle and needle not in msg.lower():
                        continue
                    results.append(
                        LogEntry(
                            timestamp=ts,
                            component=cmp_,
                            level=str(_pick(row, _LEVEL_KEYS, "INFO")),
                            message=msg,
                            extra={k: v for k, v in row.items() if k not in _SEEN_KEYS},
                        )
                    )
                    if len(results) >= limit:
                        return results
        return results

    def query_metrics(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        kpi: str | None = None,
        limit: int = 500,
    ) -> list[MetricPoint]:
        results: list[MetricPoint] = []
        for slice_ in self._slices(start, end):
            for csv_path in slice_.iter_csvs("metric"):
                for row in _stream_rows(self._fs, csv_path):
                    ts = _parse_ts(_pick(row, _TIMESTAMP_KEYS))
                    if ts is None or ts < start or ts > end:
                        continue
                    cmp_ = str(_pick(row, _COMPONENT_KEYS, ""))
                    if component and component.lower() not in cmp_.lower():
                        continue
                    kpi_name = str(_pick(row, _KPI_KEYS, ""))
                    if kpi and kpi.lower() not in kpi_name.lower():
                        continue
                    value = _pick(row, _VALUE_KEYS)
                    try:
                        value_f = float(value)
                    except (TypeError, ValueError):
                        continue
                    results.append(MetricPoint(ts, cmp_, kpi_name, value_f))
                    if len(results) >= limit:
                        return results
        return results

    def query_traces(
        self,
        start: datetime,
        end: datetime,
        component: str | None = None,
        min_duration_ms: float | None = None,
        limit: int = 100,
    ) -> list[TraceEntry]:
        results: list[TraceEntry] = []
        for slice_ in self._slices(start, end):
            for csv_path in slice_.iter_csvs("trace"):
                for row in _stream_rows(self._fs, csv_path):
                    ts = _parse_ts(_pick(row, _TIMESTAMP_KEYS))
                    if ts is None or ts < start or ts > end:
                        continue
                    cmp_ = str(_pick(row, _COMPONENT_KEYS, ""))
                    if component and component.lower() not in cmp_.lower():
                        continue
                    duration = _pick(row, _DURATION_KEYS)
                    try:
                        duration_f = float(duration) if duration is not None else 0.0
                    except (TypeError, ValueError):
                        duration_f = 0.0
                    if min_duration_ms is not None and duration_f < min_duration_ms:
                        continue
                    results.append(
                        TraceEntry(
                            timestamp=ts,
                            trace_id=str(_pick(row, _TRACE_ID_KEYS, "")),
                            span_id=str(_pick(row, _SPAN_ID_KEYS, "")),
                            parent_span_id=str(_pick(row, _PARENT_SPAN_KEYS, "")) or None,
                            component=cmp_,
                            operation=str(_pick(row, _OPERATION_KEYS, "")),
                            duration_ms=duration_f,
                            status=str(_pick(row, _STATUS_KEYS, "")),
                        )
                    )
                    if len(results) >= limit:
                        return results
        return results

    def load_queries(self) -> list[dict[str, Any]]:
        path = f"{self.system_root}/query.csv"
        if not self._fs.exists(path):
            return []
        return list(_stream_rows(self._fs, path))

    def load_records(self) -> list[dict[str, Any]]:
        path = f"{self.system_root}/record.csv"
        if not self._fs.exists(path):
            return []
        return list(_stream_rows(self._fs, path))

    # ----------------------------------------------------------------- helpers

    def _slices(self, start: datetime, end: datetime) -> Iterator[_DaySlice]:
        for date in iter_dates(start, end):
            slice_ = _DaySlice.from_root(self._fs, self.system_root, date)
            if slice_ is not None:
                yield slice_

    def _available_dates(self) -> list[str]:
        telemetry_root = f"{self.system_root}/telemetry"
        if not self._fs.exists(telemetry_root):
            return []
        entries = self._fs.ls(telemetry_root, detail=True)
        dates: list[str] = []
        for entry in entries:
            if entry.get("type") != "directory":
                continue
            name = _basename(str(entry.get("name", "")))
            if name:
                dates.append(name)
        return sorted(dates)


_SEEN_KEYS = set(_TIMESTAMP_KEYS) | set(_COMPONENT_KEYS) | set(_LEVEL_KEYS) | set(_MESSAGE_KEYS)


__all__ = ["OpenRCADataSource"]
