import os


def _parse_bool_env(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(
        f"{name} must be one of true/false, 1/0, yes/no, on/off; got {raw!r}"
    )


def _parse_choice_env(name, default, choices):
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value not in choices:
        allowed = ", ".join(sorted(choices))
        raise ValueError(f"{name} must be one of {allowed}; got {raw!r}")
    return value


def _parse_positive_int_env(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a positive integer; got {raw!r}") from None
    if value < 1:
        raise ValueError(f"{name} must be a positive integer; got {raw!r}")
    return value


RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")
RANKER_PORT = int(os.environ.get("RANKER_PORT", "9090"))
RANKER_TOKENIZER = _parse_choice_env("RANKER_TOKENIZER", "morph", {"morph", "spm"})
DEFAULT_BATCH_SIZE = 5
DEBUG_WORD_PERPLEXITY = os.environ.get(
    "RANKER_DEBUG_WORD_PERPLEXITY", ""
).strip().lower() in {"1", "true", "yes", "on"}
MANUAL_CORPUS_BUFFERED_MODE = _parse_bool_env(
    "RANKER_MANUAL_CORPUS_BUFFERED_MODE", False
)
MANUAL_CORPUS_FLUSH_SECONDS = _parse_positive_int_env(
    "RANKER_MANUAL_CORPUS_FLUSH_SECONDS", 60
)
