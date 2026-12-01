import json
import os
import sqlite3
import uuid
from typing import Annotated, Any, Dict, List, TypedDict
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from .client import invoke_with_tools
from .schemas import AgentOutput
from .tools import tool_list

class AgentState(TypedDict, total=False):
    case_id: str; messages: Annotated[list, add_messages]; tool_trace: List[Dict[str,Any]]
    steps: int; max_steps: int; final: Dict[str,Any]; hard_gate: Dict[str,Any]

def build_agent_graph(checkpointer=None):
    tools=tool_list(); by_name={t.name:t for t in tools}
    def decide(state):
        if state.get("steps",0)>=state.get("max_steps",8):
            return {"final":{"status":"failed","summary":"达到最大工具调用步数","reason":"max_steps"}}
        msg=invoke_with_tools(state.get("messages",[]),tools)
        return {"messages":[msg],"steps":state.get("steps",0)+1}
    def route(state):
        if state.get("final"): return "end"
        last=state["messages"][-1]
        return "tools" if getattr(last,"tool_calls",[]) else "finalize"
    def execute(state):
        last=state["messages"][-1]; trace=list(state.get("tool_trace",[])); msgs=[]
        for call in last.tool_calls:
            name=call["name"]; args=call.get("args",{})
            if name not in by_name: data={"tool_name":name,"status":"error","error_code":"UNAUTHORIZED_TOOL","error_message":"tool not registered","retryable":False}
            else:
                data=by_name[name].invoke(args)
            trace.append(data); msgs.append(ToolMessage(content=json.dumps(data,ensure_ascii=False,default=str),tool_call_id=call["id"]))
        return {"messages":msgs,"tool_trace":trace}
    def finalize(state):
        text=state["messages"][-1].content if state.get("messages") else ""
        gate=next((x for x in reversed(state.get("tool_trace",[])) if x.get("tool_name")=="check_evidence_gate"),{})
        gd=gate.get("data",{}); status="completed"
        if gd.get("final_status") in ("insufficient_evidence","needs_manual_review") or any(x.get("tool_name")=="request_human_review" and x.get("status")=="success" for x in state.get("tool_trace",[])): status="needs_human_review"
        return {"final":AgentOutput(status=status,summary=str(text)[:2000],evidence_ids=sum((x.get("evidence_ids",[]) for x in state.get("tool_trace",[])),[]),reason=gd.get("final_status","")).model_dump()}
    g=StateGraph(AgentState); g.add_node("decide",decide); g.add_node("tools",execute); g.add_node("finalize",finalize)
    g.set_entry_point("decide"); g.add_conditional_edges("decide",route,{"tools":"tools","finalize":"finalize","end":END}); g.add_edge("tools","decide"); g.add_edge("finalize",END)
    return g.compile(checkpointer=checkpointer or MemorySaver())

def run_agent(case_id: str, thread_id: str|None=None, max_steps: int=8, checkpointer=None, checkpoint_path: str|None=None):
    tid=thread_id or str(uuid.uuid4())
    conn=None
    if checkpointer is None and checkpoint_path:
        os.makedirs(os.path.dirname(os.path.abspath(checkpoint_path)), exist_ok=True)
        conn=sqlite3.connect(checkpoint_path, check_same_thread=False)
        checkpointer=SqliteSaver(conn); checkpointer.setup()
    graph=build_agent_graph(checkpointer)
    initial={"case_id":case_id,"messages":[HumanMessage(content=f"分析案件 {case_id}，自主选择工具并在证据不足时请求人工复核。")],"tool_trace":[],"steps":0,"max_steps":max_steps}
    result=graph.invoke(initial,{"configurable":{"thread_id":tid}})
    output={"run_id":tid,"state":result,"final":result.get("final"),"tool_trace":result.get("tool_trace",[])}
    if conn: conn.close()
    return output

def run_agent_with_interrupt_resume(case_id: str, thread_id: str, checkpoint_path: str, max_steps: int = 8):
    """Real pause before tool execution, then resume the same SQLite thread."""
    os.makedirs(os.path.dirname(os.path.abspath(checkpoint_path)), exist_ok=True)
    conn=sqlite3.connect(checkpoint_path, check_same_thread=False); saver=SqliteSaver(conn); saver.setup()
    graph=build_agent_graph(saver)
    initial={"case_id":case_id,"messages":[HumanMessage(content=f"分析案件 {case_id}，自主选择工具并在证据不足时请求人工复核。")],"tool_trace":[],"steps":0,"max_steps":max_steps}
    cfg={"configurable":{"thread_id":thread_id}}
    paused=graph.invoke(initial,cfg,interrupt_before=["tools"])
    resumed=graph.invoke(None,cfg)
    conn.close()
    return {"paused_steps":paused.get("steps",0),"resumed":resumed,"tool_trace":resumed.get("tool_trace",[]),"final":resumed.get("final")}
