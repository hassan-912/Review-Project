"""Gemini document extraction: one request per client file, validated locally."""


def run_extraction(*args, **kwargs):
    # Imported lazily so the sign-in and upload screens don't load the extraction stack.
    from .service import run_extraction as run
    return run(*args, **kwargs)


def start_extraction(*args, **kwargs):
    from .service import start_extraction as run
    return run(*args, **kwargs)


def finish_extraction(*args, **kwargs):
    from .service import finish_extraction as run
    return run(*args, **kwargs)


def abandon(*args, **kwargs):
    from .service import abandon as run
    return run(*args, **kwargs)
