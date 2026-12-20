"""Bounded Gemini generation with one quota-only model fallback and no file store."""
import json
import httpx
import gemini_gate
from settings import setting
from gemini_usage import configured_models, provider_usage, seconds_for, thinking_level
from .contracts import Packet
from .model_output import LIMITS, DraftReview, gemini_schema
from .prompt import SYSTEM, request_context
from .sources import resolve_citations, without_unproven
from .boundary import validate_final_review


def review_gemini(packet,usage_sink,transport=None,before_model=None,on_status=None):
    packet=Packet.model_validate(packet).model_dump()
    key=setting('GEMINI_API_KEY')
    if not key:raise ValueError('gemini_config_missing')
    models=configured_models();attempted=[]
    context=request_context(packet)
    parts=[{'text':json.dumps(context,ensure_ascii=False,separators=(',',':'))}]
    for attachment in packet.get('attachments',[]):
        parts.extend([{'text':'Attached source document '+attachment['document_id']},
                      {'inlineData':{'mimeType':'application/pdf','data':attachment['data']}}])
    instructions=[{'text':SYSTEM},{'text':LIMITS}]
    from accounts import approved_examples
    if examples:=approved_examples():
        # The review team's approved lessons (client details removed by an admin), newest first.
        instructions.append({'text':'MG REVIEW TEAM LESSONS (follow them):\n'+'\n'.join('- '+e for e in examples)})
    body=dict(systemInstruction={'parts':instructions},
              contents=[{'role':'user','parts':parts}],
              generationConfig={'responseMimeType':'application/json','responseJsonSchema':gemini_schema(),
                                'maxOutputTokens':8192,
                                'thinkingConfig':{'thinkingLevel':thinking_level('review')}})
    def _on_wait(seconds):
        if on_status:on_status('gate_wait',seconds=seconds)
    try:
        if on_status:on_status('sending')
        with httpx.Client(timeout=httpx.Timeout(150,connect=15),trust_env=False,
                          follow_redirects=False,transport=transport or gemini_gate.upload_transport()) as client:
            for index,model in enumerate(models):
                if before_model:before_model(model,index)
                attempted.append(model)
                if on_status:on_status('processing')
                client.timeout=httpx.Timeout(seconds_for(index),connect=15)
                try:response,payload=gemini_gate.send(client,model,'review',body,key,retry_on=(500,503),attempts=1 if index+1<len(models) else 4,on_wait=_on_wait)
                except (gemini_gate.DailyLimitReached,httpx.TransportError):
                    # Too slow, unreachable or out of requests today: the backup model gets its turn.
                    if index+1<len(models):continue
                    raise
                if len(response.content)>500000:raise ValueError('Gemini response exceeds the safe size')
                # A rejection before generation can switch models once. Never
                # rerun a response with generated content or reported usage.
                if (response.status_code in (429,500,503) and index+1<len(models) and
                        not payload.get('usageMetadata') and not payload.get('candidates')):
                    continue
                usage=provider_usage(payload.get('usageMetadata',{}))
                # Persist usage even if output validation or access later fails.
                usage_sink({**usage,'model':model})
                if response.status_code!=200:raise ValueError('Gemini request unavailable')
                break
    except (httpx.HTTPError,json.JSONDecodeError,gemini_gate.GateTimeout):
        # Do not propagate HTTP requests containing credentials into error telemetry.
        raise ValueError('Gemini request unavailable') from None
    candidates=payload.get('candidates') or []
    if len(candidates)!=1 or candidates[0].get('finishReason')!='STOP':
        raise ValueError('Gemini review did not finish')
    parts=candidates[0].get('content',{}).get('parts',[])
    text=''.join(p.get('text','') for p in parts if not p.get('thought'))
    draft=DraftReview.model_validate_json(text).model_dump()
    draft,dropped=without_unproven(packet,draft)
    draft=resolve_citations(packet,draft)
    draft.update(version=packet['version'],request_id=packet['request_id'])
    review=validate_final_review(packet,draft)
    if dropped:
        review['status']='incomplete'
        review['limitations'].append(f'{dropped} comment(s) were left out because their source could not be confirmed in the file.')
    if len(draft['findings'])>=12:
        review['status']='incomplete'
        review['limitations'].append('The finding limit was reached; further manual review is required.')
    review.update(model=model,usage=usage,second_pass=False,models_attempted=attempted,fallback_used=len(attempted)>1)
    return review
