# 面试学习指南

## 项目背景

交通事故辅助研判 Agent 同时面对工具调用、证据完整性、人工复核和长上下文成本问题。本项目把可复用的 Agent Runtime 与真实业务适配层分开，公开版本只保留脱敏核心和合成离线 Demo。

## 架构

详见 [architecture.md](architecture.md)。主链路是 LLM Adapter → Runtime → Tool Registry → Schema Validation → Tool Execution → Evidence Gate → Terminal Status；Checkpoint、Trace、Masking 和 Human Review 是横向约束。

## 关键设计

1. Runtime 框架无关：便于替换 LangGraph 或模型客户端，同时保留状态、工具和安全协议。
2. DAG 与并发上限：无依赖只读工具可以并行，但 Semaphore 防止资源失控；真实业务是否可并行必须另行验证。
3. Observation Masking：压缩旧的大体积 ToolMessage，保留消息类型、顺序、tool_call_id 和最近观察；字符减少不等于 Token 或语义质量提升。
4. Evidence Gate：Gate 未通过时终态只能是人工复核或失败，不能由模型文本覆盖安全状态。
5. SQLite Checkpoint：当前公开 Runtime 保存 phase 与 state，支持本地恢复；它不是完整消息历史或分布式事务恢复系统。

## 实验边界

30 案 Masking 结果为累计输入 Token 降低 65.5%、端到端时延降低 47.9%；这是冻结的业务配对实验，不等于公开 Demo 的测量结果。受控 DAG Benchmark 报告 2.02×，仅适用于受控调度条件。Full Reflection 在 5 案开发集 Supported 为 90.38%→97.10%，仍是候选策略。Masking 的 Unverifiable 上升、Reflection 成本增加、Risk-Aware/Dual-Risk 负向结果、Runtime 未证明整体线上加速，以及独立泛化和人工校准未完成，都必须保留。

## 常见追问

1. **为什么不用框架锁定？** Runtime 将循环、工具和状态协议独立出来，便于测试和迁移。
2. **为什么需要 Semaphore？** `gather` 只表达并发，不限制并发规模；Semaphore 提供显式上限。
3. **DAG 如何防止错误传播？** 先校验未知依赖和环，再按层执行；失败节点被依赖节点跳过。
4. **如何防止重复写入？** 工具调用带幂等键，重复执行返回已提交结果；写工具重复并行调用被拒绝。
5. **Checkpoint 保存什么？** 当前公开实现保存 phase 和 state，不能声称完整会话恢复。
6. **Masking 会不会丢证据？** 只压缩较早的大 ToolMessage，保留结构和最近窗口；业务证据回读需额外授权适配层。
7. **Gate 与报告是什么关系？** 报告文本不能绕过 Gate；未通过时输出安全复核终态。
8. **为什么不把 2.02× 写成线上加速？** 它来自合成/受控调度条件，不能替代完整视频业务测量。
9. **为什么记录 Unverifiable？** 参考证据不足时不能把未知强行判成错误。
10. **如何测试外部模型？** 公开 CI 只测离线核心；真实 Qwen 需要外部授权和业务资产。
11. **为什么保留负向实验？** 负向结果能说明机制边界，避免选择性报告。
12. **如何处理超时？** 工具有 per-tool timeout，异常进入统一失败路径；生产重试策略需由适配层配置。
13. **DAG 能否并行写数据库？** 默认不应并行共享写入；工具副作用和事务边界必须先证明安全。
14. **怎样验证质量？** Judge 只能针对工具观测参考，不是专家责任金标准；人工校准仍是外部待办。
15. **公开版能做什么？** 安装、运行合成 Demo、阅读 Runtime 和执行自动化测试；不能直接处理真实事故数据。
