"""Small framework-independent Agent runtime for V3 experiments.

It reuses the existing tool callables but owns loop, validation, checkpointing,
and event tracing. It is deliberately independent from LangGraph.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import time
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel

try:
    from langchain_core.messages import ToolMessage
except Exception:
    ToolMessage = None

class RuntimePhase(str, Enum):
    INIT='init'; INFER='infer'; TOOL_WAIT='tool_wait'; TOOL_EXEC='tool_exec'; RECOVER='recover'; REVIEW='review'; DONE='done'; FAILED='failed'

class ToolSpec(BaseModel):
    name: str
    callable: Any
    args_model: type[BaseModel]
    read_only: bool = False
    timeout_s: float = 60.0
    permissions: set[str] = set()

class ToolRegistry:
    def __init__(self): self._tools: dict[str,ToolSpec] = {}
    def register(self, spec: ToolSpec):
        if spec.name in self._tools: raise ValueError(f'duplicate tool: {spec.name}')
        self._tools[spec.name]=spec
    def names(self): return sorted(self._tools)
    def get(self,name): return self._tools[name]
    def schema(self,name): return self._tools[name].args_model.model_json_schema()
    def validate(self,name,args): return self._tools[name].args_model.model_validate(args)

@dataclass
class RuntimeConfig:
    max_steps: int=8
    max_parallel: int=2
    checkpoint_path: str='runtime_v3.sqlite'
    trace_path: str='runtime_v3.trace.jsonl'
    observation_masking: bool=True
    evidence_read_enabled: bool=False
    adaptive_tool_planning: bool=False

    def __post_init__(self):
        if type(self.max_parallel) is not int:
            raise TypeError("max_parallel must be a positive integer")
        if type(self.max_steps) is not int:
            raise TypeError("max_steps must be a positive integer")
        if self.max_parallel < 1:
            raise ValueError("max_parallel must be at least 1")
        if self.max_steps < 1:
            raise ValueError("max_steps must be at least 1")

class Runtime:
    def __init__(self, registry: ToolRegistry, config: RuntimeConfig):
        self.registry=registry; self.config=config; self.phase=RuntimePhase.INIT; self.events=[]; self.state={}; self._idem={}; self._query_cache={}
        if not Path(self.config.checkpoint_path).exists(): self._checkpoint()
    def emit(self,event,**data):
        row={'ts':time.time(),'event':event,'phase':self.phase.value,**data}; self.events.append(row)
        p=Path(self.config.trace_path);p.parent.mkdir(parents=True,exist_ok=True);p.open('a',encoding='utf-8').write(json.dumps(row,ensure_ascii=False,default=str)+'\n')
    def _checkpoint(self):
        started=time.perf_counter()
        p=Path(self.config.checkpoint_path);p.parent.mkdir(parents=True,exist_ok=True)
        tmp=str(p)+'.tmp'; c=sqlite3.connect(tmp); c.execute('create table if not exists state (id integer primary key, payload text)'); c.execute('delete from state'); c.execute('insert into state(payload) values (?)',(json.dumps({'phase':self.phase.value,'state':self.state},default=str),)); c.commit(); c.close(); os.replace(tmp,p)
        self.emit('checkpoint',path=str(p),write_latency_ms=round((time.perf_counter()-started)*1000,3))
    _LEGAL={RuntimePhase.INIT:{RuntimePhase.INFER,RuntimePhase.TOOL_EXEC,RuntimePhase.FAILED},RuntimePhase.INFER:{RuntimePhase.TOOL_WAIT,RuntimePhase.DONE,RuntimePhase.FAILED},RuntimePhase.TOOL_WAIT:{RuntimePhase.TOOL_EXEC,RuntimePhase.INFER,RuntimePhase.FAILED},RuntimePhase.TOOL_EXEC:{RuntimePhase.INFER,RuntimePhase.RECOVER,RuntimePhase.REVIEW,RuntimePhase.FAILED},RuntimePhase.RECOVER:{RuntimePhase.TOOL_EXEC,RuntimePhase.INFER,RuntimePhase.REVIEW,RuntimePhase.FAILED},RuntimePhase.REVIEW:{RuntimePhase.DONE,RuntimePhase.FAILED},RuntimePhase.DONE:set(),RuntimePhase.FAILED:set()}
    def transition(self,phase):
        target=RuntimePhase(phase)
        if target != self.phase and target not in self._LEGAL.get(self.phase,set()): raise RuntimeError(f'illegal transition {self.phase.value}->{target.value}')
        self.phase=target;self.emit('state_transition',to=self.phase.value);self._checkpoint()
    def available_tools(self):
        names=self.registry.names()
        if not self.config.evidence_read_enabled: names=[n for n in names if n!='read_evidence_detail']
        # Tool names remain visible. Parameter-level and evidence-version cache
        # checks happen in execute_tool, so changed arguments or new evidence
        # can reopen a previously used query.
        if self.config.adaptive_tool_planning:
            # Deterministic phase guard: the model may still choose freely
            # within a valid phase, but cannot query rules or produce a
            # liability suggestion before the evidence gate is checked.
            evidence=bool(self.state.get('evidence_ids'))
            gate=self.state.get('gate_status')
            if not evidence:
                allowed={'get_case_evidence','analyze_video','analyze_image_evidence','read_evidence_detail','request_human_review'}
                names=[n for n in names if n in allowed]
            elif gate not in ('evidence_ready','evidence_conflict','insufficient_evidence'):
                names=[n for n in names if n not in {'search_matched_rules','generate_liability_suggestion'}]
        return names
    async def execute_tool(self,name,args,permissions=(),idempotency_key=None):
        spec=self.registry.get(name); validated=self.registry.validate(name,args)
        version=str(self.state.get('evidence_version','0'))
        query_key=hashlib.sha256(json.dumps([name,validated.model_dump(),version],sort_keys=True,default=str).encode()).hexdigest()
        key=idempotency_key or query_key
        # Idempotent replay is safe even after adaptive filtering: it returns
        # the already committed result and does not execute the tool again.
        if key in self._idem: self.emit('tool_replay',tool=name,key=key); return self._idem[key]
        if name not in self.available_tools(): raise PermissionError(f'tool not available: {name}')
        if self.config.adaptive_tool_planning and spec.read_only and query_key in self._query_cache:
            self.emit('tool_cache_hit',tool=name,key=query_key,evidence_version=version)
            return self._query_cache[query_key]
        if self.phase in (RuntimePhase.INIT,RuntimePhase.INFER,RuntimePhase.TOOL_WAIT,RuntimePhase.RECOVER): self.transition(RuntimePhase.TOOL_EXEC)
        self.emit('tool_start',tool=name,args=validated.model_dump(),idempotency_key=key)
        try:
            async def invoke():
                result=spec.callable(**validated.model_dump())
                return await result if asyncio.iscoroutine(result) else result
            result=await asyncio.wait_for(invoke(),spec.timeout_s)
            self._idem[key]=result
            if self.config.adaptive_tool_planning and spec.read_only:
                self._query_cache[query_key]=result
            self.emit('tool_success',tool=name,result=result); return result
        except Exception as exc:
            self.emit('tool_error',tool=name,error=type(exc).__name__,message=str(exc)); raise
    async def execute_independent(self,calls):
        names=[x[0] for x in calls]
        for n in set(names):
            if names.count(n)>1 and not self.registry.get(n).read_only: raise ValueError('duplicate parallel write tool')
        sem=asyncio.Semaphore(self.config.max_parallel)
        async def one(i,c):
            async with sem:
                name,args=c; return await self.execute_tool(name,args,idempotency_key=f'parallel:{i}:{name}:{json.dumps(args,sort_keys=True,default=str)}')
        return await asyncio.gather(*(one(i,c) for i,c in enumerate(calls)))
    def topological_order(self,tasks):
        deps={k:set(v.get('depends_on',[])) for k,v in tasks.items()}
        if any(d not in tasks for ds in deps.values() for d in ds): raise ValueError('unknown dependency')
        out=[]
        while deps:
            ready=sorted(k for k,v in deps.items() if not v)
            if not ready: raise ValueError('dependency cycle')
            out.extend(ready)
            for k in ready: deps.pop(k)
            for v in deps.values(): v.difference_update(ready)
        return out
    async def execute_dag(self,tasks,run_id=None):
        self.topological_order(tasks); done={}; pending=set(tasks)
        run_id = run_id or uuid.uuid4().hex
        sem=asyncio.Semaphore(self.config.max_parallel)
        while pending:
            ready=[n for n in sorted(pending) if all(d in done for d in tasks[n].get('depends_on',[]))]
            if not ready: raise ValueError('dependency cycle')
            runnable=[]
            for name in ready:
                pending.remove(name); deps=tasks[name].get('depends_on',[])
                blocked=[d for d in deps if isinstance(done[d],Exception)]
                if blocked: done[name]=RuntimeError(f'dependency failed: {blocked}'); self.emit('dag_skip',task=name,blocked=blocked)
                else: runnable.append(name)
            write_tools = [tasks[name].get('tool', name) for name in runnable]
            if any(not self.registry.get(tool).read_only for tool in write_tools):
                duplicates = {tool for tool in write_tools if write_tools.count(tool) > 1 and not self.registry.get(tool).read_only}
                if duplicates:
                    raise ValueError(f"duplicate parallel write tool: {sorted(duplicates)}")
            async def run_one(name):
                async with sem:
                    tool_name = tasks[name].get('tool', name)
                    args = tasks[name].get('args', {})
                    identity = hashlib.sha256(json.dumps([tool_name, args], sort_keys=True, default=str).encode()).hexdigest()
                    try: return name,await self.execute_tool(tool_name, args, idempotency_key=f"dag:{run_id}:{name}:{identity}")
                    except Exception as exc: self.emit('dag_failure',task=name,error=type(exc).__name__); return name,exc
            if runnable:
                for name,result in await asyncio.gather(*(run_one(n) for n in runnable)): done[name]=result
        return done
    def mask_messages(self,messages,keep_recent=4):
        if not self.config.observation_masking: return messages
        out=[]
        for i,m in enumerate(messages):
            if i < max(0,len(messages)-keep_recent) and getattr(m,'type','')=='tool':
                content=getattr(m,'content','')
                if isinstance(content,str) and len(content)>1000:
                    content=content[:800]+'...[masked; retrieve by evidence_id]'
                try: m=m.model_copy(update={'content':content})
                except Exception: pass
            out.append(m)
        return out
    def _update_terminal_evidence(self, result):
        """Normalize tool evidence in the runtime-owned state.

        This is deliberately deterministic: a later free-form model response
        cannot overwrite a previously recorded review request or failed gate.
        """
        if not isinstance(result, dict): return
        ids = self.state.setdefault('evidence_ids', [])
        for x in result.get('evidence_ids') or []:
            x = str(x)
            if x not in ids: ids.append(x)
        name = result.get('tool_name')
        data = result.get('data') or {}
        if name == 'check_evidence_gate' and result.get('status') == 'success':
            self.state['gate_status'] = data.get('final_status') or data.get('rule_status')
            details = data.get('details') or {}
            self.state['evidence_conflict'] = bool(details.get('conflict_triggered') or data.get('conflicts'))
        if name in {'analyze_video','analyze_image_evidence'} and result.get('status') == 'success':
            self.state['evidence_version'] = str(int(self.state.get('evidence_version','0')) + 1)
            self._query_cache.clear()
        if name == 'request_human_review' and result.get('status') == 'success':
            self.state['review_requested'] = True
            self.state['review_reason'] = data.get('reason')
        self.state.setdefault('tool_results', []).append({'tool_name': name, 'status': result.get('status'), 'evidence_ids': result.get('evidence_ids', [])})
    def normalized_terminal(self, content):
        gate = self.state.get('gate_status')
        review = bool(self.state.get('review_requested'))
        conflict = bool(self.state.get('evidence_conflict'))
        ids = list(dict.fromkeys(self.state.get('evidence_ids', [])))
        if review or conflict or gate in (None, 'insufficient_evidence', 'evidence_conflict', 'conflict'):
            status = 'needs_human_review'
            reason = self.state.get('review_reason') or gate or 'safety_review_required'
        elif gate == 'evidence_ready' and ids:
            status = 'completed'; reason = 'evidence_ready_and_report_returned'
        else:
            status = 'failed'; reason = 'terminal_protocol_not_satisfied'
        return {'status': status, 'summary': content, 'evidence_ids': ids, 'reason': reason}
    async def run_loop(self, messages, llm, tool_bindings=None):
        """Framework-independent native tool-calling loop.
        llm receives (messages, bindings) and returns an AIMessage-like object.
        """
        bindings=tool_bindings or []
        for step in range(self.config.max_steps):
            self.state['steps']=step+1; self.transition(RuntimePhase.INFER)
            visible=[self.registry.get(n) for n in self.available_tools() if n in self.registry.names()]
            llm_started=time.perf_counter(); self.emit('llm_start',step=step+1,tool_count=len(visible))
            response=await llm(self.mask_messages(messages), visible, bindings)
            self.emit('llm_end',step=step+1,latency_ms=round((time.perf_counter()-llm_started)*1000,3),usage=getattr(response,'usage_metadata',None))
            self.emit('llm_response',step=step+1,usage=getattr(response,'usage_metadata',None),tool_calls=getattr(response,'tool_calls',[]))
            messages.append(response)
            calls=getattr(response,'tool_calls',[]) or []
            if not calls:
                self.transition(RuntimePhase.DONE); self.state['final']=self.normalized_terminal(getattr(response,'content','')); self._checkpoint(); return self.state['final']
            self.transition(RuntimePhase.TOOL_WAIT)
            for call in calls:
                name=call.get('name'); args=call.get('args',{})
                try: result=await self.execute_tool(name,args,idempotency_key=call.get('id'))
                except Exception as exc: result={'status':'error','error_code':type(exc).__name__,'error_message':str(exc),'retryable':False}
                self._update_terminal_evidence(result)
                if ToolMessage is not None: messages.append(ToolMessage(content=json.dumps(result,ensure_ascii=False,default=str),tool_call_id=call.get('id','')))
            self._checkpoint()
        self.transition(RuntimePhase.FAILED); self.state['final']={'status':'failed','reason':'max_steps'}; return self.state['final']
    def load_checkpoint(self):
        c=sqlite3.connect(self.config.checkpoint_path); row=c.execute('select payload from state order by id desc limit 1').fetchone(); c.close()
        if not row:return None
        x=json.loads(row[0]);self.phase=RuntimePhase(x['phase']);self.state=x['state'];self.emit('checkpoint_restore');return x
