import os
from typing import Any, List
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

SYSTEM_PROMPT = """你是交通事故分析业务 Agent。必须通过工具获取事实，不能编造证据。
自主选择下一步工具，不要按固定顺序调用。证据不足或存在未解决冲突时必须请求人工复核，不能给出确定性责任比例。
完成时只输出结构化结论：status(completed/needs_human_review/insufficient_evidence)、summary、missing_evidence、reason。
"""

def build_llm():
    key = os.getenv("QWEN_TEXT_API_KEY") or os.getenv("QWEN_API_KEY")
    if not key:
        raise RuntimeError("QWEN_TEXT_API_KEY/QWEN_API_KEY 未配置")
    base = os.getenv("QWEN_TEXT_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    model = os.getenv("QWEN_TEXT_MODEL", os.getenv("QWEN_MODEL", "qwen-plus"))
    timeout=float(os.getenv("QWEN_TEXT_TIMEOUT_SEC", "180"))
    retries=int(os.getenv("QWEN_TEXT_MAX_RETRIES", "0"))
    return ChatOpenAI(api_key=key, base_url=base, model=model, temperature=0.1, timeout=timeout, max_retries=retries)

CLOSURE_SYSTEM_PROMPT = "You are a traffic-accident analysis Agent. Produce an evidence-supported auxiliary report, not a final legal ruling. Review is required for insufficient evidence, blocking conflict, unrecoverable failure, or explicit human confirmation. If Evidence Gate is evidence_ready with no blocking conflict, produce a conditional report with limitations and evidence IDs; do not request review merely because uncertainty exists. Never invent facts or bypass the Gate."
def invoke_with_tools(messages: List[BaseMessage], tools: list[Any], closure=False):
    return build_llm().bind_tools(tools).invoke([SystemMessage(content=CLOSURE_SYSTEM_PROMPT if closure else SYSTEM_PROMPT), *messages])

def usage_from_message(msg):
    u=getattr(msg,"usage_metadata",None) or getattr(msg,"response_metadata",{}).get("token_usage",{}) or {}
    return {"prompt_tokens":u.get("input_tokens",u.get("prompt_tokens")),"completion_tokens":u.get("output_tokens",u.get("completion_tokens")),"total_tokens":u.get("total_tokens"),"model_name":getattr(msg,"response_metadata",{}).get("model_name") or os.getenv("QWEN_TEXT_MODEL",os.getenv("QWEN_MODEL","qwen-plus"))}
