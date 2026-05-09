"""Pytest configuration.

Forces the deterministic mock provider and the bundled OpenRCA fixture
unless an integration test explicitly opts out.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _mock_provider(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("DATASOURCE", "openrca")
    monkeypatch.setenv("OPENRCA_DATA_ROOT", str(ROOT / "data" / "openrca_sample"))
    monkeypatch.setenv("OPENRCA_SYSTEM", "Bank")
    monkeypatch.setenv("HITL_ENABLED", "false")
    yield


@pytest.fixture
def sample_dataset_root() -> Path:
    return ROOT / "data" / "openrca_sample"
