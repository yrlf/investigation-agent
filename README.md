# Investigation Agent

A multi-agent LLM system for **root-cause analysis on the OpenRCA benchmark**.
Built on LangGraph with first-class human-in-the-loop, a pluggable telemetry
data source, and a small WebUI that streams every step.

<!-- Replace `OWNER` with your GitHub user / org once the repository is public. -->
[![CI](https://github.com/OWNER/investigation-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/investigation-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

> **Why this exists.** Most "agentic RCA" demos hard-code one cloud provider
> and one log backend. Investigation Agent decouples planning from execution
> and execution from telemetry, so the same workflow can score on
> [OpenRCA](https://github.com/microsoft/OpenRCA) today and run against your
> own observability stack tomorrow.

---

## Highlights

- **Three specialised agents** wired through a LangGraph state machine:
  Ingestion → Root-cause planner → Executor (ReAct).
- **Pluggable LLM provider** — Anthropic API by default, optional Bedrock /
  OpenAI / a deterministic mock that runs offline.
- **Pluggable telemetry source** — ships an OpenRCA CSV adapter; one Protocol
  away from CloudWatch / Loki / Elastic / your own backend.
- **Human-in-the-Loop everywhere** — interrupt-based approvals for the plan,
  every action, and every tool call. Reject with feedback to redirect the
  planner.
- **Reproducible evaluation** — `scripts/evaluate.py` emits an OpenRCA-style
  `predictions.csv` and prints component accuracy.
- **Single-image deploy** — `docker compose up`, browse `http://localhost:8000`.
  CI builds the image and verifies `/api/health` on every PR.

---

## Architecture at a glance

```mermaid
flowchart LR
    U[User<br/>query / case id] --> I[Ingestion<br/>agent]
    I --> P[Root-cause<br/>planner]
    P -->|HITL| H[Human review]
    H -->|approve| E[Executor<br/>ReAct]
    H -->|reject + feedback| P
    E -->|findings| P
    P -->|conclusion| F[Final report]

    subgraph Datasources
      D1[(OpenRCA CSV)]
      D2[(CloudWatch)]
      D3[(Loki / Elastic)]
    end
    E --- D1 & D2 & D3

    subgraph LLMProviders [LLM providers]
      L1[Anthropic]
      L2[Bedrock]
      L3[OpenAI]
      L4[Mock]
    end
    P --- L1 & L2 & L3 & L4
    E --- L1 & L2 & L3 & L4
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the deeper write-up.

---

## Quickstart

### Option A — Docker (no Python setup)

```bash
git clone https://github.com/OWNER/investigation-agent.git
cd investigation-agent
cp .env.example .env       # fill in ANTHROPIC_API_KEY (or set LLM_PROVIDER=mock)
docker compose up --build
# open http://localhost:8000
```

### Option B — Local Python

```bash
git clone https://github.com/OWNER/investigation-agent.git
cd investigation-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env       # set LLM_PROVIDER=mock for an offline run

# WebUI
uvicorn webui.backend.app:app --reload --port 8000

# OR CLI
python -m src.main --query "case:Bank/0" --hitl
```

### Try it without an API key

`LLM_PROVIDER=mock` activates a deterministic in-process model that walks the
agent through one full investigation cycle. It's a **plumbing test** —
useful for CI, the WebUI tour, and verifying the SSE / HITL flow — but it
does not reason over the telemetry, so don't read accuracy numbers from it.

```bash
LLM_PROVIDER=mock python -m src.main --query "case:Bank/0"
```

---

## Running on the OpenRCA benchmark

The repository ships with `data/openrca_sample/` — a single-fault Bank
scenario that mirrors the OpenRCA layout. To grade against the real benchmark,
download it from <https://github.com/microsoft/OpenRCA> and point the agent
at it. Either a local path or an S3 URI works — the datasource is backed by
`fsspec` so it streams CSVs straight from object storage:

```bash
# Local
export OPENRCA_DATA_ROOT=/abs/path/to/openrca
export OPENRCA_SYSTEM=Bank      # or Telecom / Market

# OR S3 (requires standard AWS credentials in the environment)
export OPENRCA_DATA_ROOT=s3://my-openrca-bucket/Bank-and-friends
export OPENRCA_SYSTEM=Bank

# Run on the first 10 cases of Bank
python scripts/evaluate.py --system Bank --max-cases 10

# Output: evaluation_reports/predictions.csv  (OpenRCA submission schema)
# Stdout: component accuracy, per-case latency
```

[`docs/EVALUATION.md`](docs/EVALUATION.md) explains how predictions are
scored and how to reproduce a submission.

---

## Configuration

Every knob is environment-driven (see `.env.example` for the full list).

| Variable                | Default                                | Notes                                  |
| ----------------------- | -------------------------------------- | -------------------------------------- |
| `LLM_PROVIDER`          | `anthropic`                            | `anthropic` / `bedrock` / `openai` / `mock` |
| `ANTHROPIC_MODEL`       | `claude-sonnet-4-6`                    | Used when provider is Anthropic        |
| `BEDROCK_MODEL_ID`      | `us.anthropic.claude-sonnet-4-6-v1:0`  | Used when provider is Bedrock          |
| `DATASOURCE`            | `openrca`                              | Registered datasource name             |
| `OPENRCA_DATA_ROOT`     | `data/openrca_sample`                  | Local path **or** any `fsspec` URI (`s3://bucket/prefix`, `gs://...`, `file:///...`) |
| `OPENRCA_SYSTEM`        | `Bank`                                 | `Bank` / `Telecom` / `Market`          |
| `HITL_ENABLED`          | `false`                                | Enable approval gates in the WebUI     |
| `MAX_INVESTIGATION_ITERATIONS` | `8`                            | Outer planner loop cap                 |

---

## Repository layout

```
src/
  agents/        # ingestion, root-cause planner, executor
  workflow/      # LangGraph state machine
  state/         # TypedDict + helpers
  datasources/   # DataSource Protocol + OpenRCA adapter
  llm/           # provider factory (Anthropic / Bedrock / OpenAI / mock)
  prompts/       # system + context prompt templates
webui/
  backend/       # FastAPI + SSE; interrupt-based HITL
  frontend/      # vanilla HTML + JS
data/
  openrca_sample/  # tiny benchmark fixture
scripts/
  evaluate.py    # run agent over query.csv → predictions.csv
tests/
docs/
  ARCHITECTURE.md
  EVALUATION.md
```

---

## Roadmap

- [ ] Adapter for CloudWatch Logs Insights and OpenSearch.
- [ ] Optional RAG retriever over `record.csv` (historical RCA priors).
- [ ] Phoenix / Langfuse tracing integration.
- [ ] First-class results dashboard in the WebUI.

PRs welcome — see [`CONTRIBUTING`](#contributing) below.

---

## Contributing

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

Open issues / PRs at <https://github.com/OWNER/investigation-agent>.

## License

MIT — see [`LICENSE`](LICENSE).

## Acknowledgements

- [OpenRCA](https://github.com/microsoft/OpenRCA) — the benchmark and the
  CSV data layout this project speaks natively (ICLR 2025).
- [LangGraph](https://github.com/langchain-ai/langgraph) — the runtime
  underneath every agent in this repo.
