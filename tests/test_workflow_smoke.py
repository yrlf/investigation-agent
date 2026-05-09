"""End-to-end smoke test for the WebUI app surface.

Boots the FastAPI app in mock-LLM mode and verifies the basic endpoints
respond correctly. The full graph run is expensive (it compiles a real
LangGraph state machine) so we only assert plumbing here.
"""
from __future__ import annotations

import importlib
import sys

import pytest


@pytest.fixture
def app():
    sys.modules.pop("webui.backend.app", None)
    return importlib.import_module("webui.backend.app").app


def test_app_imports(app) -> None:
    assert app.title == "Investigation Agent UI"


def test_health_endpoint_reports_datasource(app) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["datasource"]["name"] == "openrca"
    assert body["datasource"]["available"] is True


def test_session_lifecycle(app) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(app)
    resp = client.post("/api/session/start", json={"query": "case:Bank/0"})
    assert resp.status_code == 200
    sid = resp.json()["session_id"]
    listing = client.get("/api/sessions").json()
    assert any(s["id"] == sid for s in listing)
