# Evaluation on OpenRCA

[OpenRCA (ICLR 2025)](https://github.com/microsoft/OpenRCA) ships 335
production-style failures across three systems (Bank, Telecom, Market) with
68 GB of CSV-formatted telemetry. This project ships a tiny synthetic Bank
scenario under `data/openrca_sample/` so you can verify the loop end-to-end
without the full download.

## 1. Run against the bundled sample

```bash
LLM_PROVIDER=mock python scripts/evaluate.py --system Bank
# -> evaluation_reports/predictions.csv
# -> stdout: component accuracy
```

The sample contains two queries (a payment-service latency spike and an
order-pipeline 5xx wave). Both ground-truth back to `order-service` (CPU
throttling cascading upstream).

> **Mock provider is a plumbing test, not a quality test.** The bundled
> mock LLM walks the agent through one investigation cycle so that the
> WebUI, SSE stream, HITL interrupts, and CSV writer all get exercised.
> It returns a canned answer rather than reasoning over the telemetry, so
> expect ~0 % component accuracy until you switch to a real provider.

## 2. Run against the real benchmark

```bash
git clone https://github.com/microsoft/OpenRCA.git /data/openrca
export OPENRCA_DATA_ROOT=/data/openrca
export OPENRCA_SYSTEM=Bank        # or Telecom / Market
export LLM_PROVIDER=anthropic     # or bedrock / openai
export ANTHROPIC_API_KEY=...

python scripts/evaluate.py --system Bank --max-cases 50
```

`predictions.csv` follows OpenRCA's submission schema: each row carries an
``index``, the original ``case_id``, latency, and a JSON ``prediction``
field shaped like:

```json
{
  "1": {
    "root cause occurrence datetime": "2024-03-15 10:00:30",
    "root cause component": "order-service",
    "root cause reason": "..."
  }
}
```

## 3. How predictions are scored locally

`scripts/evaluate.py` joins predictions to `record.csv` by row index and
reports **component accuracy**: a case is counted as correct iff the
ground-truth `root cause component` substring appears in the predicted one.
This matches the lenient grader OpenRCA uses for its component metric.

For an apples-to-apples submission to the OpenRCA leaderboard, run
predictions through OpenRCA's own grader — `predictions.csv` is already in
the expected schema.

## 4. Tuning tips

| Symptom                             | Knob to try                                            |
| ----------------------------------- | ------------------------------------------------------ |
| Planner stops too early             | Raise `MAX_INVESTIGATION_ITERATIONS` (default 8).      |
| Executor explores too many tools    | Lower `EXECUTOR_MAX_TOOL_CALLS` (default 8).           |
| Logs / metrics scans are too narrow | Increase `limit` in the executor prompt's examples.    |
| Mistakes a sibling component        | Switch the model (`ANTHROPIC_MODEL`) or enable HITL.   |

## 5. Reproducing a leaderboard submission

1. Pin model + provider in your `.env` for the run.
2. Run `evaluate.py` per system with `--max-cases` unset.
3. Concatenate the three `predictions.csv` files in the order required by
   the OpenRCA submission instructions.
4. Submit to the official grader.
