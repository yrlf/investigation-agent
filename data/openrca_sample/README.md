# OpenRCA-style sample dataset

A tiny synthetic dataset that mirrors the layout of the real
[OpenRCA](https://github.com/microsoft/OpenRCA) benchmark, just enough to
exercise the agent end-to-end without downloading the full 68 GB.

```
Bank/
├── query.csv       # the questions the agent should answer
├── record.csv      # ground-truth root cause for each query (UTC)
└── telemetry/2024_03_15/
    ├── log/        # one CSV per component
    ├── metric/
    └── trace/
```

The shipped scenario covers a single Bank-system fault on 2024-03-15:
**order-service** hits a CPU resource cap and cascades 500 ms latency to
the upstream **payment-service**. To create your own scenarios, drop
additional CSVs into the dated telemetry subfolders — the
`OpenRCADataSource` adapter probes column names so most schemas just work.

To use the **real** OpenRCA dataset instead, set:

```
OPENRCA_DATA_ROOT=/path/to/openrca
OPENRCA_SYSTEM=Bank   # or Telecom / Market
```
