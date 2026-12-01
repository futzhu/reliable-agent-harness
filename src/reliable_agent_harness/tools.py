import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from backend.database import (
    get_case, get_case_evidences, get_evidence_consistency_check,
    get_rules, create_operation_log, create_evidence_record, update_evidence_record, operation_log_exists,
)
from backend.evidence_gate_controller import get_gate_controller
from backend.agent.evidence_read import read_evidence_detail

ROOT = Path(__file__).resolve().parents[2]
_FAULT_CALLS = {}

def _result(name: str, started: float, data=None, evidence_ids=None, error=None, retryable=False):
    return {
        "tool_name": name, "status": "error" if error else "success", "data": data or {},
        "evidence_ids": evidence_ids or [], "error_code": "TOOL_ERROR" if error else None,
        "error_message": str(error) if error else None, "retryable": retryable,
        "latency_ms": int((time.perf_counter()-started)*1000),
    }

def _case(case_id: str):
    case = get_case(case_id)
    if not case:
        raise ValueError(f"case_not_found:{case_id}")
    return case

class CaseArg(BaseModel):
    case_id: str = Field(min_length=1, max_length=255)

class VideoArg(CaseArg):
    video_path: Optional[str] = None

class ReviewArg(CaseArg):
    reason: str = Field(min_length=1, max_length=2000)

class EvidenceReadArg(CaseArg):
    evidence_id: str = Field(min_length=1, max_length=64)

def read_evidence_detail_tool(case_id: str, evidence_id: str) -> dict:
    s=time.perf_counter()
    try:
        out=read_evidence_detail(case_id,evidence_id)
        if out.get('status')=='error': return _result('read_evidence_detail',s,error=out.get('error_code'))
        return _result('read_evidence_detail',s,out,[str(evidence_id)])
    except Exception as e: return _result('read_evidence_detail',s,error=e)

def get_case_evidence_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id); ev=get_case_evidences(case_id)
        return _result("get_case_evidence",s,{"case":_case(case_id),"evidence":ev},[str(x.get("evidence_id")) for x in ev])
    except Exception as e: return _result("get_case_evidence",s,error=e)

def analyze_video_tool(case_id: str, video_path: Optional[str] = None) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id)
        fault=os.getenv('AGENT_FAULT_MODE','').strip()
        if fault and os.getenv("AGENT_MODE", "live") != "replay":
            _FAULT_CALLS[fault]=_FAULT_CALLS.get(fault,0)+1
            once=os.getenv('AGENT_FAULT_ONCE','1')=='1'
            if (not once) or _FAULT_CALLS[fault]==1:
                retryable=fault in ('timeout','rate_limit')
                return _result('analyze_video',s,error=fault,retryable=retryable)
        if os.getenv("AGENT_MODE", "live") == "replay":
            ev=get_case_evidences(case_id)
            for item in ev:
                try:
                    meta=json.loads(item.get("extra_data") or "{}"); ad=Path(meta.get("data_provenance",{}).get("artifact_dir") or "")
                    cached=Path(str(meta.get("cache_source") or ""))
                    if not cached.is_file(): cached=ad/"keyframe_result.json"
                    if not cached.is_file():
                        cached=ROOT/"outputs"/"stage1_5_benchmark"/"visual_cache"/(case_id+".json")
                    if cached.exists():
                        cached_result=json.loads(cached.read_text(encoding="utf-8"))
                        adapter=cached_result.get("evidence_adapter",{})
                        if not adapter or not cached_result.get("model_version"):
                            return _result("analyze_video",s,error="replay_cache_invalid")
                        old=meta.copy(); old["visual_analysis"]=cached_result; old["evidence_adapter"]=adapter; old["cache_source"]=str(cached)
                        update_evidence_record(item["evidence_id"],{"analysis_status":"completed","related_stage":"video-processing-replay","metadata":old})
                        return _result("analyze_video",s,{"mode":"replay","cache_source":str(cached),"result":cached_result,"evidence_adapter":adapter},[str(item.get("evidence_id"))])
                except Exception: pass
            return _result("analyze_video",s,error="replay_cache_not_found")
        if video_path:
            p=Path(video_path).resolve()
            allowed=[ROOT]
            allowed.extend(Path(x).resolve() for x in os.getenv("AGENT_ALLOWED_VIDEO_ROOTS","").split(os.pathsep) if x.strip())
            if not any(p == a or a in p.parents for a in allowed): raise ValueError("video_path_outside_authorized_roots")
        else:
            ev=get_case_evidences(case_id); paths=[e.get("file_path") for e in ev if e.get("evidence_type")=="video"]
            if not paths: return _result("analyze_video",s,error="no_video_evidence")
            p=Path(paths[0]); p=p if p.is_absolute() else ROOT/p
        from backend.video_keyframe import extract_keyframes
        data=extract_keyframes(p)
        compact={k:v for k,v in data.items() if k not in ("keyframes",)}
        compact["keyframe_count"]=len(data.get("keyframes",[]))
        compact["keyframes"]= [{k:v for k,v in x.items() if k not in ("image_url","image_base64")} for x in data.get("keyframes",[])]
        evidence=data.get("evidence") or {}
        meta=evidence.get("dominant_cluster_meta") or {}
        # Shared, auditable adapter: these are derived from actual visual output,
        # never from the predicted accident class or reference labels.
        vehicle_count=int(data.get("vehicle_count") or 0)
        keyframe_count=len(data.get("keyframes",[]))
        keyframe_quality=round(min(1.0, (keyframe_count/5.0) * float(meta.get("coverage",0.0)) * float(meta.get("continuity",0.0))),4)
        score_parts=[vehicle_count >= 2, keyframe_count >= 3, float(meta.get("coverage",0)) >= .5, float(meta.get("continuity",0)) >= .5, bool(evidence.get("pair_metrics"))]
        evidence_score=int(round(sum(score_parts)/len(score_parts)*10))
        compact["evidence_adapter"]={"evidence_score":evidence_score,"keyframe_quality":keyframe_quality,"visible_vehicle_count":vehicle_count,"source":"visual_output","formula":"5 boolean checks: vehicles>=2, keyframes>=3, cluster coverage>=.5, continuity>=.5, pair_metrics present"}
        cache_dir=ROOT/"outputs"/"stage1_5_benchmark"/"visual_cache"; cache_dir.mkdir(parents=True,exist_ok=True)
        cache_path=cache_dir/(case_id+".json"); cache_path.write_text(json.dumps(compact,ensure_ascii=False,default=str),encoding="utf-8")
        compact["cache_source"]=str(cache_path)
        for item in get_case_evidences(case_id):
            if item.get("evidence_type")=="video":
                old=json.loads(item.get("extra_data") or "{}")
                old["visual_analysis"]=compact
                old["evidence_adapter"]=compact["evidence_adapter"]
                old["cache_source"]=str(cache_path)
                update_evidence_record(item["evidence_id"],{"analysis_status":"completed","related_stage":"video-processing","metadata":old})
                break
        return _result("analyze_video",s,compact,[str(x.get("evidence_id")) for x in get_case_evidences(case_id) if x.get("evidence_type")=="video"])
    except Exception as e: return _result("analyze_video",s,error=e,retryable=True)

def analyze_image_evidence_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id); ev=get_case_evidences(case_id)
        from backend.video_keyframe import analyze_image_with_yolo
        images=[e for e in ev if e.get("evidence_type")=="image"]
        if not images: return _result("analyze_image_evidence",s,error="no_image_evidence")
        out=[]
        for item in images:
            p=Path(item.get("file_path", "")); p=p if p.is_absolute() else ROOT/p
            out.append(analyze_image_with_yolo(str(p)))
        return _result("analyze_image_evidence",s,{"images":out},[str(x.get("id")) for x in images])
    except Exception as e: return _result("analyze_image_evidence",s,error=e,retryable=True)

def check_evidence_consistency_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try: return _result("check_evidence_consistency",s,get_evidence_consistency_check(case_id))
    except Exception as e: return _result("check_evidence_consistency",s,error=e)

def check_evidence_gate_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id); ev=get_case_evidences(case_id)
        meta={}; visual={}
        for x in ev:
            try:
                raw=json.loads(x.get("extra_data") or "{}"); meta.update(raw.get("evidence_adapter",{})); visual.update(raw.get("visual_analysis",{}))
            except Exception: pass
        adapter=meta or visual.get("evidence_adapter",{})
        data=get_gate_controller().get_gate_decision({"view_type":adapter.get("view_type",0),"visible_vehicle_count":adapter.get("visible_vehicle_count",visual.get("vehicle_count",0)),"type_conflict":adapter.get("type_conflict",False),"evidence_score":adapter.get("evidence_score",0),"missing_evidence":adapter.get("missing_evidence",[]),"keyframe_quality":adapter.get("keyframe_quality",0.0),"yolo_conf":visual.get("type_confidence",0.0)})
        data["input_trace"]={"evidence_score":adapter.get("evidence_score",0),"keyframe_quality":adapter.get("keyframe_quality",0.0),"visible_vehicle_count":adapter.get("visible_vehicle_count",visual.get("vehicle_count",0)),"source":"database.evidences.extra_data.evidence_adapter"}
        return _result("check_evidence_gate",s,data,[str(x.get("evidence_id")) for x in ev])
    except Exception as e: return _result("check_evidence_gate",s,error=e)

def search_matched_rules_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try:
        c=_case(case_id); rules=get_rules({"accident_type": c.get("accident_type","")})
        return _result("search_matched_rules",s,{"rules":rules})
    except Exception as e: return _result("search_matched_rules",s,error=e)

def request_human_review_tool(case_id: str, reason: str) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id)
        if operation_log_exists(case_id,"agent_request_human_review",case_id):
            return _result("request_human_review",s,{"case_id":case_id,"review_requested":True,"idempotent":True,"reason":reason})
        create_operation_log("agent_request_human_review","case",case_id,case_id=case_id,after_data=json.dumps({"reason":reason},ensure_ascii=False))
        return _result("request_human_review",s,{"case_id":case_id,"review_requested":True,"idempotent":False,"reason":reason})
    except Exception as e: return _result("request_human_review",s,error=e)

def generate_liability_suggestion_tool(case_id: str) -> dict:
    s=time.perf_counter()
    try:
        _case(case_id); return _result("generate_liability_suggestion",s,{"status":"pending_review","message":"仅允许生成辅助建议，最终责任需人工复核"})
    except Exception as e: return _result("generate_liability_suggestion",s,error=e)

def tool_list():
    return [
      StructuredTool.from_function(read_evidence_detail_tool,name="read_evidence_detail",description="Read authorized evidence details by evidence ID",args_schema=EvidenceReadArg),
      StructuredTool.from_function(get_case_evidence_tool,name="get_case_evidence",description="读取当前案件和证据",args_schema=CaseArg),
      StructuredTool.from_function(analyze_video_tool,name="analyze_video",description="运行原有视频检测、跟踪和关键帧分析",args_schema=VideoArg),
      StructuredTool.from_function(analyze_image_evidence_tool,name="analyze_image_evidence",description="运行原有图片证据分析",args_schema=CaseArg),
      StructuredTool.from_function(check_evidence_consistency_tool,name="check_evidence_consistency",description="检查当前案件证据一致性",args_schema=CaseArg),
      StructuredTool.from_function(check_evidence_gate_tool,name="check_evidence_gate",description="运行确定性的证据闸门",args_schema=CaseArg),
      StructuredTool.from_function(search_matched_rules_tool,name="search_matched_rules",description="查询当前案件适用规则",args_schema=CaseArg),
      StructuredTool.from_function(generate_liability_suggestion_tool,name="generate_liability_suggestion",description="生成非确定性的责任辅助建议",args_schema=CaseArg),
      StructuredTool.from_function(request_human_review_tool,name="request_human_review",description="提交人工复核请求",args_schema=ReviewArg),
    ]
