# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] — 2026-04

The OSS refactor. The agent is no longer tied to AWS-internal tooling.

### Added
- Pluggable `DataSource` protocol with an OpenRCA CSV adapter
  (`src/datasources/`).
- LLM provider factory supporting Anthropic, Bedrock, OpenAI, and a
  deterministic `mock` for offline / CI runs (`src/llm/`).
- Tiny synthetic Bank scenario under `data/openrca_sample/` so the
  end-to-end demo runs without downloading the full benchmark.
- `scripts/evaluate.py` to run a slice of an OpenRCA system and emit a
  prediction CSV that matches the OpenRCA submission schema.
- `Dockerfile`, `docker-compose.yml`, GitHub Actions CI, MIT `LICENSE`,
  `.env.example`, `pyproject.toml`.

### Changed
- Executor tools rewritten as `query_logs` / `query_metrics` /
  `query_traces` / `list_components` over a `DataSource`.
- Ingestion agent is now deterministic: it resolves either an OpenRCA case
  id (`case:<System>/<index>`) or a free-form description.
- WebUI relocated from `executor_webui/` to `webui/`; new dark-mode UI.

### Removed
- AWS-internal residue: `isengardcli`, IsenLink helpers, MCP-only ticket
  ingestion, internal RAG pipelines, dead `app.py` / `app_v2.py` split.
- Reflection agent (was orphan code referencing missing state fields).
