# Reliable Agent Harness

一个面向工具调用 Agent、证据约束上下文、Checkpoint、失败边界和可复现实验的轻量 Python Harness。

本仓库是交通事故 Agent 的选择性脱敏发布版本。离线 Demo 仅使用合成回放数据，不调用付费模型、不访问真实案件数据，也不代表法律责任判断能力。

## 快速开始

```bash
python -m venv .venv
python -m pip install -e ".[dev]"
python examples/offline_demo.py
pytest -q
ruff check src tests examples
```

Live 模式需要额外的授权数据库、视觉工具、Evidence Gate 和模型配置，这些内容没有随仓库发布。真实密钥只能放在本地 `.env`，不得提交。

## 核心模块

- `runtime.py`：多轮工具调用、参数校验、状态机、Checkpoint、幂等和受控 DAG。
- `optimized.py`：原有 LangGraph 优化执行参考，包含动态工具过滤、Masking 和有限恢复。
- `verification.py`：独立的确定性证据检查与风险路由信号。
- `client.py`：可选的 Qwen/OpenAI-compatible 客户端封装。

架构图见 [docs/architecture.md](docs/architecture.md)，面试学习指南见 [docs/interview_guide.md](docs/interview_guide.md)。可运行合成 Benchmark：

```bash
python benchmarks/benchmark_dag.py --tasks 4 --delay-ms 10 --parallelism 2 --repeats 2
python benchmarks/benchmark_masking.py --tool-messages 8 --payload-chars 2000 --repeats 2
```

Benchmark 不调用外部模型、不访问真实业务数据库，只测受控调度和字符级压缩；公开 Demo 也不代表真实模型推理。

## 实验限制

原项目报告了 30 案 Observation Masking 累计 Token 降低 65.5%、端到端时延降低 47.9%，以及受控 DAG Benchmark 2.02x 加速；5 案开发集 Full Reflection 的 Supported 比例为 90.38%→97.10%。这些指标来自不同协议，不能合并为同一最终生产系统收益。Masking 的 Unverifiable 上升、Reflection 成本增加、Risk-Aware/Dual-Risk 负向结果、缺少独立泛化和人工校准均必须保留。

完整说明见 `docs/experiments.md`。代码权属已获得公开发布授权。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)。在遵守许可证条款、声明和归属要求的前提下，允许商业使用、修改和再分发。
