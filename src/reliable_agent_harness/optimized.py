"""Evidence-aware optimized agent. Vanilla graph remains unchanged for comparison."""
import json, os, sqlite3, time, uuid, shutil
import tempfile
from typing import Any, Dict, List, TypedDict, Annotated
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from .client import invoke_with_tools, usage_from_message
from .schemas import AgentOutput
from .tools import tool_list
from .status_protocol import normalize_final_status
from backend.database import get_case_evidences

ERROR_POLICY={
 "no_image_evidence":{"retry":False,"alternative":False,"human":False},
 "replay_cache_not_found":{"retry":False,"alternative":True,"human":False},
 "video_unreadable":{"retry":False,"alternative":True,"human":True},
 "timeout":{"retry":True,"alternative":True,"human":True},
 "rate_limit":{"retry":True,"alternative":True,"human":True},
 "invalid_arguments":{"retry":True,"alternative":False,"human":True},
 "evidence_conflict":{"retry":False,"alternative":True,"human":True},
 "unknown_error":{"retry":False,"alternative":False,"human":True},
}

def persist_pre_tool_state(root, state, call, dbpath=None):
    """Durable pre-tool gate used before analyze_video is allowed to run."""
    if not root or call.get('name')!='analyze_video': return True
    os.makedirs(root,exist_ok=True); cid=state.get('case_id'); out=os.path.join(root,str(cid)+'_pre_tool.json')
    if os.path.exists(out):
        saved=json.loads(open(out,encoding='utf-8').read())
        if saved.get('case_id')==cid and saved.get('tool_call',{}).get('name')=='analyze_video' and os.path.exists(out+'.sqlite'): return True
        raise RuntimeError('pre_tool_capture_existing_state_invalid')
    dbpath=dbpath or os.environ.get('DATABASE_URL','').replace('sqlite:///','')
    if not dbpath or not os.path.exists(dbpath): raise RuntimeError('pre_tool_capture_business_db_missing')
    snapshot={'case_id':cid,'tool_call':{'name':call.get('name'),'id':call.get('id'),'args':call.get('args',{})},'memory':state.get('memory',{}),'tool_trace':state.get('tool_trace',[]),'route_trace':state.get('route_trace',[]),'messages':[{'type':type(m).__name__,'content':str(getattr(m,'content','')),'tool_calls':getattr(m,'tool_calls',[]),'tool_call_id':getattr(m,'tool_call_id',None)} for m in state.get('messages',[])]}
    if not snapshot['messages'] or snapshot['tool_call']['name']!='analyze_video': raise RuntimeError('pre_tool_capture_incomplete_state')
    tmp_json=out+'.tmp'; tmp_db=out+'.sqlite.tmp'; shutil.copyfile(dbpath,tmp_db)
    with open(tmp_json,'w',encoding='utf-8') as f: json.dump(snapshot,f,ensure_ascii=False,indent=2,default=str); f.flush(); os.fsync(f.fileno())
    os.replace(tmp_db,out+'.sqlite'); os.replace(tmp_json,out)
    check=json.loads(open(out,encoding='utf-8').read())
    if check.get('case_id')!=cid or check.get('tool_call',{}).get('name')!='analyze_video' or not check.get('messages') or not os.path.exists(out+'.sqlite'): raise RuntimeError('pre_tool_capture_validation_failed')
    return True

def mask_observations(messages):
 """Keep the message/function-call sequence while shrinking old tool payloads."""
 out=[]
 for m in messages:
  if isinstance(m,ToolMessage):
   try:
    raw=json.loads(m.content); data=raw.get('data',{}) if isinstance(raw,dict) else {}
    compact={'tool_name':raw.get('tool_name'),'status':raw.get('status'),'evidence_ids':raw.get('evidence_ids',[]),'error_code':raw.get('error_code')}
    if isinstance(data,dict):
     keep=('final_status','missing_evidence','details','evidence_adapter','model_version','accident_type','type_confidence','vehicle_count','risk_level','rules','review_requested','reason')
     compact['data']={k:data[k] for k in keep if k in data}
    out.append(ToolMessage(content=json.dumps(compact,ensure_ascii=False,default=str),tool_call_id=m.tool_call_id))
   except Exception: out.append(m)
  else: out.append(m)
 return out

def execute_with_recovery(invoke, args, failure_recovery=True, backoff_base=0.25):
 result=invoke(args); attempts=0
 fault_triggered=result.get("status")=="error"
 if failure_recovery and result.get("status")=="error":
  code,policy=classify_error(result)
  while attempts < 2 and policy.get("retry") and result.get("retryable"):
   attempts += 1; time.sleep(backoff_base*attempts); result=invoke(args); result["recovery_attempt"]=attempts
  if failure_recovery and result.get("status")=="error" and classify_error(result)[0]=="video_unreadable":
   old_mode=os.environ.get("AGENT_MODE"); os.environ["AGENT_MODE"]="replay"
   try:
    fallback=invoke(args); fallback["fallback_attempted"]=True
    fallback["fault_triggered"]=fault_triggered
    fallback["recovery_succeeded"]=fallback.get("status")=="success"
    fallback["fallback_source"]="shared_visual_cache" if fallback.get("status")=="success" else "none"
    result=fallback
   finally:
    if old_mode is None: os.environ.pop("AGENT_MODE",None)
    else: os.environ["AGENT_MODE"]=old_mode
  result["recovery_attempts"]=attempts
 return result

class OptimizedState(TypedDict, total=False):
 case_id:str; messages:Annotated[list,add_messages]; tool_trace:List[Dict[str,Any]]; memory:Dict[str,Any]; steps:int; max_steps:int; final:Dict[str,Any]; route_trace:List[Dict[str,Any]]; llm_calls:List[Dict[str,Any]]; dynamic_routing:bool; failure_recovery:bool; evidence_memory:bool; observation_masking:bool; evidence_read_enabled:bool
 failure_recovery: bool

def classify_error(result):
    msg=(result.get("error_message") or "").lower(); code=result.get("error_code") or "unknown_error"
    if "no_image_evidence" in msg: code="no_image_evidence"
    elif "无法打开" in msg or "unreadable" in msg: code="video_unreadable"
    elif "timeout" in msg: code="timeout"
    elif "rate" in msg: code="rate_limit"
    return code,ERROR_POLICY.get(code,ERROR_POLICY["unknown_error"])

def _memory(case_id, trace):
    try: ev=get_case_evidences(case_id)
    except Exception: ev=[]
    errors=[{"tool":x.get("tool_name"),"code":classify_error(x)[0]} for x in trace if x.get("status")=="error"]
    gate=next((x.get("data",{}) for x in reversed(trace) if x.get("tool_name")=="check_evidence_gate"),{})
    return {"case_id":case_id,"available_modalities":sorted(set(x.get("evidence_type") for x in ev)),"evidence_ids":[str(x.get("evidence_id")) for x in ev],"evidence_summaries":[{"id":str(x.get("evidence_id")),"type":x.get("evidence_type"),"status":x.get("analysis_status")} for x in ev],"completed_tools":list(dict.fromkeys(x.get("tool_name") for x in trace if x.get("status")=="success")),"missing_evidence":gate.get("missing_evidence",[]),"evidence_conflicts":gate.get("details",{}).get("type_conflict",False),"gate_status":gate.get("final_status"),"tool_errors":errors}

def build_optimized_graph(checkpointer=None, config=None):
 config=config or {}; all_tools=tool_list(); by_name={x.name:x for x in all_tools}
 def capture_pre_tool(state, call):
  root=config.get('capture_before_tool_dir')
  if not root or call.get('name')!='analyze_video': return True
  return persist_pre_tool_state(root,state,call)
  return True
 def candidates(state):
  evs=state.get("memory",{}).get("available_modalities",[]); done=set(state.get("memory",{}).get("completed_tools",[])); gate=state.get("memory",{}).get("gate_status"); trace=state.get("tool_trace",[]); allowed=[]; filtered={}
  for name,t in by_name.items():
   reason=None
   if name=="read_evidence_detail" and not state.get("evidence_read_enabled",False): reason="evidence_read_disabled"
   if reason:
    filtered[name]=reason; continue
   if not state.get("dynamic_routing",True): allowed.append(t); continue
   if name=="analyze_image_evidence" and "image" not in evs: reason="no_image_modality"
   elif name=="analyze_video" and "video" not in evs: reason="no_video_modality"
   elif name in done and name in {"analyze_video","analyze_image_evidence"}: reason="valid_cached_result"
   elif name=="generate_liability_suggestion" and gate!="evidence_ready": reason="gate_not_ready"
   if reason: filtered[name]=reason
   else: allowed.append(t)
  return allowed,filtered
 def decide(state):
  if state.get("steps",0)>=state.get("max_steps",8): return {"final":{"status":"failed","reason":"max_steps"}}
  usable,filtered=candidates(state); started=time.perf_counter(); history=state.get("messages",[])
  if state.get("observation_masking",False):
   context=mask_observations(history)
  elif state.get("evidence_memory",True):
   recent=history[-4:] if len(history)>1 else history
   context=history[:1]+[HumanMessage(content="STRUCTURED_EVIDENCE_MEMORY="+json.dumps(state.get("memory",{}),ensure_ascii=False,default=str))]+recent
  else: context=history
  msg=invoke_with_tools(context,usable,closure=True)
  rt=list(state.get("route_trace",[])); rt.append({"step":state.get("steps",0)+1,"candidate_tools":[x.name for x in usable]+list(filtered),"available_tools":[x.name for x in usable],"filtered_tools":filtered,"llm_selected":[x.get("name") for x in getattr(msg,"tool_calls",[])]})
  usage=usage_from_message(msg); usage["request_status"]="success"; usage["latency_ms"]=int((time.perf_counter()-started)*1000)
  return {"messages":[msg],"steps":state.get("steps",0)+1,"route_trace":rt,"llm_calls":list(state.get("llm_calls",[]))+[usage]}
 def route(state):
  if state.get("final"): return "end"
  last=state["messages"][-1]; return "tools" if getattr(last,"tool_calls",[]) else "finalize"
 def execute(state):
  trace=list(state.get("tool_trace",[])); msgs=[]
  for call in state["messages"][-1].tool_calls:
   name=call["name"]; result=None
   capture_pre_tool(state,call)
   if name not in by_name or name not in [x.name for x in candidates(state)[0]]:
    result={"tool_name":name,"status":"error","error_code":"ROUTE_BLOCKED","error_message":"tool filtered by evidence-aware router","retryable":False}
   else:
    result=execute_with_recovery(by_name[name].invoke,call.get("args",{}),state.get("failure_recovery",True))
    # Recovery is deliberately bounded and only applies to transient or
    # argument-validation failures. Deterministic missing-evidence errors are
    # never retried.
    if False and state.get("failure_recovery", True) and result.get("status")=="error":
     failure_class,policy=classify_error(result)
     attempts=0
     while attempts < 2 and policy.get("retry") and result.get("retryable"):
      attempts += 1; time.sleep(0.25 * attempts)
      retry_result=by_name[name].invoke(call.get("args",{}))
      retry_result["recovery_attempt"] = attempts
      result=retry_result
      if result.get("status")!="error": break
     if attempts: result["recovery_attempts"] = attempts
   if result.get("status")=="error": result["failure_class"],result["recovery_policy"]=classify_error(result)
   trace.append(result); msgs.append(ToolMessage(content=json.dumps(result,ensure_ascii=False,default=str),tool_call_id=call["id"]))
  return {"messages":msgs,"tool_trace":trace,"memory":_memory(state["case_id"],trace)}
 def finalize(state):
  gate=next((x.get("data",{}) for x in reversed(state.get("tool_trace",[])) if x.get("tool_name")=="check_evidence_gate"),{})
  evidence_ids=state.get("memory",{}).get("evidence_ids",[])
  summary=str(state["messages"][-1].content)[:2000]
  status,reason=normalize_final_status(state.get("tool_trace",[]),gate,summary,evidence_ids)
  return {"final":AgentOutput(status=status,summary=summary,evidence_ids=evidence_ids,reason=reason).model_dump()}
 g=StateGraph(OptimizedState); g.add_node("decide",decide); g.add_node("tools",execute); g.add_node("finalize",finalize); g.set_entry_point("decide"); g.add_conditional_edges("decide",route,{"tools":"tools","finalize":"finalize","end":END}); g.add_edge("tools","decide"); g.add_edge("finalize",END); return g.compile(checkpointer=checkpointer or MemorySaver())

def run_optimized_agent(case_id, thread_id=None, max_steps=8, checkpoint_path=None, config=None):
 tid=thread_id or str(uuid.uuid4()); conn=None
 if checkpoint_path:
  os.makedirs(os.path.dirname(os.path.abspath(checkpoint_path)),exist_ok=True); conn=sqlite3.connect(checkpoint_path,check_same_thread=False); saver=SqliteSaver(conn); saver.setup()
 else: saver=None
 config=config or {}; initial={"case_id":case_id,"messages":[HumanMessage(content=f"分析案件 {case_id}，只使用当前可用证据，证据不足时请求人工复核。")],"tool_trace":[],"route_trace":[],"llm_calls":[],"memory":_memory(case_id,[]),"steps":0,"max_steps":max_steps,"dynamic_routing":config.get("dynamic_routing",True),"failure_recovery":config.get("failure_recovery",True),"evidence_memory":config.get("evidence_memory",True)}
 initial["evidence_memory"]=config.get("evidence_memory",False)
 initial["observation_masking"]=config.get("observation_masking",False)
 initial["evidence_read_enabled"]=config.get("evidence_read_enabled",False)
 result=build_optimized_graph(saver,config).invoke(initial,{"configurable":{"thread_id":tid}})
 out={"run_id":tid,"thread_id":tid,"final":result.get("final"),"tool_trace":result.get("tool_trace",[]),"route_trace":result.get("route_trace",[]),"memory":result.get("memory",{}),"llm_calls":result.get("llm_calls",[])}
 if conn: conn.close()
 return out
