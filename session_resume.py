"""Login restoration that survives tab reloads, new tabs and server restarts.

The server vault coordinates token rotation between tabs. The browser keeps only an
encrypted, server-sealed copy (handle + refresh token) so a restarted server can rebuild
the vault entry. Only this server can open the copy; it expires after 30 idle days.
"""
from dataclasses import dataclass,field
from threading import RLock
import base64
import hashlib
import json
import re
import secrets
import time

import streamlit as st
import streamlit.components.v2 as components
import accounts
from settings import setting

RESUME_DAYS = 30


@dataclass
class Entry:
    tokens: dict
    touched: float
    lock: RLock=field(default_factory=RLock)


class ResumeVault:
    def __init__(self,ttl=RESUME_DAYS*86400,capacity=5000,clock=time.monotonic):
        self.ttl,self.capacity,self.clock=ttl,capacity,clock
        self.entries={};self.lock=RLock()

    @staticmethod
    def valid(handle):return isinstance(handle,str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{43}',handle))

    @staticmethod
    def tokens(session):
        access=getattr(session,'access_token',None);refresh=getattr(session,'refresh_token',None)
        if not isinstance(access,str) or not isinstance(refresh,str) or not access or not refresh:return None
        expiry=getattr(session,'expires_at',0) or 0
        return dict(access=access,refresh=refresh,expiry=expiry if isinstance(expiry,(int,float)) else 0)

    def save(self,handle,session):
        tokens=self.tokens(session)
        if tokens is None:return None
        now=self.clock()
        with self.lock:
            for key,entry in list(self.entries.items()):
                if now-entry.touched>=self.ttl:self.entries.pop(key,None)
            entry=self.entries.get(handle) if self.valid(handle) else None
            if entry is None:
                if len(self.entries)>=self.capacity:
                    self.entries.pop(min(self.entries,key=lambda key:self.entries[key].touched))
                handle=secrets.token_urlsafe(32);entry=Entry(tokens,now);self.entries[handle]=entry
        with entry.lock:
            # A stale tab must not replace a newer rotated refresh token.
            if tokens['expiry']>entry.tokens['expiry'] or tokens==entry.tokens:entry.tokens=tokens
            entry.touched=now
        return handle

    def adopt(self,handle,session):
        """Recreate a sealed handle's entry after a server restart (handle came from the seal)."""
        tokens=self.tokens(session)
        if tokens is None or not self.valid(handle):return None
        with self.lock:
            entry=self.entries.get(handle)
            if entry is None:
                self.entries[handle]=Entry(tokens,self.clock())
                return handle
        with entry.lock:
            if tokens['expiry']>entry.tokens['expiry']:entry.tokens=tokens
            entry.touched=self.clock()
        return handle

    def discard(self,handle):
        if self.valid(handle):
            with self.lock:self.entries.pop(handle,None)

    def restore(self,handle,client):
        with self.lock:
            entry=self.entries.get(handle) if self.valid(handle) else None
            if entry is None or self.clock()-entry.touched>=self.ttl:
                self.entries.pop(handle,None) if self.valid(handle) else None
                raise accounts.AccountError('session_expired')
        with entry.lock:
            session=accounts.restore_session(client,entry.tokens['access'],entry.tokens['refresh'])
            tokens=self.tokens(session)
            if tokens is None:raise accounts.AccountError('session_expired')
            with self.lock:
                if self.entries.get(handle) is not entry:raise accounts.AccountError('session_expired')
                entry.tokens=tokens;entry.touched=self.clock()
            return session


@st.cache_resource
def vault():
    # Store no SDK clients or role/approval snapshots here. Every restored
    # connection creates its own client and runs the normal live access checks.
    return ResumeVault()


def _fernet():
    from cryptography.fernet import Fernet
    key=setting('SESSION_RESUME_KEY')
    if not key:
        # Derived from the server-only service key; rotating that key signs everyone out.
        secret=(setting('SUPABASE_SERVICE_ROLE_KEY') or '').encode()
        if not secret:raise accounts.AccountError('config_missing')
        key=base64.urlsafe_b64encode(hashlib.sha256(b'mg-session-resume-v2\0'+secret).digest())
    return Fernet(key)


def seal(handle,refresh):
    return _fernet().encrypt(json.dumps(dict(h=handle,r=refresh)).encode()).decode()


def unseal(blob):
    """Return (handle, refresh token) or raise session_expired. Never trusts unsealed input."""
    from cryptography.fernet import InvalidToken
    if not isinstance(blob,str) or not 40<=len(blob)<=4096:raise accounts.AccountError('session_expired')
    try:
        data=json.loads(_fernet().decrypt(blob.encode(),ttl=RESUME_DAYS*86400))
    except (InvalidToken,ValueError,TypeError):
        raise accounts.AccountError('session_expired') from None
    handle,refresh=data.get('h'),data.get('r')
    if not ResumeVault.valid(handle) or not isinstance(refresh,str) or not refresh:
        raise accounts.AccountError('session_expired')
    return handle,refresh


_bridge=components.component('mg_session_resume',html='<span></span>',js="""
export default function({data,parentElement,setStateValue}) {
  const key = 'mg-review-resume-v2:' + window.location.pathname;
  let handle = null, available = true;
  try {
    if (data.action === 'clear') window.localStorage.removeItem(key);
    else if (data.action === 'set') window.localStorage.setItem(key, data.handle);
    handle = window.localStorage.getItem(key);
  } catch (_) { available = false; }
  const next = {ready:true,handle,available};
  const encoded = JSON.stringify(next);
  // CCv2 may pass a ShadowRoot, which has no dataset of its own.
  const marker = parentElement.querySelector('span');
  if (!marker || marker.dataset.lastResume !== encoded) {
    if (marker) marker.dataset.lastResume = encoded;
    setStateValue('state',next);
  }
}
""")


def browser_state(action,handle=None,key='session_resume_bridge'):
    result=_bridge(key=key,data=dict(action=action,handle=handle),
        default={'state':{'ready':False,'handle':None}},on_state_change=lambda:None,height=0)
    return result.state or {}


def remember(session):
    handle=vault().save(st.session_state.get('resume_handle'),session)
    if handle:st.session_state.resume_handle=handle
    return handle


def sealed_copy():
    """The browser copy for the latest tokens; resealed only when the refresh token rotates."""
    handle=st.session_state.get('resume_handle')
    entry=vault().entries.get(handle) if ResumeVault.valid(handle) else None
    if entry is None:return None
    refresh=entry.tokens['refresh']
    cached=st.session_state.get('resume_sealed')
    if not cached or cached[0]!=(handle,refresh):
        cached=((handle,refresh),seal(handle,refresh))
        st.session_state.resume_sealed=cached
    return cached[1]


def save_in_browser():
    """Called from the session watchdog every second while signed in."""
    blob=sealed_copy()
    if blob:browser_state('set',blob,key='session_resume_writer')


def refresh(get_client,session):
    """Refresh through the shared vault entry so several tabs never reuse a rotated token."""
    handle=st.session_state.get('resume_handle')
    store=vault()
    entry=store.entries.get(handle) if ResumeVault.valid(handle) else None
    if entry is None:
        session=accounts.refresh_if_needed(get_client(),session)
        remember(session)
        return session
    with entry.lock:
        latest=entry.tokens
        if latest['expiry']>(getattr(session,'expires_at',0) or 0) and latest['refresh']!=getattr(session,'refresh_token',None):
            # Another tab already rotated the token: adopt its newer one.
            session=accounts.restore_session(get_client(),latest['access'],latest['refresh'])
        session=accounts.refresh_if_needed(get_client(),session)
    remember(session)
    return session


def forget():
    vault().discard(st.session_state.get('resume_handle'))
    st.session_state.pop('resume_sealed',None)


def hydrate(get_client):
    """Return false only while the browser is loading its sealed copy."""
    if st.session_state.get('resume_clear_pending'):
        state=browser_state('clear')
        if state.get('ready') and not state.get('handle'):st.session_state.pop('resume_clear_pending',None)
        return True
    session=st.session_state.get('supabase_session')
    if session:
        remember(session)
        return True
    state=browser_state('read')
    if not state.get('ready'):return False
    blob=state.get('handle')
    if not blob:return True
    try:
        handle,refresh_token=unseal(blob)
        store=vault()
        if handle in store.entries:
            restored=store.restore(handle,get_client())
        else:
            # The server restarted: rebuild this browser's entry from its sealed copy.
            restored=accounts.restore_session(get_client(),None,refresh_token)
            store.adopt(handle,restored)
        st.session_state.supabase_session=restored
        st.session_state.resume_handle=handle
    except accounts.AccountError as error:
        if str(error)!='session_expired':
            # The account service is unreachable: keep the saved login and try again on reload.
            st.session_state.notice='auth_unavailable'
            return True
        try:
            vault().discard(unseal(blob)[0])
        except accounts.AccountError:
            pass
        st.session_state.resume_clear_pending=True
        st.session_state.notice='session_expired'
        st.rerun()
    return True
