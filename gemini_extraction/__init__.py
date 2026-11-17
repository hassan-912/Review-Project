"""Gemini document extraction: one request per client file, validated locally."""


def run_extraction(*args, **kwargs):
    # Imported lazily so the sign-in and upload screens don't load the extraction stack.
    from .service import run_extraction as run
    return run(*args, **kwargs)
