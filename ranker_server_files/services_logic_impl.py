import json
import logging
import os
import threading
import time
from datetime import datetime

from tagger_files.sentence_ranker import SentenceRanker, _extract_words, _strip_tags


RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
DEFAULT_BATCH_SIZE = 5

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
                "page_nr": td.get("page_nr", 0),
                "sentence_index": td.get("sentence_index", i + 1),
                "total": td.get("total_sentences", 1),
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
        project.ranker._tagged_texts = [_strip_tags(t) for t in old_texts]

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
            if entry.get("tagged"):
                known.update(_extract_words(entry["tagged"]))
                old_texts.append(entry["tagged"])
        return data, known, old_texts

    @staticmethod
    def _save_manual_tagged(project):
        os.makedirs(project.base, exist_ok=True)
        with open(project.manual_path, 'w', encoding='utf-8') as f:
            json.dump(project.tagged_data, f, ensure_ascii=False, indent=2)


def _get_next_batch(project, batch_size):
    if project._cached_scores:
        batch = project._cached_scores[:batch_size]
        project._cached_scores = project._cached_scores[batch_size:]
        return batch

    candidates = []
    for s in project._sentences:
        if s["index"] in project._dispatched_indices:
            continue
        words = _extract_words(_strip_tags(s["text"]))
        novelty = len(words - project.known_words)
        candidates.append({"idx": s["index"], "score": float(novelty)})
    candidates.sort(key=lambda x: -x["score"])
    return candidates[:batch_size]


def _load_crashing(project):
    if not os.path.exists(project.crashing_path):
        return []
    with open(project.crashing_path, "r") as f:
        return [json.loads(line) for line in f if line.strip()]


def _save_crashing(project, entries):
    with open(project.crashing_path, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _start_background_rebuild(project):
    if project._rebuilding:
        return
    project._rebuilding = True
    t = threading.Thread(target=_background_rebuild, args=(project,), daemon=True)
    t.start()


def _background_rebuild(project):
    tagged_before = len(project.ranker._tagged_texts)
    try:
        if not tagged_before:
            print(f"[{project.name}] Background rebuild: no tagged texts, skipping")
            project._rebuilding = False
            return

        t0 = time.time()
        project.ranker._train_models()
        train_time = time.time() - t0
        print(f"[{project.name}] Trained {len(project.ranker._tagged_texts)} texts in {train_time:.2f}s")

        new_scores = []
        new_crashing = []

        t1 = time.time()
        for s in project._sentences:
            if s["index"] in project._dispatched_indices:
                continue

            try:
                score = project.ranker.score_sentence(s["text"], project.known_words)
                new_scores.append({"idx": s["index"], "score": score})
            except Exception as e:
                print(f"[{project.name}] scoring crashed idx={s['index']}: {e}")
                new_crashing.append({
                    "idx": s["index"],
                    "text": s["text"][:500],
                    "file_name": s["file_name"],
                    "page_nr": s["page_nr"],
                    "sentence_index": s["sentence_index"],
                    "total": s["total"],
                    "error": str(e)[:200],
                    "added": datetime.utcnow().isoformat(),
                })

        new_scores.sort(key=lambda x: -x["score"])
        project._cached_scores = new_scores
        _save_crashing(project, new_crashing)
        score_time = time.time() - t1

        print(f"[{project.name}] Scored {len(new_scores)} sentences in {score_time:.2f}s"
              f" ({len(new_scores)/max(score_time, 0.001):.0f} sentences/s),"
              f" {len(new_crashing)} crashed")
    except Exception as e:
        print(f"[{project.name}] Background rebuild failed: {e}")
    finally:
        project._rebuilding = False
        if len(project.ranker._tagged_texts) > tagged_before:
            _start_background_rebuild(project)


project_registry = ProjectRegistry()
