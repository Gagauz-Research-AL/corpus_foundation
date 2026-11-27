import json
import logging
import os

from tagger_files.sentence_ranker import SentenceRanker
from tagger_files.utils import extract_words, strip_tags

from ranker_server_files.config import (
    DEFAULT_BATCH_SIZE,
    MANUAL_CORPUS_BUFFERED_MODE,
    MANUAL_CORPUS_FLUSH_SECONDS,
    RANKER_PROJECTS_DIR,
)
from ranker_server_files.manual_corpus import (
    ManualCorpusStore,
    atomic_write_json,
    register_atexit_flush,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


class ProjectState:
    def __init__(self, name):
        self.name = name
        self.base = os.path.join(RANKER_PROJECTS_DIR, name)
        self.config_path = os.path.join(self.base, "config.json")
        self.import_path = os.path.join(self.base, "import.json")
        self.manual_path = os.path.join(self.base, "manual_tagged_corpus.json")
        self.models_dir = os.path.join(self.base, "models")

        self.config = {"ls_project_id": None, "batch_size": DEFAULT_BATCH_SIZE, "created_at": ""}
        self.ranker = None
        self.known_words = set()
        self.tagged_data = []
        self.annotated_ids = set()
        self._sentences = []
        self._dispatched_indices = set()
        self._cached_scores = []
        self._rebuilding = False
        self.crashing_path = os.path.join(self.base, "crashing_sentences.txt")


class ProjectRegistry:
    def __init__(self):
        self._projects = {}

    def load_or_create(self, name):
        if name in self._projects:
            return self._projects[name]

        project = ProjectState(name)
        project.config = self._load_config(name)

        with open(project.import_path) as f:
            tasks = json.load(f)
        logger.info(f"[{name}] Loading import.json: {len(tasks)} tasks found")
        skipped = 0
        for i, task in enumerate(tasks):
            td = task.get("data", {})
            raw = td.get("raw_text", "")
            if not raw.strip():
                skipped += 1
                continue
            project._sentences.append({
                "index": len(project._sentences),
                "text": raw,
                "file_name": td.get("file_name", ""),
                "relative_path": td.get("relative_path", ""),
                "page_nr": td.get("page_nr", 0),
                "sentence_index": td.get("sentence_index", i + 1),
                "total": td.get("total_sentences", 1),
                "data": td,
                "tags": td.get("tags") or td.get("underlines") or [],
            })
        if skipped:
            logger.info(f"[{name}] Skipped {skipped} empty tasks from import.json")
        logger.info(f"[{name}] Built {len(project._sentences)} sentences from import.json")

        project.ranker = SentenceRanker(
            corpus_path=None,
            limit_first_file=False,
            retrain_every=project.config.get("batch_size", DEFAULT_BATCH_SIZE),
            models_dir=project.models_dir,
        )

        project.tagged_data, known, old_texts = self._load_manual_tagged(project)
        project.known_words.update(known)
        project.ranker._tagged_texts = [strip_tags(t) for t in old_texts]
        project.manual_corpus = ManualCorpusStore(
            project,
            project.manual_path,
            project.tagged_data,
            buffered_mode=MANUAL_CORPUS_BUFFERED_MODE,
            flush_seconds=MANUAL_CORPUS_FLUSH_SECONDS,
        )
        register_atexit_flush(project.manual_corpus)

        self._projects[name] = project
        return project

    @staticmethod
    def _load_config(name):
        path = os.path.join(RANKER_PROJECTS_DIR, name, "config.json")
        if os.path.exists(path):
            with open(path, 'r') as f:
                return json.load(f)
        return {"ls_project_id": None, "batch_size": DEFAULT_BATCH_SIZE, "created_at": ""}

    @staticmethod
    def _save_config(project):
        os.makedirs(project.base, exist_ok=True)
        with open(project.config_path, 'w') as f:
            json.dump(project.config, f, indent=2)

    @staticmethod
    def _load_manual_tagged(project):
        if not os.path.exists(project.manual_path):
            return [], set(), []
        with open(project.manual_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        known = set()
        old_texts = []
        for entry in data:
            corrected = entry.get("corrected")
            if corrected:
                known.update(extract_words(corrected))
                old_texts.append(corrected)
        return data, known, old_texts

    @staticmethod
    def _save_manual_tagged(project):
        atomic_write_json(project.manual_path, project.tagged_data)


project_registry = ProjectRegistry()