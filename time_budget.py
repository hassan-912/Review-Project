"""Run slow outside calls (Gemini) with a hard total time limit for the person waiting."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from settings import setting


def budget_s(name: str, default: float, minimum: float = 15.0) -> float:
    try:
        return max(minimum, float(setting(name, str(default)) or default))
    except ValueError:
        return float(default)


def start(work):
    """Begin `work` on a worker thread now (keeping the page context); collect it later with wait()."""
    try:
        from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
        context = get_script_run_ctx(suppress_warning=True)
    except Exception:
        add_script_run_ctx = context = None
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='time-budget')

    def run():
        if context is not None:
            add_script_run_ctx(threading.current_thread(), context)
        return work()

    future = pool.submit(run)
    pool.shutdown(wait=False)
    return future


def wait(future, budget: float):
    try:
        return future.result(timeout=max(0.0, budget))
    except FutureTimeout:
        raise TimeoutError(f'exceeded its {budget:.0f} s time budget') from None


def run_within(work, budget: float):
    """Return work() or raise TimeoutError after `budget` seconds. A late result is dropped by the caller."""
    return wait(start(work), budget)


def attempt_max_age():
    """Longest time a review attempt may stay 'running'. The slowest saved review took about
    16 minutes plus up to 4 minutes for the letter check; past this its process is gone."""
    from datetime import timedelta
    return timedelta(minutes=budget_s('REVIEW_ATTEMPT_MAX_MINUTES', 30, minimum=30))
