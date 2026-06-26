import json
import logging
import os
import re
from datetime import datetime

from flask import Flask, request, jsonify
from label_studio_sdk import LabelStudio

from tagger_files.sentence_ranker import SentenceRanker, _extract_words, _strip_tags
from dehyphenise_util import dehyphenise_v2, _HYPHEN_CANDIDATE_RE

_user_cache = {}

app = Flask(__name__)

# ---------- config ----------

RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")
RANKER_PORT = int(os.environ.get("RANKER_PORT", "9090"))
DEFAULT_BATCH_SIZE = 5

_label_studio_client = None


def get_label_studio_client():
    global _label_studio_client
    if _label_studio_client is None:
        _label_studio_client = LabelStudio(
            base_url=LABEL_STUDIO_URL,
            api_key=LABEL_STUDIO_API_KEY,
        )
    return _label_studio_client

# ---------- HTML tag styles ----------

_TAG_TO_HTML_RE = re.compile(r'<([a-zA-Z0-9\-_]+)>|</([a-zA-Z0-9\-_]+)>')
_TAG_STYLES = {
    'candidate': 'background:#fff3cd',
    'left': 'color:#0390fc;font-weight:bold',
    'right': 'color:#0390fc;font-weight:bold',
    'romanism': 'color:#dc3545;font-weight:bold',
    'hyphenated': 'background:#fff3cd',
    'unknown': 'color:#6f42c1;font-weight:bold',
    'known-auto-match_exact_case': 'color:#17a2b8',
    'known-auto-match_lower_case': 'color:#17a2b8',
    'known-word-bank_exact_case': 'color:#28a745',
    'known-word-bank_lower_case': 'color:#28a745',
}

# ---------- project state ----------

projects = {}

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
        self.cached_tasks = {}
        self.annotated_ids = set()
        self._sentences = []
        self._dispatched_indices = set()
        self._setup_complete = False


# ---------- project helpers ----------

def _load_config(name):
    path = os.path.join(RANKER_PROJECTS_DIR, name, "config.json")
    if os.path.exists(path):
        with open(path, 'r') as f:
            return json.load(f)
    return {"ls_project_id": None, "batch_size": DEFAULT_BATCH_SIZE, "created_at": ""}


def _save_config(project):
    os.makedirs(project.base, exist_ok=True)
    with open(project.config_path, 'w') as f:
        json.dump(project.config, f, indent=2)


def load_or_create_project(name):
    if name in projects:
        return projects[name]

    project = ProjectState(name)
    project.config = _load_config(name)

    # Load import.json for task list
    if os.path.exists(project.import_path):
        try:
            with open(project.import_path, 'r') as f:
                tasks = json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            app.logger.info(f"[{name}] Failed to parse import.json: {e}")
            tasks = []
        app.logger.info(f"[{name}] Loading import.json: {len(tasks)} tasks found")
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
            app.logger.info(f"[{name}] Skipped {skipped} empty tasks from import.json")
        app.logger.info(f"[{name}] Built {len(project._sentences)} sentences from import.json")
    else:
        app.logger.info(f"[{name}] No import.json at {project.import_path}")

    # Load manual tagged data
    if os.path.exists(project.manual_path):
        try:
            with open(project.manual_path, 'r') as f:
                project.tagged_data = json.load(f)
        except (json.JSONDecodeError, IOError) as e:
            app.logger.info(f"[{name}] Failed to parse manual_tagged_corpus.json: {e}")
            project.tagged_data = []
        for entry in project.tagged_data:
            if entry.get("tagged"):
                project.known_words.update(_extract_words(entry["tagged"]))

    # Create SentenceRanker (no corpus needed — we only use model training)
    project.ranker = SentenceRanker(
        corpus_path=None,
        limit_first_file=False,
        retrain_every=project.config.get("batch_size", DEFAULT_BATCH_SIZE),
        models_dir=project.models_dir,
    )

    # Restore previously tagged texts into ranker
    project.ranker._tagged_texts = [
        _strip_tags(e["tagged"]) for e in project.tagged_data if e.get("tagged")
    ]

    projects[name] = project
    return project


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


def _save_manual_tagged(project):
    os.makedirs(project.base, exist_ok=True)
    with open(project.manual_path, 'w', encoding='utf-8') as f:
        json.dump(project.tagged_data, f, ensure_ascii=False, indent=2)


def _compute_score(project, sentence_text):
    words = _extract_words(sentence_text)
    novelty = len(words - project.known_words)
    return 1.0 / (1.0 + novelty)


def _tags_to_html(text):
    def replacer(m):
        if m.group(1):
            style = _TAG_STYLES.get(m.group(1), '')
            return f'<span style="{style}">' if style else '<span>'
        return '</span>'
    return _TAG_TO_HTML_RE.sub(replacer, text)


def _compute_novelty(project, text):
    return len(_extract_words(text) - project.known_words)


def rebuild_novelty_cache(project):
    candidates = []
    for s in project._sentences:
        if s["index"] in project._dispatched_indices:
            continue
        n = _compute_novelty(project, s["text"])
        candidates.append((s["index"], n))
    candidates.sort(key=lambda x: -x[1])
    return candidates


def sync_dispatched(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        app.logger.info(f"[{project.name}] sync_dispatched: no LS project ID, skipping")
        return
    try:
        app.logger.info(f"[{project.name}] sync_dispatched: fetching tasks for LS project {ls_id}")
        tasks_data = list(get_label_studio_client().tasks.list(project=int(ls_id)))
        app.logger.info(f"[{project.name}] sync_dispatched: {len(tasks_data)} existing tasks in LS")
        before = len(project._dispatched_indices)
        for task in tasks_data:
            td = task.data
            fn = str(td.get("file_name", ""))
            pn = str(td.get("page_nr", ""))
            si = str(td.get("sentence_index", ""))
            for s in project._sentences:
                if str(s["file_name"]) == fn and str(s["page_nr"]) == pn and str(s["sentence_index"]) == si:
                    project._dispatched_indices.add(s["index"])
                    break
        new_matched = len(project._dispatched_indices) - before
        app.logger.info(f"[{project.name}] sync_dispatched: matched {new_matched} new tasks (total dispatched: {len(project._dispatched_indices)})")
    except Exception as e:
        app.logger.info(f"[{project.name}] sync_dispatched: request failed: {e}")


def dispatch_batch(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        app.logger.info(f"[{project.name}] dispatch_batch: no LS project ID, skipping")
        return
    batch_size = max(1, project.config.get("batch_size", DEFAULT_BATCH_SIZE))
    candidates = rebuild_novelty_cache(project)
    app.logger.info(f"[{project.name}] dispatch_batch: {len(candidates)} candidates, {len(project._dispatched_indices)} already dispatched, batch_size={batch_size}")
    if not candidates:
        app.logger.info(f"[{project.name}] dispatch_batch: no candidates (total sentences: {len(project._sentences)})")
        return
    batch = candidates[:batch_size]
    ls_tasks = []
    for idx, _ in batch:
        s = project._sentences[idx]
        raw_text = s["text"]
        if project.known_words and _HYPHEN_CANDIDATE_RE.search(raw_text):
            known_lower = {w.lower() for w in project.known_words}
            dehyphenised = dehyphenise_v2(raw_text, project.known_words, known_lower, "known-auto-")
            if len(dehyphenised["text"]) != len(raw_text):
                app.logger.info(
                    f"[{project.name}] Dehyphenated: {raw_text[:80]} → {dehyphenised['text'][:80]}"
                )
            raw_text = dehyphenised["text"]
        ls_tasks.append({
            'data': {
                'original': _tags_to_html(raw_text),
                'raw_text': raw_text,
                'file_name': s["file_name"],
                'page_nr': s["page_nr"],
                'sentence_index': s["sentence_index"],
                'total_sentences': s["total"],
                'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
            }
        })
        project._dispatched_indices.add(idx)
    try:
        app.logger.info(f"[{project.name}] dispatch_batch: importing {len(ls_tasks)} tasks to LS project {ls_id}")
        get_label_studio_client().projects.import_tasks(id=int(ls_id), request=ls_tasks)
        app.logger.info(f"[{project.name}] Dispatched {len(ls_tasks)} tasks")
    except Exception as e:
        app.logger.info(f"[{project.name}] Failed to dispatch batch: {e}")


def push_predictions_after_retrain(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        return
    try:
        app.logger.info(f"[{project.name}] push_predictions: fetching tasks for LS project {ls_id}")
        tasks = list(get_label_studio_client().tasks.list(project=int(ls_id)))
    except Exception as e:
        app.logger.info(f"[{project.name}] push_predictions: failed to fetch tasks: {e}")
        return

    for task in tasks:
        tid = task.id
        if tid in project.annotated_ids:
            continue
        raw = task.data.get("raw_text", "")
        if not raw:
            continue
        score = _compute_score(project, raw)
        try:
            app.logger.info(f"[{project.name}] push_predictions: pushing score {score:.3f} for task {tid}")
            get_label_studio_client().predictions.create(
                task=tid,
                result=[
                    {
                        "from_name": "status",
                        "to_name": "original",
                        "type": "choices",
                        "value": {"choices": ["Accepted"]}
                    }
                ],
                score=score,
                model_version="ranker_v1"
            )
        except Exception as e:
            app.logger.info(f"[{project.name}] push_predictions: failed for task {tid}: {e}")


def extract_ls_project_id(data):
    proj = data.get("project", {})
    if isinstance(proj, dict):
        return proj.get("id")
    if isinstance(proj, (str, int)):
        proj_str = str(proj)
        if "." in proj_str:
            return proj_str.split(".")[0]
        return proj_str
    return None


# ---------- shared handlers ----------

def handle_setup(project_name):
    project = load_or_create_project(project_name)
    app.logger.info(f"[{project_name}] Setup: {len(project._sentences)} sentences, LS project ID: {project.config.get('ls_project_id')}")

    batch_size_arg = request.args.get("batch_size")
    if batch_size_arg is not None:
        try:
            batch_size_arg = int(batch_size_arg)
        except (ValueError, TypeError):
            app.logger.info(f"[{project_name}] Invalid batch_size value: {batch_size_arg}, ignoring")
            batch_size_arg = None
    if batch_size_arg is not None:
        project.config["batch_size"] = batch_size_arg
        _save_config(project)
        app.logger.info(f"[{project_name}] Batch size set to {batch_size_arg}")
        return jsonify({"ok": True})

    data = request.get_json(force=True)
    ls_id = extract_ls_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        if not project.config.get("created_at"):
            project.config["created_at"] = datetime.utcnow().isoformat()
        _save_config(project)
        app.logger.info(f"[{project_name}] LS project ID extracted: {ls_id}")
    else:
        app.logger.info(f"[{project_name}] WARNING: could not extract LS project ID from request body")

    sync_dispatched(project)
    if project._setup_complete:
        app.logger.info(f"[{project_name}] Setup already done this session, skipping dispatch")
        return jsonify({"model_version": "ranker_v1"})

    dispatch_batch(project)
    project._setup_complete = True

    ls_id = project.config.get("ls_project_id")
    if ls_id:
        try:
            if project._sentences:
                s = project._sentences[0]
                verification_raw = s["text"]
                if project.known_words and _HYPHEN_CANDIDATE_RE.search(verification_raw):
                    known_lower = {w.lower() for w in project.known_words}
                    dehyphenised = dehyphenise_v2(verification_raw, project.known_words, known_lower, "known-auto-")
                    if len(dehyphenised["text"]) != len(verification_raw):
                        app.logger.info(
                            f"[{project_name}] Verif dehyphenated: {verification_raw[:80]} → {dehyphenised['text'][:80]}"
                        )
                    verification_raw = dehyphenised["text"]
                verification_data = {
                    'original': _tags_to_html(verification_raw),
                    'raw_text': verification_raw,
                    'file_name': s["file_name"],
                    'page_nr': s["page_nr"],
                    'sentence_index': s["sentence_index"],
                    'total_sentences': s["total"],
                    'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                    'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
                }
            else:
                verification_data = {"source": "ranker_setup", "message": "setup verification (no sentences)"}
            get_label_studio_client().tasks.create(
                project=int(ls_id),
                data=verification_data,
            )
            app.logger.info(f"[{project_name}] Setup verification task created in project {ls_id}")
        except Exception as e:
            app.logger.info(f"[{project_name}] Setup verification FAILED: {e}")

    return jsonify({"model_version": "ranker_v1"})


def handle_predict(project_name):
    project = load_or_create_project(project_name)
    data = request.get_json(force=True)

    ls_id = extract_ls_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        _save_config(project)

    tasks = data.get("tasks", [])
    results = []

    for task in tasks:
        tid = task.get("id")
        task_data = task.get("data", {})
        raw = task_data.get("raw_text", "")

        project.cached_tasks[tid] = {
            "raw_text": raw,
            "file_name": task_data.get("file_name", ""),
            "page_nr": task_data.get("page_nr"),
            "sentence_index": task_data.get("sentence_index"),
        }

        score = project.ranker.score_sentence(raw, project.known_words)

        if tid in project.annotated_ids:
            results.append({
                "task": tid,
                "score": 1.0,
                "result": [
                    {
                        "from_name": "status",
                        "to_name": "original",
                        "type": "choices",
                        "value": {"choices": ["Accepted"]}
                    }
                ],
                "model_version": "ranker_v1"
            })
        else:
            results.append({
                "task": tid,
                "score": score,
                "result": [],
                "model_version": "ranker_v1"
            })

    return jsonify({"results": results})


def handle_webhook(project_name):
    project = load_or_create_project(project_name)
    data = request.get_json(force=True)

    project_info = data.get("project", {})
    if isinstance(project_info, dict) and project_info.get("id"):
        project.config["ls_project_id"] = project_info["id"]
    elif isinstance(project_info, str) and "." in project_info:
        project.config["ls_project_id"] = project_info.split(".")[0]
    _save_config(project)

    annotation = data.get("annotation", {})
    completed_by = annotation.get("completed_by")
    author = "unknown"
    if completed_by:
        if completed_by not in _user_cache:
            user = get_label_studio_client().users.get(id=completed_by)
            _user_cache[completed_by] = (
                user.username
                or f"{user.first_name} {user.last_name}".strip()
                or user.email
                or str(completed_by)
            )
        author = _user_cache[completed_by]

    action = data.get("action", "")

    if action in ("ANNOTATION_CREATED", "ANNOTATION_UPDATED"):
        annotation = data.get("annotation", {})
        if annotation.get("was_cancelled"):
            return jsonify({"result": "ok", "status": "ok"}), 201

        task = data.get("task", {})
        tid = task.get("id")
        result_list = annotation.get("result", [])

        curated_text = None
        status_choice = None

        for r in result_list:
            if r.get("from_name") == "curated":
                curated_text = r.get("value", {}).get("text", [None])[0]
            elif r.get("from_name") == "status":
                status_choice = r.get("value", {}).get("choices", [None])[0]

        if tid is not None:
            project.annotated_ids.add(tid)

        if status_choice == "Rejected":
            project.tagged_data.append({
                "before": project.cached_tasks.get(tid, {}).get("raw_text", ""),
                "tagged": None,
                "rejected": True,
                "author": author,
            })
            _save_manual_tagged(project)

        elif curated_text:
            project.tagged_data.append({
                "before": project.cached_tasks.get(tid, {}).get("raw_text", ""),
                "tagged": curated_text,
                "rejected": False,
                "author": author,
            })
            _save_manual_tagged(project)
            project.known_words.update(_extract_words(curated_text))
            project.ranker.add_tagged(curated_text)

            if len(project.tagged_data) % project.config.get("batch_size", DEFAULT_BATCH_SIZE) == 0:
                dispatch_batch(project)

    elif action == "START_TRAINING":
        app.logger.info(f"[{project_name}] START_TRAINING received")
        project.ranker._tagged_texts = [
            _strip_tags(e["tagged"]) for e in project.tagged_data if e.get("tagged")
        ]
        project.ranker._train_models()
        app.logger.info(f"[{project_name}] Retrained on {len(project.ranker._tagged_texts)} texts")

    elif action == "ANNOTATION_DELETED":
        task = data.get("task", {})
        tid = task.get("id")
        if tid is not None:
            project.annotated_ids.discard(tid)

    return jsonify({"result": "ok", "status": "ok"}), 201


def handle_train(project_name):
    project = load_or_create_project(project_name)
    app.logger.info(f"[{project_name}] /train called")

    project.ranker._tagged_texts = [
        _strip_tags(e["tagged"]) for e in project.tagged_data if e.get("tagged")
    ]
    project.ranker._train_models()
    app.logger.info(f"[{project_name}] Retrained on {len(project.ranker._tagged_texts)} texts")

    push_predictions_after_retrain(project)

    proj_id = project.config.get("ls_project_id", "unknown")
    return jsonify({
        "result": "ok",
        "message": f"Project {proj_id} retrained on {len(project.ranker._tagged_texts)} tagged texts",
    })


def handle_push(project_name):
    project = load_or_create_project(project_name)
    app.logger.info(f"[{project_name}] /push called")

    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        return jsonify({"result": "error", "message": "No LS project ID configured"}), 400

    sync_dispatched(project)
    candidates = rebuild_novelty_cache(project)
    if not candidates:
        return jsonify({"result": "ok", "message": "No undispatched sentences remaining"})

    sentence_index, _ = candidates[0]
    sentence = project._sentences[sentence_index]
    raw_text = sentence["text"]
    if project.known_words and _HYPHEN_CANDIDATE_RE.search(raw_text):
        known_lower = {w.lower() for w in project.known_words}
        dehyphenised = dehyphenise_v2(raw_text, project.known_words, known_lower, "known-auto-")
        if len(dehyphenised["text"]) != len(raw_text):
            app.logger.info(f"[{project_name}] /push dehyphenated: {raw_text[:80]} → {dehyphenised['text'][:80]}")
        raw_text = dehyphenised["text"]

    task_data = {
        'data': {
            'original': _tags_to_html(raw_text),
            'raw_text': raw_text,
            'file_name': sentence["file_name"],
            'page_nr': sentence["page_nr"],
            'sentence_index': sentence["sentence_index"],
            'total_sentences': sentence["total"],
            'file_line': f'{sentence["file_name"]} | page {sentence["page_nr"] + 1}',
            'page_line': f'sentence {sentence["sentence_index"]}/{sentence["total"]} ({(sentence["sentence_index"] / sentence["total"]) * 100:.0f}%)',
        }
    }

    try:
        get_label_studio_client().projects.import_tasks(id=int(ls_id), request=[task_data])
        project._dispatched_indices.add(sentence_index)
        app.logger.info(f"[{project_name}] /push dispatched sentence {sentence_index}")
    except Exception as error:
        app.logger.info(f"[{project_name}] /push failed: {error}")
        return jsonify({"result": "error", "message": str(error)}), 500

    return jsonify({
        "result": "ok",
        "message": "Pushed 1 sentence",
        "index": sentence_index,
        "raw_text": raw_text[:120],
    })


# ---------- endpoints ----------

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "UP"})


@app.route('/setup', methods=['POST'])
def setup_default():
    return handle_setup("Default")


@app.route('/predict', methods=['POST'])
def predict_default():
    return handle_predict("Default")


@app.route('/webhook', methods=['POST'])
def webhook_default():
    return handle_webhook("Default")


@app.route('/train', methods=['POST'])
def train_default():
    return handle_train("Default")


@app.route('/<project_name>/setup', methods=['POST'])
def setup_named(project_name):
    return handle_setup(project_name)


@app.route('/<project_name>/predict', methods=['POST'])
def predict_named(project_name):
    return handle_predict(project_name)


@app.route('/<project_name>/webhook', methods=['POST'])
def webhook_named(project_name):
    return handle_webhook(project_name)


@app.route('/<project_name>/train', methods=['POST'])
def train_named(project_name):
    return handle_train(project_name)


@app.route('/push', methods=['POST'])
def push_default():
    return handle_push("Default")


@app.route('/<project_name>/push', methods=['POST'])
def push_named(project_name):
    return handle_push(project_name)


@app.route('/debug/<int:project_id>', methods=['GET'])
def debug_project(project_id):
    results = {
        "config": {
            "project_id": project_id,
            "label_studio_url": LABEL_STUDIO_URL,
            "api_key_prefix": LABEL_STUDIO_API_KEY[:20] + "..." if LABEL_STUDIO_API_KEY else "NOT SET",
            "ranker_projects_dir": RANKER_PROJECTS_DIR,
        },
        "steps": [],
    }

    def step(name, func):
        try:
            result = func()
            results["steps"].append({"name": name, "ok": True, "result": str(result)[:300] if result else None})
        except Exception as e:
            results["steps"].append({"name": name, "ok": False, "error": str(e)[:500]})

    step("initialize SDK client", lambda: get_label_studio_client())

    step("fetch existing tasks", lambda: len(list(get_label_studio_client().tasks.list(project=project_id))))

    step("upload dummy task", lambda: get_label_studio_client().tasks.create(
        project=project_id,
        data={"dummy_key": "dummy_value", "source": "ranker_debug"},
    ))

    step("fetch tasks after upload", lambda: len(list(get_label_studio_client().tasks.list(project=project_id))))

    return jsonify(results)


# ---------- startup ----------

def startup():
    app.logger.setLevel(logging.INFO)
    os.makedirs(RANKER_PROJECTS_DIR, exist_ok=True)

    for entry in os.listdir(RANKER_PROJECTS_DIR):
        proj_dir = os.path.join(RANKER_PROJECTS_DIR, entry)
        if os.path.isdir(proj_dir):
            has_config = os.path.exists(os.path.join(proj_dir, "config.json"))
            has_import = os.path.exists(os.path.join(proj_dir, "import.json"))
            if has_config or has_import:
                app.logger.info(f"Found project: {entry}")

    app.logger.info(f"Server ready on port {RANKER_PORT}.")
    app.logger.info(f"Projects directory: {RANKER_PROJECTS_DIR}")


if __name__ == '__main__':
    startup()
    app.run(host='0.0.0.0', port=RANKER_PORT, debug=False)
