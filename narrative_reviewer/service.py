"""Authorize one AI review, with a durably recorded quota fallback when needed."""
import logging
import threading
import time
import uuid

import accounts
from settings import setting
from time_budget import budget_s,start as start_work,wait as wait_for
from gemini_usage import configured_model,pricing_snapshot,exchange_snapshot,file_weights,cost_snapshot,allocate_files
from .advisor import advise
from .client import review_gemini
from .prompt import request_context


logger=logging.getLogger(__name__)


def run_review(packet,client,session,attempt_id,*,on_status=None,brief=None):
    """Letter check (packet) and whole-file advice (brief) side by side, under one usage reservation.
    Either may be None. If only one succeeds, its result is kept."""
    if not setting('GEMINI_API_KEY'):
        raise ValueError('gemini_config_missing')
    model=configured_model()
    files=file_weights(request_context(packet),packet.get('attachments',[])) if packet is not None else []
    rates={**pricing_snapshot(model=model),**exchange_snapshot()}
    event_id=str(uuid.uuid4())
    actor=accounts.reserve_gemini_usage(client,session,attempt_id,
        dict(id=event_id,model=model,files=files,**rates))
    lock=threading.Lock()
    start=time.monotonic();saved_usage={};cost=dict(cost_usd=None,cost_egp=None);complete=False
    attempted=[]
    def before_model(actual,index):
        nonlocal rates,files
        attempted.append(actual)
        if index==0:return
        # A quota rejection is not another user review. Recheck live access and
        # save the actual model/rates before allowing the fallback HTTP request.
        current=accounts.verified_actor(client,session)
        if current.user_id!=actor.user_id:raise accounts.AccountError('access_revoked')
        accounts.ensure_service_available()
        rates={**rates,**pricing_snapshot(model=actual)}
        files=[{**file,'model':actual,'models_attempted':list(attempted),
                'fallback_from':model,'fallback_reason':'quota_exhausted'} for file in files]
        accounts.finish_gemini_usage(event_id,actor.user_id,dict(model=actual,**rates,files=files))
    priced=dict(cost_usd=0.0,cost_egp=0.0)
    def record(usage):
        nonlocal cost
        with lock:
            # Two requests add up to one ledger row for this attempt, but each is
            # priced at the model that produced it (advice and letter may differ).
            usage=dict(usage);produced_by=usage.pop('model',None)
            for key,value in usage.items():
                if key=='usage_known':saved_usage[key]=saved_usage.get(key,True) and value
                elif value is not None:saved_usage[key]=(saved_usage.get(key) or 0)+value
                else:saved_usage.setdefault(key,None)
            part=cost_snapshot(usage,{**rates,**pricing_snapshot(model=produced_by)} if produced_by else rates)
            for key in priced:
                priced[key]=None if priced[key] is None or part[key] is None else priced[key]+part[key]
            cost=dict(priced) if saved_usage.get('usage_known') else dict(cost_usd=None,cost_egp=None)
            accounts.finish_gemini_usage(event_id,actor.user_id,{**saved_usage,**cost,
                'files':allocate_files(files,saved_usage,cost)})
    try:
        # Hard total limit for the person waiting; the report is already on screen.
        deadline=start+budget_s('GEMINI_REVIEW_BUDGET_S',240)
        advice_work=start_work(lambda:advise(brief,record)) if brief else None
        letter_work=start_work(lambda:review_gemini(packet,record,before_model=before_model,on_status=on_status)) if packet is not None else None
        outcome,failures={},[]
        for name,work in (('letter',letter_work),('advice',advice_work)):
            if work is None:continue
            try:outcome[name]=wait_for(work,deadline-time.monotonic())
            except accounts.AccountError:raise
            except Exception as exc:
                logger.warning('Gemini %s failed: %s',name,type(exc).__name__)
                failures.append(exc)
        if not outcome:raise failures[0]
        empty=dict(findings=[],limitations=[],status='unavailable' if packet is not None else 'not_requested')
        response={**outcome.get('letter',empty),'advice':outcome.get('advice')}
        accounts.verified_actor(client,session)
        accounts.ensure_service_available()
        complete=True
        return response
    finally:
        accounts.finish_gemini_usage(event_id,actor.user_id,dict(status='completed' if complete else 'failed',
            latency_ms=round((time.monotonic()-start)*1000),**saved_usage,**cost,
            files=allocate_files(files,saved_usage,cost)))
