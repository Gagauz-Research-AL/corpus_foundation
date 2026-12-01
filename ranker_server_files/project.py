import json
import logging
import os
import threading

from tagger_files.sentence_ranker import SentenceRanker
from tagger_files.utils import extract_words, strip_tags

from ranker_server_files.config import (
    DEFAULT_BATCH_SIZE,
    MANUAL_CORPUS_BUFFERED_MODE,
    MANUAL_CORPUS_FLUSH_SECONDS,
    RANKER_PROJECTS_DIR,
)
from ranker_server_files.dispatch_tx import SourceIdentity
from ranker_server_files.manual_corpus import (
    ManualCorpusStore,
    atomic_write_json,
    identity_key,
    import_identity_keys,
    is_approved_entry,
    register_atexit_flush,
    validate_approved_entries,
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
        self.dispatch_db_path = os.path.join(self.base, "dispatch.sqlite3")

        self.config = {
            "ls_project_id": None,
            "batch_size": DEFAULT_BATCH_SIZE,
            "created_at": "",
            "model_phase": "bootstrap",
        }
        self.ranker = None
        self.known_words = set()
        self.tagged_data = []
        self.annotated_ids = set()
        self._sentences = []
        self._dispatched_indices = set()
        self._cached_scores = []
        self._rebuilding = False
        self._initial_training_started = False
        self._initial_training_lock = threading.Lock()
        self.crashing_path = os.path.join(self.base, "crashing_sentences.txt")
        self._dataset_revision = 0
        self._trained_revision = 0
        self._revision_lock = threading.Lock()
        self._import_identities_cache = None
        self.dispatch_tx_manager = None
        self._dispatch_lock = threading.RLock()
        self._dispatch_worker_lock = threading.Lock()
        self._retry_thread_started = False
        self._retry_stop = threading.Event()
        self._identity_to_indices = None

    @property
    def dataset_revision(self):
        with self._revision_lock:
            return self._dataset_revision

    @property
    def trained_revision(self):
        with self._revision_lock:
            return self._trained_revision

    @property
    def needs_retrain(self):
        with self._revision_lock:
            return self._dataset_revision > self._trained_revision

    def mark_dataset_changed(self):
        with self._revision_lock:
            self._dataset_revision += 1
            return self._dataset_revision

    def mark_dataset_trained(self, revision=None):
        with self._revision_lock:
            if revision is None:
                revision = self._dataset_revision
            self._trained_revision = revision
            return self._trained_revision

    def begin_initial_training(self):
        with self._initial_training_lock:
            if self._initial_training_started:
                return False
            self._initial_training_started = True
            return True

    @property
    def model_phase(self):
        return self.config.get("model_phase", "bootstrap")

    def set_model_phase(self, phase):
        if phase not in {"bootstrap", "approved_only"}:
            raise ValueError(f"unknown model phase: {phase!r}")
        if self.model_phase == phase:
            return
        self.config["model_phase"] = phase
        atomic_write_json(self.config_path, self.config)

    @property
    def pending_indices(self):
        if self.dispatch_tx_manager is not None:
            self.refresh_dispatched_indices()
        with self._dispatch_lock:
            return {
                sentence["index"]
                for sentence in self._sentences
                if sentence["index"] not in self._dispatched_indices
            }

    def get_pending_indices(self):
        return self.pending_indices

    def initialize_dispatch_state(self):
        from ranker_server_files.dispatch_tx_manager import DispatchTxManager
        from ranker_server_files.dispatch_tx_sqlite import (
            SQLiteDispatchTransactionRepository,
        )

        if self.dispatch_tx_manager is None:
            repository = SQLiteDispatchTransactionRepository(self.dispatch_db_path)
            self.dispatch_tx_manager = DispatchTxManager(repository)
        else:
            self.dispatch_tx_manager.initialize()
        self.refresh_dispatched_indices()
        return self.dispatch_tx_manager

    def _identities_to_indices(self):
        cached_size = getattr(self, "_identity_cache_size", None)
        if self._identity_to_indices is None or cached_size != len(self._sentences):
            mapping = {}
            for sentence in self._sentences:
                identity = SourceIdentity.try_from_value(sentence)
                if identity is None:
                    continue
                mapping.setdefault(identity, []).append(sentence["index"])
            self._identity_to_indices = mapping
            self._identity_cache_size = len(self._sentences)
        return self._identity_to_indices

    def refresh_dispatched_indices(self):
        if self.dispatch_tx_manager is None:
            return set(self._dispatched_indices)
        claimed = self.dispatch_tx_manager.claimed_identities()
        mapping = self._identities_to_indices()
        indices = set()
        for identity in claimed:
            indices.update(mapping.get(identity, ()))
        with self._dispatch_lock:
            self._dispatched_indices = indices
            return set(indices)

    def mark_dispatched(self, indices):
        with self._dispatch_lock:
            self._dispatched_indices.update(indices)

    def mark_pending(self, indices):
        with self._dispatch_lock:
            self._dispatched_indices.difference_update(indices)

    def import_identities(self):
        return import_identity_keys(self)

    def validate_approved_entries(self, entries=None):
        validate_approved_entries(self, entries)

    def all_import_reviewed(self):
        import_keys = self.import_identities()
        if not import_keys:
            return False
        reviewed_keys = {
            key for key in (identity_key(entry) for entry in self.tagged_data)
            if key is not None
        }
        return import_keys.issubset(reviewed_keys)

    def approved_texts(self):
        texts = []
        for entry in self.tagged_data:
            if not is_approved_entry(entry):
                continue
            clean = strip_tags(entry["corrected"])
            if clean.strip():
                texts.append(clean)
        return texts

    def tokenizer_texts(self):
        approved_by_key = {}
        for entry in self.tagged_data:
            if not is_approved_entry(entry):
                continue
            key = identity_key(entry)
            if key is not None:
                approved_by_key[key] = strip_tags(entry["corrected"])

        texts = []
        override_count = 0
        for sentence in self._sentences:
            key = identity_key(sentence)
            if key is not None and key in approved_by_key:
                clean = approved_by_key[key]
                override_count += 1
            else:
                clean = strip_tags(sentence.get("text", ""))
            if clean.strip():
                texts.append(clean)

        logger.info(
            "[%s] Tokenizer corpus: %s import sentences, %s approved overrides, "
            "%s training sentences",
            self.name, len(self._sentences), override_count, len(texts),
        )
        return texts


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
        load_models = getattr(project.ranker, "load_persisted_models", None)
        if load_models is not None:
            load_models()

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

        project.initialize_dispatch_state()
        from ranker_server_files.dispatch import start_retry_loop
        start_retry_loop(project)

        self._projects[name] = project
        if project.begin_initial_training():
            from ranker_server_files.background import start_background_rebuild
            start_background_rebuild(project)
        return project

    @staticmethod
    def _load_config(name):
        path = os.path.join(RANKER_PROJECTS_DIR, name, "config.json")
        if os.path.exists(path):
            with open(path, 'r') as f:
                config = json.load(f)
        else:
            config = {
                "ls_project_id": None,
                "batch_size": DEFAULT_BATCH_SIZE,
                "created_at": "",
            }
        config.setdefault("model_phase", "bootstrap")
        return config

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
        project.validate_approved_entries(data)
        known = set()
        old_texts = []
        for entry in data:
            if not is_approved_entry(entry):
                continue
            corrected = entry["corrected"]
            known.update(extract_words(corrected))
            old_texts.append(corrected)
        return data, known, old_texts

    @staticmethod
    def _save_manual_tagged(project):
        atomic_write_json(project.manual_path, project.tagged_data)


project_registry = ProjectRegistry()