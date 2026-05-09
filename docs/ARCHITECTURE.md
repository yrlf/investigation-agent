# Architecture

This document covers what the codebase does and why it is structured the way
it is. It pairs with [`EVALUATION.md`](EVALUATION.md), which focuses on
running on the OpenRCA benchmark.

## 1. Goals

1. Treat root-cause analysis as a **multi-agent planning problem**: separate
   *what to investigate next* from *how to gather that evidence*.
2. Stay **provider-agnostic**: any LangChain ChatModel works, and the demo
   runs offline against a deterministic mock.
3. Stay **datasource-agnostic**: the executor never knows whether the bytes
   come from CSV files, CloudWatch, Loki, or anything else.
4. Make the **human a first-class participant**: every plan, action, and
   tool call can be approved, edited, or rejected with feedback that the
   planner reads.

## 2. State machine

```
ingestion --> root_cause --> [todo_review] --> [action_approval] --> executor
                  ^                                                     |
                  |                                                     |
                  +----------------- result_review <--------------------+
```

* **ingestion** — deterministic. Either resolves an OpenRCA case id
  (`case:<System>/<index>`) by reading `query.csv` / `record.csv`, or
  extracts a few hints (timestamps, component name) from a free-form
  description.
* **root_cause** — the planner. Calls a single tool, `plan_next_action`,
  to commit to one of `query_service_logs`, `query_app_logs`,
  `query_metrics`, `query_traces`, or `conclusion`. Maintains a TODO list
  for the human.
* **executor** — a ReAct agent. Runs telemetry queries via tools backed
  by a `DataSource`, summarises what it found, and returns to the
  planner.
* **human_review nodes** — only present in HITL mode. They use LangGraph
  `interrupt(...)` so the WebUI can pause execution and resume with
  `Command(resume=...)` once the user clicks Approve or types feedback.

The full `InvestigationState` shape lives in `src/state/investigation_state.py`.

## 3. Pluggable layers

### 3.1 LLM provider (`src/llm/`)

```
LLM_PROVIDER=anthropic|bedrock|openai|mock
```

`create_llm()` returns a LangChain ChatModel. The mock implements the same
interface but resolves prompts to canned tool-calls — useful for tests, CI,
and offline demos. Adding a provider is a couple of lines in
`src/llm/factory.py`.

### 3.2 Datasource (`src/datasources/`)

Every executor tool delegates to a `DataSource`:

```python
class DataSource(Protocol):
    def list_components(self) -> list[str]: ...
    def query_logs(start, end, component=None, pattern=None, limit=100): ...
    def query_metrics(start, end, component=None, kpi=None, limit=500): ...
    def query_traces(start, end, component=None, min_duration_ms=None, limit=100): ...
```

The default registration is the `OpenRCADataSource`, which probes a small
list of synonyms for each logical column so most CSV schemas just work.
A new backend is a single class plus
`register_datasource("name", factory)`.

### 3.3 Prompts (`src/prompts/`)

Two markdown templates: `executor_system.md` (capabilities + rules) and
`executor_context.md` (per-step substitution). The root-cause planner keeps
its prompt inline because it is short and self-contained.

## 4. Human-in-the-Loop

When `hitl_enabled=True`:

1. After ingestion + first plan, `todo_review` interrupts so the user can
   approve the TODO list or revise it with feedback.
2. After every planner step, `action_approval` interrupts with the
   proposed action. Reject + feedback flips back to the planner.
3. After every executor run, `result_review` interrupts with the findings.
   Reject re-runs the executor.
4. Inside the executor, `HumanInTheLoopMiddleware` interrupts on each
   tool call.

The CLI flavour uses the same nodes but reads decisions from stdin (see
`src/utils/human_review.py`).

## 5. Streaming UI

`webui/backend/app.py` exposes two streaming endpoints:

| Endpoint                                  | Purpose                              |
| ----------------------------------------- | ------------------------------------ |
| `POST /api/session/start`                 | create a session                     |
| `POST /api/session/{id}/run/stream`       | start / continue the workflow        |
| `POST /api/session/{id}/approve/stream`   | resume after an interrupt            |
| `GET  /api/health`                        | liveness; reports the active datasource |

The browser receives Server-Sent Events:
`status`, `phase`, `ingestion_complete`, `todos`, `proposed_action`,
`pending_tool`, `tool_call`, `tool_result`, `ai_message`, `executor_result`,
`conclusion`, `error`, `done`. The frontend is plain HTML + a single
`app.js` (no build step) for portability.

## 6. Why LangGraph (rather than raw LangChain agents)

* **Typed state**: every node sees the same `TypedDict`, so refactoring is
  safe.
* **Conditional edges**: the planner -> human -> executor branching is
  declarative, not buried inside an agent prompt.
* **Interrupt + resume**: HITL falls out of the graph runtime, no custom
  pause-and-resume protocol needed.
* **Checkpointing**: a `MemorySaver` (or PostgresSaver in production)
  gives free session persistence.

## 7. Extension points

* **New datasource** — implement `DataSource` and call `register_datasource`.
* **New tool** — add a `@tool` to `executor_agent.py`, list it in
  `create_executor_agent`, and update the system prompt.
* **New planner task name** — add to `VALID_TASKS` in
  `executor_agent.py` and `root_cause_agent.py`, then teach the planner
  prompt about the new option.
* **Different evaluation harness** — `scripts/evaluate.py` is a thin
  wrapper around `run_investigation`; copy and tweak it.
