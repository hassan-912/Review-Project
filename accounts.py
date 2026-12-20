"""Isolated browser sessions and server-only, explicitly authorised database access."""
from __future__ import annotations

import logging
import re
import time
import uuid
from functools import lru_cache
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from supabase import ClientOptions, create_client
from settings import setting


class AccountError(RuntimeError):
    pass


def _auth_failure(exc):
    """Only a rejected token ends a login. A timeout or outage of the account
    service (often just the network to its region) must never sign people out."""
    import httpx
    from supabase_auth.errors import AuthApiError, AuthRetryableError
    if isinstance(exc, (httpx.HTTPError, AuthRetryableError, TimeoutError, ConnectionError)):
        return AccountError("auth_unavailable")
    if isinstance(exc, AuthApiError) and (getattr(exc, "status", 0) or 0) >= 500:
        return AccountError("auth_unavailable")
    return AccountError("session_expired")


class ReviewLimitError(AccountError):
    def __init__(self,period,details):
        super().__init__('rate_limited')
        self.period=period
        self.details=details


# Supabase Auth clamps configured minimums below six to six.
MIN_PASSWORD_LENGTH = 6
MAX_DAILY_REVIEWS = 7  # Also enforced by the database; see supabase/migrations/202612170001_daily_limit_seven.sql.


def auth_client():
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_ANON_KEY")
    if not url or not key:
        raise AccountError("config_missing")
    # Never cache or share this client: its auth storage belongs to one browser session.
    return create_client(url, key, options=ClientOptions(auto_refresh_token=False, persist_session=True, flow_type="implicit"))


def admin_client():
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise AccountError("config_missing")
    return _service_client(url,key)


@lru_cache(maxsize=1)
def _service_client(url,key):
    # Reuse the connection pool. User auth clients remain isolated per browser.
    return create_client(url, key, options=ClientOptions(auto_refresh_token=False, persist_session=False))


def valid_email(value: str) -> bool:
    return bool(len(value) <= 254 and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value))


def valid_username(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,31}", value))


def signup(client, username, email, password):
    username = username.strip().lower()
    if not valid_username(username):
        raise AccountError("username_invalid")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AccountError("password_short")
    if not valid_email(email):
        raise AccountError("email_invalid")
    existing = admin_client().table("profiles").select("id").eq("username", username).limit(1).execute().data
    if existing:
        raise AccountError("username_taken")
    return client.auth.sign_up({"email":email,"password":password,"options":{"data":{"username":username},"email_redirect_to":setting("APP_URL")}})


TEAM_EMAIL_DOMAIN = "mgvisa.invalid"


def username_key(value: str) -> str:
    """Typed names map to stored usernames: "Salma Yousry" -> "salma.yousry"."""
    return re.sub(r"\s+", ".", (value or "").strip().lower())


def sign_in(client, identifier, password):
    """Sign in with an email or a username. Accounts are made by administrators only."""
    identifier = (identifier or "").strip()
    email = identifier
    if "@" not in identifier:
        try:
            rows = admin_client().table("profiles").select("email").eq("username", username_key(identifier)).limit(1).execute().data
        except Exception as exc:
            raise AccountError("auth_unavailable") from exc
        if not rows or not rows[0].get("email"):
            raise AccountError("login_failed")
        email = rows[0]["email"]
    try:
        result = client.auth.sign_in_with_password({"email": email, "password": password})
    except Exception as exc:
        raise AccountError("login_failed") from exc
    if not result.session:
        raise AccountError("login_failed")
    return result.session


def change_password(client, session, current, new):
    """Any password Supabase accepts (6+ characters); no character-type rules."""
    actor = verified_actor(client, session, require_approved=False)
    if len(new) < MIN_PASSWORD_LENGTH:
        raise AccountError("password_short")
    try:
        # Re-check the current password on a throwaway client so this browser's
        # session is untouched if it is wrong.
        auth_client().auth.sign_in_with_password({"email": actor.email, "password": current})
    except Exception as exc:
        raise AccountError("current_password_wrong") from exc
    try:
        admin_client().auth.admin.update_user_by_id(actor.user_id, {"password": new})
    except Exception as exc:
        raise AccountError("password_change_failed") from exc


def create_team_account(client, session, username, password, role="user"):
    """Administrators create users; only a super administrator may create administrators."""
    actor = verified_actor(client, session, require_admin=True)
    username = username_key(username)
    if not valid_username(username):
        raise AccountError("username_invalid")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AccountError("password_short")
    if role not in ("user", "admin", "super_admin") or role != "user" and actor.role != "super_admin":
        raise AccountError("super_admin_required")
    if admin_client().table("profiles").select("id").eq("username", username).limit(1).execute().data:
        raise AccountError("username_taken")
    try:
        user = admin_client().auth.admin.create_user({"email": f"{username}@{TEAM_EMAIL_DOMAIN}", "password": password,
            "email_confirm": True, "user_metadata": {"username": username}}).user
        if role == "user":
            admin_client().rpc("set_team_approval", {"p_actor": actor.user_id, "p_target": user.id, "p_approved": True}).execute()
        else:
            admin_client().rpc("super_admin_update", {"p_actor": actor.user_id, "p_target": user.id, "p_role": role,
                "p_approved": True, "p_hourly": 5, "p_daily": MAX_DAILY_REVIEWS}).execute()
    except Exception as exc:
        raise AccountError("account_create_failed") from exc
    return username


def reset_team_password(client, session, target_id, password):
    """Administrators reset users' passwords; super administrators anyone's."""
    actor = verified_actor(client, session, require_admin=True)
    target_id = str(uuid.UUID(target_id))
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AccountError("password_short")
    rows = admin_client().table("profiles").select("role").eq("id", target_id).limit(1).execute().data
    if not rows or rows[0].get("role") != "user" and actor.role != "super_admin":
        raise AccountError("super_admin_required")
    try:
        admin_client().auth.admin.update_user_by_id(target_id, {"password": password})
    except Exception as exc:
        raise AccountError("password_change_failed") from exc
    try:
        admin_client().table("admin_audit").insert({"actor_id": actor.user_id, "target": target_id, "action": "Password reset"}).execute()
    except Exception:
        pass  # The reset itself succeeded; the audit note is best effort.


@dataclass(frozen=True)
class Actor:
    user_id: str
    email: str
    approved: bool
    role: str
    username: str = ""
    hourly_limit: int = 5
    daily_limit: int = MAX_DAILY_REVIEWS

    @property
    def unlimited_reviews(self):
        return self.approved and self.role in ('admin','super_admin')


def verified_actor(client, session, require_admin=False, require_approved=True, require_super=False):
    """Verify the token against Auth, then read live authorisation from profiles."""
    if session is None:
        raise AccountError("session_expired")
    try:
        user = client.auth.get_user(session.access_token).user
    except Exception as exc:
        raise _auth_failure(exc) from exc
    if user is None:
        raise AccountError("session_expired")
    try:
        rows = admin_client().table("profiles").select("is_approved,role,username,hourly_limit,daily_limit").eq("id", user.id).limit(1).execute().data
    except Exception as exc:
        raise AccountError("auth_unavailable") from exc
    profile = rows[0] if rows else {}
    actor = Actor(user.id, user.email or "", profile.get("is_approved") is True, profile.get("role", "user"), profile.get("username") or "",
                  profile.get('hourly_limit',5),min(MAX_DAILY_REVIEWS,profile.get('daily_limit',MAX_DAILY_REVIEWS)))
    if (require_approved and not actor.approved or require_admin and (not actor.approved or actor.role not in ("admin","super_admin"))
            or require_super and (not actor.approved or actor.role != "super_admin")):
        raise AccountError("access_revoked")
    return actor


def refresh_if_needed(client, session, force=False):
    if not session:
        raise AccountError("session_expired")
    if force or (session.expires_at or 0) <= time.time() + 120:
        try:
            response = client.auth.refresh_session(session.refresh_token)
        except Exception as exc:
            raise _auth_failure(exc) from exc
        if not response.session or not response.user:
            raise AccountError("session_expired")
        return response.session
    return session


def restore_session(client, access_token, refresh_token):
    """Rebuild a session from saved tokens. Network trouble is reported as auth_unavailable."""
    failure = None
    if access_token:
        try:
            response = client.auth.set_session(access_token, refresh_token)
            if response.session and response.user:
                return response.session
        except Exception as exc:
            failure = _auth_failure(exc)
    try:
        response = client.auth.refresh_session(refresh_token)
        if response.session and response.user:
            return response.session
    except Exception as exc:
        failure = _auth_failure(exc) if not failure or str(failure) == "session_expired" else failure
    raise failure or AccountError("session_expired")


def close_stale_attempts(now=None):
    """Close attempts left 'running' by a review whose process died (restart, redeploy, crash,
    out of memory): its own clean-up never ran. A saved score means the review did finish."""
    from time_budget import attempt_max_age
    cutoff=((now or datetime.now(timezone.utc))-attempt_max_age()).isoformat()
    table=admin_client().table("review_attempts")
    done=table.update({"status":"completed"}).eq("status","running").lt("requested_at",cutoff).not_.is_("score","null").execute().data or []
    lost=table.update({"status":"failed"}).eq("status","running").lt("requested_at",cutoff).is_("score","null").execute().data or []
    return len(done)+len(lost)


def reserve_review(client, session, request_id=None, client_name=""):
    actor = verified_actor(client, session)
    try:
        ensure_service_available()
        try:
            # A stale 'running' row also keeps its Gemini allowance open, so close those first.
            close_stale_attempts()
        except Exception:
            logging.getLogger(__name__).warning("Stale attempt clean-up unavailable")
        if actor.unlimited_reviews:
            # The role comes from the live server-verified profile, never session
            # claims or UI state. A real ledger row is still required for history,
            # completion and Gemini usage; duplicate request IDs fail closed.
            admin_client().table('review_attempts').insert({
                'user_id':actor.user_id,'request_id':request_id or str(uuid.uuid4()),
                'client_name':client_name,'submitted_username':actor.username,
                'submitted_by':actor.email,'status':'running',
            }).execute()
            allowed=True
        else:
            allowed = admin_client().rpc("reserve_review_attempt", {
                "p_user_id": actor.user_id,
                "p_request_id": request_id or str(uuid.uuid4()),
                "p_hourly_limit": actor.hourly_limit,
                "p_daily_limit": min(MAX_DAILY_REVIEWS,actor.daily_limit),
            }).execute().data
    except AccountError:
        raise
    except Exception as exc:
        raise AccountError("quota_unavailable") from exc
    if allowed is not True:
        raise _review_limit_error(actor) or AccountError("rate_limited")
    if request_id and not actor.unlimited_reviews:
        admin_client().table("review_attempts").update({"client_name":client_name,"submitted_username":actor.username,"submitted_by":actor.email,"status":"running"}).eq("request_id",request_id).eq("user_id",actor.user_id).execute()
    return actor


def _review_limit_error(actor,now=None):
    """Explain a denied reservation without replacing the atomic database guard."""
    if actor.unlimited_reviews:return None
    now=now or datetime.now(timezone.utc)
    try:
        rows=admin_client().table('review_attempts').select('requested_at').eq('user_id',actor.user_id).gt(
            'requested_at',(now-timedelta(hours=24)).isoformat()).order('requested_at').limit(1000).execute().data
        stamps=sorted(datetime.fromisoformat(row['requested_at'].replace('Z','+00:00')) for row in rows)
        midnight=now.astimezone(ZoneInfo('Africa/Cairo')).replace(hour=0,minute=0,second=0,microsecond=0)
        daily=[stamp for stamp in stamps if stamp>=midnight]
        hourly=[stamp for stamp in stamps if stamp>now-timedelta(hours=1)]
        resets=[];periods=[]
        for label,items,limit,window in (('hourly',hourly,actor.hourly_limit,1),('daily',daily,min(MAX_DAILY_REVIEWS,actor.daily_limit),24)):
            if len(items)>=limit:
                resets.append(midnight+timedelta(days=1) if label=='daily' else items[len(items)-limit]+timedelta(hours=window))
                periods.append(label)
        if not resets:return None
        return ReviewLimitError('limit_both' if len(periods)==2 else 'limit_'+periods[0],dict(
            hour_used=len(hourly),hour_limit=actor.hourly_limit,day_used=len(daily),day_limit=min(MAX_DAILY_REVIEWS,actor.daily_limit),
            retry_at=max(resets).astimezone(ZoneInfo('Africa/Cairo')).strftime('%d/%m/%Y %H:%M:%S')))
    except Exception:
        # Missing diagnostics must never turn a denied reservation into an allowance.
        return None


def set_approval(client, session, target_id: str, approved: bool):
    actor = verified_actor(client, session, require_admin=True)
    uuid.UUID(target_id)
    if target_id == actor.user_id:
        raise AccountError("access_update_failed")
    try:
        admin_client().rpc("set_team_approval", {"p_actor":actor.user_id,"p_target":target_id,"p_approved":approved}).execute()
    except Exception as exc:
        raise AccountError("access_update_failed") from exc


def team_profiles(client, session):
    verified_actor(client, session, require_admin=True)
    return admin_client().table("profiles").select("id,email,username,is_approved,role,hourly_limit,daily_limit").order("username").limit(1000).execute().data or []


def review_logs(client, session, team=False):
    actor = verified_actor(client, session, require_admin=team)
    query = admin_client().table("review_logs").select("client_name,submitted_by,submitted_username,score,timestamp")
    if not team:
        query = query.eq("user_id", actor.user_id)
    return query.order("timestamp", desc=True).limit(1000).execute().data or []


def log_review(client, session, client_name, country, score):
    actor = verified_actor(client, session)
    admin_client().table("review_logs").insert({
        "client_name": client_name.replace(":::", " ").strip() + ":::" + (country or ""),
        "submitted_by": actor.email,
        "submitted_username": actor.username,
        "user_id": actor.user_id,
        "score": round(score, 1),
    }).execute()


# Message keys and field names are fixed strings in the code, some with spaces ("date.return_date vs check_out_date").
ISSUE_CODE = re.compile(r"[a-z0-9_][a-z0-9_./ -]*(?::[a-z0-9_][a-z0-9_./ -]*)?")


def issue_code_list(issues):
    """The kind of each score-affecting problem: message key plus field, never names, values or text."""
    codes = (f"{issue.message_key}:{issue.field_name}" if issue.field_name else issue.message_key
             for issue in issues if getattr(issue, "affects_score", True))
    return sorted({code for code in codes if code and len(code) <= 80 and ISSUE_CODE.fullmatch(code)})[:100]


def finish_attempt(client, session, request_id, score=None, issue_codes=None):
    actor = verified_actor(client, session)
    values = {"status":"completed" if score is not None else "failed","score":score}
    table = admin_client().table("review_attempts")
    if issue_codes is not None:
        codes = sorted({code for code in issue_codes if isinstance(code, str) and len(code) <= 80 and ISSUE_CODE.fullmatch(code)})[:100]
        try:
            table.update(dict(values, issue_codes=codes)).eq("request_id",request_id).eq("user_id",actor.user_id).execute()
            return
        except Exception:
            # The issue_codes column may not be added yet (migration 202612190001): still finish the review.
            pass
    table.update(values).eq("request_id",request_id).eq("user_id",actor.user_id).execute()


def save_attempt_score(client, session, request_id, score):
    """Record the score while the attempt stays 'running': Gemini usage is only granted to a running attempt."""
    actor = verified_actor(client, session)
    admin_client().table("review_attempts").update({"score":score}).eq("request_id",request_id).eq("user_id",actor.user_id).execute()


def team_attempts(client, session):
    verified_actor(client, session, require_admin=True)
    columns = "request_id,client_name,submitted_username,submitted_by,score,requested_at,status"
    try:
        return admin_client().table("review_attempts").select(columns + ",issue_codes").order("requested_at",desc=True).limit(1000).execute().data or []
    except Exception:
        # Before migration 202612190001 the column does not exist; the dashboard still works without it.
        return admin_client().table("review_attempts").select(columns).order("requested_at",desc=True).limit(1000).execute().data or []


def super_update(client, session, target_id, role, approved, hourly, daily):
    actor=verified_actor(client,session,require_super=True)
    if role not in ("user","admin","super_admin") or not 1<=hourly<=100 or not 1<=daily<=MAX_DAILY_REVIEWS:
        raise AccountError("access_update_failed")
    try:
        admin_client().rpc("super_admin_update",{"p_actor":actor.user_id,"p_target":str(uuid.UUID(target_id)),
            "p_role":role,"p_approved":bool(approved),"p_hourly":hourly,"p_daily":daily}).execute()
    except Exception as exc:
        raise AccountError("access_update_failed") from exc








def set_reviews_enabled(client,session,enabled):
    actor=verified_actor(client,session,require_super=True)
    admin_client().rpc("set_reviews_enabled",{"p_actor":actor.user_id,"p_enabled":bool(enabled)}).execute()


def upload_category_order(client,session):
    from uploads import category_order
    verified_actor(client,session)
    rows=admin_client().table('app_controls').select('upload_category_order').eq('id',True).limit(1).execute().data
    return category_order(rows[0].get('upload_category_order') if rows else None)


def save_upload_category_order(client,session,order):
    from uploads import CATEGORIES
    actor=verified_actor(client,session,require_super=True)
    if len(order)!=len(CATEGORIES) or set(order)!=set(CATEGORIES):
        raise AccountError('access_update_failed')
    admin_client().rpc('set_upload_category_order',{'p_actor':actor.user_id,'p_order':list(order)}).execute()


def service_controls():
    """Server-only read; no credential or applicant information is returned."""
    try:
        rows = admin_client().table('app_controls').select('maintenance_enabled,reviews_enabled,upload_category_order').eq('id',True).limit(1).execute().data
        if not rows or not isinstance(rows[0].get('maintenance_enabled'),bool):
            raise ValueError('Missing service controls')
        return rows[0]
    except Exception as exc:
        raise AccountError('service_unavailable') from exc


def ensure_service_available():
    controls = service_controls()
    if controls['maintenance_enabled']:
        raise AccountError('maintenance_message')
    if not controls['reviews_enabled']:
        raise AccountError('reviews_closed')
    return controls


def set_maintenance(client,session,enabled):
    actor = verified_actor(client,session,require_super=True)
    admin_client().rpc('set_maintenance_mode',{'p_actor':actor.user_id,'p_enabled':bool(enabled)}).execute()


def reserve_gemini_usage(client,session,attempt_id,event):
    actor=verified_actor(client,session)
    ensure_service_available()
    allowed=admin_client().rpc('reserve_gemini_usage',dict(
        p_user_id=actor.user_id,p_review_id=attempt_id,p_event=event)).execute().data
    if allowed is not True:raise AccountError('quota_unavailable')
    return actor


def take_gemini_request(model,purpose,rpm,rpd):
    """One slot from the shared per-minute/per-day Gemini counter (metadata only)."""
    reply=admin_client().rpc('take_gemini_request',dict(p_model=model,p_purpose=purpose,p_rpm=rpm,p_rpd=rpd)).execute().data
    if not isinstance(reply,dict):raise AccountError('quota_unavailable')
    return reply


def gemini_requests_left(model,rpd):
    reply=admin_client().rpc('gemini_requests_left',dict(p_model=model,p_rpd=rpd)).execute().data
    if not isinstance(reply,dict):raise AccountError('quota_unavailable')
    return reply


def finish_gemini_usage(event_id,user_id,values):
    # The request was authorized at reservation. Record its bill even if access was revoked
    # during generation; private findings are independently reauthorized before display.
    from tenacity import retry,stop_after_attempt,wait_fixed
    @retry(stop=stop_after_attempt(3),wait=wait_fixed(.2),reraise=True)
    def save():
        admin_client().table('gemini_review_usage').update(values).eq('id',event_id).eq('user_id',user_id).execute()
    save()


def gemini_usage_rows(client,session,start,end):
    verified_actor(client,session,require_admin=True)
    rows=[];offset=0
    while True:
        page=admin_client().table('gemini_review_usage').select('*').gte('created_at',start).lt(
            'created_at',end).order('created_at',desc=True).order('id').range(offset,offset+499).execute().data or []
        rows.extend(page)
        if len(page)<500:return rows
        offset+=500


# ---------------------------------------------------------------- team feedback (migration 202612200001)

FEEDBACK_SOURCES = ("rule", "ai")
FEEDBACK_VERDICTS = ("correct", "false_alarm", "missed")
FEEDBACK_NOTE_MAX = 300
EXAMPLE_MAX = 600
MISSED_CODE = re.compile(r"missed:[a-z_]{2,40}")


def save_feedback(client, session, request_id, rule_code, source, verdict, note=""):
    """One team verdict on one check of one review. 'missed' uses rule_code 'missed:<document type>'.
    Staff may only give feedback on their own reviews; admins on any review still on record."""
    actor = verified_actor(client, session)
    request_id = str(uuid.UUID(str(request_id)))
    rule_code = (rule_code or "").strip()
    valid_code = (MISSED_CODE.fullmatch(rule_code) if verdict == "missed" else
                  not rule_code.startswith("missed:") and len(rule_code) <= 80 and ISSUE_CODE.fullmatch(rule_code))
    if source not in FEEDBACK_SOURCES or verdict not in FEEDBACK_VERDICTS or not valid_code:
        raise AccountError("feedback_failed")
    try:
        query = admin_client().table("review_attempts").select("request_id").eq("request_id", request_id)
        if actor.role not in ("admin", "super_admin"):
            query = query.eq("user_id", actor.user_id)
        if not query.limit(1).execute().data:
            raise AccountError("feedback_failed")
        admin_client().table("review_feedback").insert({"request_id": request_id, "rule_code": rule_code, "source": source,
            "verdict": verdict, "note": (note or "").strip()[:FEEDBACK_NOTE_MAX], "created_by": actor.user_id}).execute()
    except AccountError:
        raise
    except Exception as exc:
        raise AccountError("feedback_failed") from exc


def list_feedback(client, session, days=30):
    """Admins only: the last ``days`` of feedback, newest first, with the author's username."""
    verified_actor(client, session, require_admin=True)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = admin_client().table("review_feedback").select(
        "id,request_id,rule_code,source,verdict,note,created_by,created_at,example_text,example_approved").gte(
        "created_at", since).order("created_at", desc=True).limit(2000).execute().data or []
    people = {p["id"]: p.get("username") or "" for p in admin_client().table("profiles").select("id,username").limit(1000).execute().data or []}
    return [dict(row, username=people.get(row.get("created_by"), "")) for row in rows]


def approve_example(client, session, feedback_id, example_text, approved=True):
    """Admins only. The example must already have client names, numbers and dates removed: it goes into the Gemini prompt.
    approved=False takes an example back out of the prompt."""
    verified_actor(client, session, require_admin=True)
    feedback_id = str(uuid.UUID(str(feedback_id)))
    text = re.sub(r"\s+", " ", example_text or "").strip()
    if approved and not 10 <= len(text) <= EXAMPLE_MAX:
        raise AccountError("example_invalid")
    try:
        admin_client().table("review_feedback").update({"example_text": text or None, "example_approved": bool(approved)}).eq(
            "id", feedback_id).execute()
    except Exception as exc:
        raise AccountError("access_update_failed") from exc


def approved_examples(client=None, limit=20):
    """Approved examples, newest first, for the Gemini prompt. ``client`` is a database client (default: the
    server's service client). Server-side only. Never fails a review: on any error it returns []."""
    try:
        rows = (client or admin_client()).table("review_feedback").select("example_text").eq("example_approved", True).order(
            "created_at", desc=True).limit(max(1, min(int(limit), 100))).execute().data or []
    except Exception:
        logging.getLogger(__name__).warning("Approved examples unavailable")
        return []
    return [row["example_text"].strip() for row in rows if (row.get("example_text") or "").strip()]
