# Experimental record

The source project contains the complete private experiment records. This release reports only summarized, already-frozen results and does not ship raw case artifacts.

## Results retained

- Observation Masking: 30-case paired experiment reported 65.5% lower cumulative input tokens and 47.9% lower end-to-end latency. A same-terminal-status analysis reported 63.5% token reduction.
- Quality protocol: Contradicted claims were reported as 14.17% -> 2.32%; numerical consistency as 73.93% -> 86.50%.
- Controlled DAG benchmark: 2.02x speed-up under controlled scheduling conditions, not proof of overall live-business acceleration.
- Full Reflection: development-set Supported 90.38% -> 97.10%; it remains a candidate, not a generally validated default.

## Negative and incomplete results

Masking increased Unverifiable claims in the reported protocol. Reflection added inference cost. Risk-Aware and Dual-Risk did not establish a quality-cost advantage. Runtime-wide live-business acceleration was not proven. Independent generalization and human blind calibration remain incomplete. Evidence Read and recovery experiments include invalid or non-triggered records that must not be treated as successful recovery evidence.

## Provenance

The private source report and raw results remain in the original project. Before public release, a rights holder should verify the mapping from every number to its raw artifact and approve redistribution of this summary.

## Reproduction boundary

The public commands reproduce only the synthetic offline demo and benchmarks. They do not reproduce the private traffic-accident runs because the required videos, databases, visual artifacts, model access, and raw traces are intentionally excluded.
