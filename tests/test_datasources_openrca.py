"""Smoke tests for the OpenRCA CSV adapter against the bundled sample."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.datasources.openrca import OpenRCADataSource


@pytest.fixture
def ds(sample_dataset_root: Path) -> OpenRCADataSource:
    return OpenRCADataSource(dataset_root=sample_dataset_root, system="Bank")


def _alarm_window():
    start = datetime(2024, 3, 15, 9, 58, tzinfo=timezone.utc)
    end = datetime(2024, 3, 15, 10, 8, tzinfo=timezone.utc)
    return start, end


def test_describe_reports_dates(ds: OpenRCADataSource) -> None:
    info = ds.describe()
    assert info["available"] is True
    assert "2024_03_15" in info["dates"]


def test_list_components_finds_sample_services(ds: OpenRCADataSource) -> None:
    components = set(ds.list_components())
    assert {"order-service", "payment-service"}.issubset(components)


def test_query_logs_filters_by_component(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    rows = ds.query_logs(start, end, component="order-service")
    assert rows, "should return at least one log row for order-service"
    assert all("order-service" in e.component for e in rows)


def test_query_logs_pattern_filter(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    rows = ds.query_logs(start, end, pattern="throttle")
    assert rows, "throttle pattern should match the sample logs"
    assert all("throttle" in e.message.lower() for e in rows)


def test_query_metrics_returns_throttle_signal(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    points = ds.query_metrics(
        start, end, component="order-service", kpi="cpu_throttle_pct"
    )
    assert points, "should expose throttle metric points"
    peak = max(p.value for p in points)
    assert peak > 50, "sample throttling peak should be high"


def test_query_traces_filters_by_min_duration(ds: OpenRCADataSource) -> None:
    start, end = _alarm_window()
    slow = ds.query_traces(start, end, min_duration_ms=750)
    assert slow, "should return at least one slow span"
    assert all(s.duration_ms >= 750 for s in slow)


def test_query_csv_loads(ds: OpenRCADataSource) -> None:
    queries = ds.load_queries()
    assert queries and queries[0]["component"] == "payment-service"


def test_record_csv_loads(ds: OpenRCADataSource) -> None:
    records = ds.load_records()
    assert records and records[0]["root cause component"] == "order-service"
