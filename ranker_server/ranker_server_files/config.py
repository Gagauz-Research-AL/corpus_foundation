import os


def _parse_choice_env(name, default, choices):
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value not in choices:
        allowed = ", ".join(sorted(choices))
        raise ValueError(f"{name} must be one of {allowed}; got {raw!r}")
    return value


RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "").strip().rstrip("/")
if not LABEL_STUDIO_URL:
    raise RuntimeError("LABEL_STUDIO_URL must be set in .env")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")
RANKER_PORT = int(os.environ.get("RANKER_PORT") or "8080")
RANKER_TOKENIZER = _parse_choice_env("RANKER_TOKENIZER", "morph", {"morph", "spm"})
DEFAULT_BATCH_SIZE = 5
DEBUG_WORD_PERPLEXITY = os.environ.get(
    "RANKER_DEBUG_WORD_PERPLEXITY", ""
).strip().lower() in {"1", "true", "yes", "on"}
