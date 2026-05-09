# WebUI

A small FastAPI app + vanilla HTML/JS frontend that drives the
LangGraph workflow with interrupt-based HITL and streams progress over SSE.

## Run

```bash
uvicorn webui.backend.app:app --reload --port 8000
# open http://localhost:8000
```

The container variant (`docker compose up`) serves the same app on port 8000.

## Layout

```
webui/
├── backend/app.py    # FastAPI app: /api/session/*, /api/health
└── frontend/
    ├── index.html    # single-page UI
    └── app.js        # SSE client; no build step
```

## API

| Endpoint                                   | Method | Notes                                  |
| ------------------------------------------ | ------ | -------------------------------------- |
| `/api/health`                              | GET    | Liveness; reports active datasource    |
| `/api/session/start`                       | POST   | `{"query": "case:Bank/0"}` → session_id |
| `/api/session/{id}/run/stream`             | POST   | Run / continue the workflow (SSE)      |
| `/api/session/{id}/approve/stream`         | POST   | Resume after an interrupt (SSE)        |
| `/api/sessions`                            | GET    | List sessions in memory                |

## SSE event types

`status`, `phase`, `ingestion_complete`, `todos`, `todo_approval`,
`proposed_action`, `action_approval`, `executor_result`, `result_approval`,
`pending_tool`, `tool_call`, `tool_result`, `ai_message`, `conclusion`,
`error`, `done`.

See [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) for how the
backend fits into the broader workflow.
