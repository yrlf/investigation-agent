"""Tests for ingestion's two input shapes (case id + free-form)."""
from __future__ import annotations

import pytest

from src.agents.ingestion_agent import extract_metadata_from_text, ingest


def test_extract_metadata_picks_up_iso_window() -> None:
    text = "Latency spike on order-service from 2024-03-15 10:00:00 to 2024-03-15 10:05:00."
    meta = extract_metadata_from_text(text)
    assert meta["alarm_start_time"] == "2024-03-15T10:00:00Z"
    assert meta["alarm_end_time"] == "2024-03-15T10:05:00Z"


def test_extract_metadata_finds_component() -> None:
    text = "component: payment-service is failing."
    meta = extract_metadata_from_text(text)
    assert meta["component"] == "payment-service"


def test_ingest_freeform_falls_back_to_default_system() -> None:
    content, meta = ingest("There is a latency spike, please look at it.")
    assert content.startswith("There is a")
    assert meta["system"]
    assert "summary" in meta


def test_ingest_case_id_loads_metadata_from_dataset() -> None:
    content, meta = ingest("case:Bank/0")
    assert meta["case_id"] == "Bank/0"
    # Symptom component (from query.csv) — never the answer from record.csv.
    assert meta["component"] == "payment-service"
    assert meta["service"] == "payment-service"
    assert meta["alarm_start_time"].startswith("2024-03-15")
    assert "payment-service" in content or "Latency" in content


def test_ingest_case_id_does_not_leak_ground_truth() -> None:
    _, meta = ingest("case:Bank/0")
    # The planner must never see the ground-truth component in metadata,
    # otherwise benchmark numbers are meaningless.
    assert "ground_truth" not in meta
    assert meta["component"] != "order-service"


def test_ingest_case_id_rejects_bad_format() -> None:
    with pytest.raises(ValueError):
        ingest("case:Bank-0")


def test_ingest_case_id_out_of_range() -> None:
    with pytest.raises(IndexError):
        ingest("case:Bank/9999")
