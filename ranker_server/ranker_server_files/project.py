import json
import logging
import os
import re
import threading

from ranker_server_files.nlp.sentence_ranker import SentenceRanker

from ranker_server_files.config import (
    DEFAULT_BATCH_SIZE,
    RANKER_PROJECTS_DIR,
    RANKER_TOKENIZER,
)
from ranker_server_files.dispatch_tx import SourceIdentity
from ranker_server_files.manual_corpus import (
    ManualCorpusStore,
    atomic_write_json,
    identity_key,
    import_identity_keys,
    is_approved_entry,
    rebuild_manual_caches,
    register_atexit_close,
    validate_approved_entries,
)
from ranker_server_files.manual_corpus_sqlite import ManualCorpusRepository
from ranker_server_files.proper_name_bank import ValidatedProperNameBank
from ranker_server_files.tag_candidates import validate_task_data

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)

_PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class InvalidProjectName(ValueError):
    pass


def validate_project_name(name):
    if not isinstance(name, str) or not _PROJECT_NAME_RE.fullmatch(name):
        raise InvalidProjectName(f"invalid project name: {name!r}")
    return name


class ProjectState:
    def __init__(self, name):
        self.name = validate_project_name(name)
        self.base = os.path.join(RANKER_PROJECTS_DIR, self.name)
        self.config_path = os.path.join(self.base, "config.json")
        self.import_path = os.path.join(self.base, "import.json")
        self.manual_path = os.path.join(self.base, "manual_tagged_corpus.jsonl")
        self.manual_db_path = os.path.join(self.base, "manual_corpus.sqlite3")
        self.models_dir = os.path.join(self.base, "models")
        self.dispatch_db_path = os.path.join(self.base, "dispatch.sqlite3")
        self.validated_proper_names_path = os.path.join(
            self.base, "validated_proper_names.sqlite3",
        )
        self.validated_proper_names_bank = ValidatedProperNameBank(
            self.validated_proper_names_path,
        )

        self.config = {
            "ls_project_id": None,
            "batch_size": DEFAULT_BATCH_SIZE,
            "created_at": "",
            "model_phase": "bootstrap",
        }
        self.ranker = None
        self.known_words = set()
        self.approved_forms = {}
        self.validated_proper_names = set()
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
            clean = entry["corrected"]
            if clean.strip():
                texts.append(clean)
        return texts

    def turkism_texts(self):
        texts = []
        seen = set()
        for entry in self.tagged_data:
            if not entry.get("rejected"):
                continue
            tags = entry.get("tags")
            if not isinstance(tags, list):
                continue
            if not any(
                isinstance(tag, dict)
                and str(tag.get("type", "")).strip().lower() == "turkism"
                for tag in tags
            ):
                continue
            original = entry.get("original")
            if not isinstance(original, str) or not original.strip():
                continue
            if original in seen:
                continue
            seen.add(original)
            texts.append(original)
        return texts

    def tokenizer_texts(self):
        approved_by_key = {}
        reviewed_keys = set()
        for entry in self.tagged_data:
            key = identity_key(entry)
            if key is None:
                continue
            reviewed_keys.add(key)
            if is_approved_entry(entry):
                approved_by_key[key] = entry["corrected"]

        texts = []
        override_count = 0
        excluded_count = 0
        for sentence in self._sentences:
            key = identity_key(sentence)
            if key is not None and key in approved_by_key:
                clean = approved_by_key[key]
                override_count += 1
            elif key is not None and key in reviewed_keys:
                excluded_count += 1
                continue
            else:
                clean = sentence.get("text", "")
            if clean.strip():
                texts.append(clean)

        logger.info(
            "[%s] Tokenizer corpus: %s import sentences, %s approved overrides, "
            "%s rejected/skipped excluded, %s training sentences",
            self.name, len(self._sentences), override_count, excluded_count,
            len(texts),
        )
        return texts


class ProjectRegistry:
    def __init__(self):
        self._projects = {}

    def load_or_create(self, name):
        name = validate_project_name(name)
        if name in self._projects:
            return self._projects[name]

        project = ProjectState(name)
        project.config = self._load_config(name)

        with open(project.import_path) as f:
            tasks = json.load(f)
        logger.info(f"[{name}] Loading import.json: {len(tasks)} tasks found")
        skipped = 0
        duplicates = 0
        seen_texts = set()
        for i, task in enumerate(tasks):
            td = task.get("data", {})
            raw = td.get("raw_text", "")
            raw_key = raw.strip()
            if not raw_key:
                skipped += 1
                continue
            if raw_key in seen_texts:
                duplicates += 1
                continue
            seen_texts.add(raw_key)
            validate_task_data(td, raw, {
                "project": name,
                "task_index": i,
                "file_name": td.get("file_name", ""),
                "relative_path": td.get("relative_path", ""),
                "page_nr": td.get("page_nr", 0),
                "sentence_index": td.get("sentence_index", i + 1),
            })
            project._sentences.append({
                "index": len(project._sentences),
                "text": raw,
                "file_name": td.get("file_name", ""),
                "relative_path": td.get("relative_path", ""),
                "page_nr": td.get("page_nr", 0),
                "sentence_index": td.get("sentence_index", i + 1),
                "total": td.get("total_sentences", 1),
                "data": td,
            })
        if skipped:
            logger.info(f"[{name}] Skipped {skipped} empty tasks from import.json")
        if duplicates:
            logger.info(f"[{name}] Skipped {duplicates} duplicate tasks from import.json")
        logger.info(f"[{name}] Built {len(project._sentences)} sentences from import.json")

        project.ranker = SentenceRanker(
            corpus_path=None,
            limit_first_file=False,
            retrain_every=project.config.get("batch_size", DEFAULT_BATCH_SIZE),
            models_dir=project.models_dir,
            tokenizer=RANKER_TOKENIZER,
        )
        load_models = getattr(project.ranker, "load_persisted_models", None)
        if load_models is not None:
            load_models()

        project.tagged_data = self._load_manual_corpus(project)
        project.validate_approved_entries(project.tagged_data)
        rebuild_manual_caches(project)
        project.manual_corpus = ManualCorpusStore(
            project,
            project.manual_db_path,
            project.manual_path,
            project.tagged_data,
        )
        register_atexit_close(project.manual_corpus)

        project.validated_proper_names_bank.initialize()
        project.validated_proper_names = (
            project.validated_proper_names_bank.load_names()
        )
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
    def _load_manual_corpus(project):
        repository = ManualCorpusRepository(project.manual_db_path)
        try:
            return repository.load_all()
        finally:
            repository.close()

    def find_by_ls_project_id(self, project_id):
        target = str(project_id)
        for project in self._projects.values():
            if str(project.config.get("ls_project_id")) == target:
                return project
        if not os.path.isdir(RANKER_PROJECTS_DIR):
            return None
        for entry in os.listdir(RANKER_PROJECTS_DIR):
            try:
                validate_project_name(entry)
            except InvalidProjectName:
                continue
            project_dir = os.path.join(RANKER_PROJECTS_DIR, entry)
            config_path = os.path.join(project_dir, "config.json")
            import_path = os.path.join(project_dir, "import.json")
            if not os.path.isfile(config_path) or not os.path.isfile(import_path):
                continue
            try:
                with open(config_path, "r", encoding="utf-8") as handle:
                    config = json.load(handle)
            except (OSError, ValueError):
                continue
            if str(config.get("ls_project_id")) == target:
                return self.load_or_create(entry)
        return None


project_registry = ProjectRegistry()
