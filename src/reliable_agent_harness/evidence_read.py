import json
from typing import Any, Dict
from backend.database import get_case, get_case_evidences

def read_evidence_detail(case_id: str, evidence_id: str) -> Dict[str, Any]:
    """Authorized, case-scoped detail read; never searches other cases."""
    if not get_case(case_id):
        return {'status':'error','error_code':'case_not_found','evidence_ids':[]}
    for item in get_case_evidences(case_id):
        if str(item.get('evidence_id')) == str(evidence_id):
            extra=json.loads(item.get('extra_data') or '{}')
            return {'status':'success','case_id':case_id,'evidence_id':str(evidence_id),'evidence_type':item.get('evidence_type'),'file_hash':item.get('file_hash'),'analysis_status':item.get('analysis_status'),'visual_analysis':extra.get('visual_analysis'),'evidence_adapter':extra.get('evidence_adapter'),'source_id':extra.get('source_id')}
    return {'status':'error','error_code':'evidence_not_found_or_unauthorized','evidence_ids':[]}
