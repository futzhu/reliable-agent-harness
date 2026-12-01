# Reliable Agent Harness

A small Python harness for tool-calling agent loops, evidence-aware context handling, checkpointing, bounded execution, and reproducible evaluation.

This repository is a selective, sanitized release of a traffic-accident agent project. The offline example uses synthetic replay data and does not call a paid model, access private case data, or reproduce legal-liability decisions.

## Capabilities

- Framework-independent multi-turn tool-calling runtime with validation, idempotency, checkpoints, traces, and bounded DAG execution.
- Observation masking that preserves the message/tool-call structure while compacting older tool payloads.
- Evidence-grounded deterministic checks and risk-aware routing signals.
- Optional LangGraph/Qwen-compatible integration retained as an integration reference; production video, database, and model credentials are external dependencies.

## Quick start

```bash
python -m venv .venv
python -m pip install -e ".[dev]"
python examples/offline_demo.py
pytest -q
ruff check src tests examples
```

The demo writes only ignored files under `.demo/` and prints a synthetic evidence trace. It is not a live accident-analysis run.

## Optional live integration

```bash
python -m pip install -e ".[live]"
copy .env.example .env
```

Set credentials only in the local environment. Never commit `.env` or API keys. A live deployment also requires an authorized case database, evidence artifacts, video tooling, and a configured Evidence Gate. Those assets are intentionally not included.

## Architecture

```text
LLM adapter (optional) -> tool registry -> runtime state machine
                                  |              |
                                  v              v
                         evidence checks     checkpoint + trace
                                  |
                                  v
                         safe terminal status
```

See [docs/architecture.md](docs/architecture.md), [docs/source_map.md](docs/source_map.md), and [docs/experiments.md](docs/experiments.md).

For interview-oriented source walkthroughs, see [docs/interview_guide.md](docs/interview_guide.md). Synthetic benchmarks are available at `benchmarks/benchmark_dag.py` and `benchmarks/benchmark_masking.py`.

```bash
python benchmarks/benchmark_dag.py --tasks 4 --delay-ms 10 --parallelism 2 --repeats 2
python benchmarks/benchmark_masking.py --tool-messages 8 --payload-chars 2000 --repeats 2
```

The benchmarks use synthetic tools and measure scheduling or character reduction only. They do not call an external model or access private business data. The public demo is a replay-style synthetic example; live Qwen, video, database, and Evidence Gate integrations remain external dependencies.

## Reported experiments

The original private project reported the following, with separate protocols and limitations:

| Experiment | Reported result |
|---|---:|
| 30-case Observation Masking comparison | 65.5% lower cumulative tokens; 47.9% lower end-to-end latency |
| Same-terminal-status subset | 63.5% lower tokens |
| Controlled DAG scheduler benchmark | 2.02x speed-up |
| 5-case development Full Reflection | Supported 90.38% -> 97.10% |
| Contradicted claims | 14.17% -> 2.32% in the reported quality protocol |
| Numerical consistency | 73.93% -> 86.50% in the reported quality protocol |

These are not a single combined production result. The original evaluation also recorded higher Unverifiable rates for masking, Reflection cost, negative Risk-Aware/Dual-Risk results, no proven overall live-business Runtime speed-up, incomplete independent generalization, and pending human calibration. See [docs/experiments.md](docs/experiments.md).

## License

This project is licensed under the [Apache License 2.0](LICENSE). Commercial use, modification, and redistribution are permitted subject to the license conditions, notices, and attribution requirements.

## Scope and license

This release excludes real videos, private databases, checkpoints, keys, model weights, raw sensitive traces, and other non-distributable materials. The included source is distributed under the Apache License 2.0; live business integrations remain subject to their separate data and service access requirements.
