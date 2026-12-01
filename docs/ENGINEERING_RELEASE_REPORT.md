# Engineering Release Report

## Scope

This branch strengthens the public, offline-safe repository without changing the frozen business algorithms or accessing private accident assets.

## Changes

- Added `RuntimeConfig` validation for positive `max_steps` and `max_parallel`.
- Applied `RuntimeConfig.max_parallel` to `Runtime.execute_dag()` with an `asyncio.Semaphore`.
- Added DAG run identity and parameter-aware idempotency keys; the idempotency map remains Runtime-memory-only.
- Rejected duplicate ready-batch calls to the same non-read-only tool while allowing bounded read-only concurrency.
- Added explicit DAG task `tool` support, preserving task IDs when several DAG nodes call the same tool.
- Preserved topological validation, failure propagation, timeout handling, and idempotency.
- Added extended synthetic runtime and verification tests.
- Added synthetic DAG and Observation Masking benchmarks.
- Added Mermaid architecture documentation and a Chinese interview guide.
- Updated README files, experiment limitations, and CI to exercise the new tests and smoke benchmarks.

## Validation

Executed in the public repository branch, without paid APIs or private data:

```text
python -m pip install -e ".[dev]"       exit 0
ruff check ... tests examples benchmarks exit 0
pytest -q                               14 passed
python examples/offline_demo.py        exit 0
benchmark_dag.py                        exit 0
benchmark_masking.py                    exit 0
```

The test run emitted one pre-existing third-party deprecation warning from the installed pytest/anyio plugin. It did not affect the exit code.

## Measured synthetic benchmark results

Latest required run: 5 tasks, 10 ms delay, parallelism 2, and 3 repeats. Sequential median was 95.3230 ms; bounded DAG median was 65.6205 ms; measured speedup was 1.4526x. This is a controlled synthetic scheduling measurement, not a traffic-accident or end-to-end business result.

For the latest masking run, 8 synthetic ToolMessages were tested with keep_recent windows 0, 2, 4, and 8, with 3 repeats per setting. Message count and tool-call IDs were preserved; character reductions were 58.2%, 43.65%, 29.1%, and 0%. Character reduction is not token reduction and does not establish semantic quality.

Earlier smoke run (superseded): 4 tasks, 10 ms delay, parallelism 2, and 2 repeats:

- Sequential median: 75.4624 ms.
- Bounded DAG median: 51.8614 ms.
- Measured speedup: 1.4551×.

This is a controlled synthetic scheduling measurement, not a traffic-accident or end-to-end business result.

With 8 synthetic ToolMessages, 2,000 characters each, `keep_recent=4`, and 2 repeats:

- Message count and tool-call IDs were preserved.
- Character reduction was 29.1% for older observations.
- This is not a token measurement and does not establish semantic quality.

## Safety and publication boundary

No API call, real database, video, checkpoint, private trace, model weight, or credential was used. Existing local internal reports remain untracked and were not added to this branch. Historical V2/V3 experiment artifacts were not rerun or modified.

