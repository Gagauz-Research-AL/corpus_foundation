import os

RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")
RANKER_PORT = int(os.environ.get("RANKER_PORT", "9090"))
DEFAULT_BATCH_SIZE = 5
DEBUG_WORD_PERPLEXITY = os.environ.get(
    "RANKER_DEBUG_WORD_PERPLEXITY", ""
).strip().lower() in {"1", "true", "yes", "on"}