import json
import os
import re
import requests

from flask import Flask, request, jsonify

from tagger_files.sentence_ranker import SentenceRanker, _extract_words, _strip_tags

app = Flask(__name__)

# ---------- state ----------

CORPUS_PATH = os.environ.get("CORPUS_PATH", "deromanised_corpus.json")
MANUAL_TAGGED_PATH = os.environ.get("MANUAL_TAGGED_PATH", "manual_tagged_corpus.json")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
RANKER_PORT = int(os.environ.get("RANKER_PORT", "9090"))
BATCH_SIZE = 5

ranker = None
known_words = set()
tagged_data = []
cached_tasks = {}
annotated_ids = set()
project_id = None

_sentences = []
_dispatched_indices = set()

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


# ---------- helpers ----------

def _load_manual_tagged(path):
    if not os.path.exists(path):
        return [], set(), []
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    known = set()
    old_texts = []
    for entry in data:
        if entry.get("tagged"):
            known.update(_extract_words(entry["tagged"]))
            old_texts.append(entry["tagged"])
    return data, known, old_texts


def _save_manual_tagged(path, data):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _compute_score(sentence_text):
    words = _extract_words(sentence_text)
    novelty = len(words - known_words)
    return 1.0 / (1.0 + novelty)


def _tags_to_html(text):
    def replacer(m):
        if m.group(1):
            style = _TAG_STYLES.get(m.group(1), '')
            return f'<span style="{style}">' if style else '<span>'
        return '</span>'
    return _TAG_TO_HTML_RE.sub(replacer, text)


def _compute_novelty(text):
    return len(_extract_words(text) - known_words)


def _rebuild_novelty_cache():
    candidates = []
    for s in _sentences:
        if s["index"] in _dispatched_indices:
            continue
        n = _compute_novelty(s["text"])
        candidates.append((s["index"], n))
    candidates.sort(key=lambda x: -x[1])
    return candidates


def _sync_dispatched():
    if not project_id:
        return
    try:
        resp = requests.get(
            f"{LABEL_STUDIO_URL}/api/projects/{project_id}/tasks",
            params={"page_size": 100000},
            timeout=10,
        )
        if resp.status_code != 200:
            return
        for task in resp.json().get("tasks", []):
            td = task.get("data", {})
            fn = td.get("file_name", "")
            pn = td.get("page_nr")
            si = td.get("sentence_index")
            for s in _sentences:
                if s["file_name"] == fn and s["page_nr"] == pn and s["sentence_index"] == si:
                    _dispatched_indices.add(s["index"])
                    break
    except requests.RequestException:
        pass


def _dispatch_batch():
    if not project_id:
        return
    candidates = _rebuild_novelty_cache()
    if not candidates:
        return
    batch = candidates[:BATCH_SIZE]
    ls_tasks = []
    for idx, _ in batch:
        s = _sentences[idx]
        ls_tasks.append({
            'data': {
                'original': _tags_to_html(s["text"]),
                'raw_text': s["text"],
                'file_name': s["file_name"],
                'page_nr': s["page_nr"],
                'sentence_index': s["sentence_index"],
                'total_sentences': s["total"],
                'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
            }
        })
        _dispatched_indices.add(idx)
    try:
        resp = requests.post(
            f"{LABEL_STUDIO_URL}/api/projects/{project_id}/tasks/import/",
            json=ls_tasks,
            timeout=30,
        )
        print(f"Dispatched {len(ls_tasks)} tasks (status {resp.status_code})")
    except requests.RequestException as e:
        print(f"Failed to dispatch batch: {e}")


def _push_predictions_after_retrain():
    if not project_id:
        return
    ls_url = f"{LABEL_STUDIO_URL}/api/projects/{project_id}/tasks"
    try:
        resp = requests.get(ls_url, params={"page_size": 100000}, timeout=10)
        if resp.status_code != 200:
            return
        tasks = resp.json().get("tasks", [])
    except requests.RequestException:
        return

    for task in tasks:
        tid = task["id"]
        if tid in annotated_ids:
            continue
        raw = task.get("data", {}).get("raw_text", "")
        if not raw:
            continue
        score = _compute_score(raw)
        payload = {
            "result": [
                {
                    "from_name": "status",
                    "to_name": "original",
                    "type": "choices",
                    "value": {"choices": ["Accepted"]}
                }
            ],
            "score": score,
            "model_version": "ranker_v1"
        }
        try:
            requests.put(
                f"{LABEL_STUDIO_URL}/api/projects/{project_id}/tasks/{tid}/predictions/",
                json=payload,
                timeout=5
            )
        except requests.RequestException:
            pass


# ---------- endpoints ----------

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "UP"})


@app.route('/setup', methods=['POST'])
def setup():
    global project_id
    data = request.get_json(force=True)
    proj = data.get("project", "")
    if proj and "." in str(proj):
        project_id = str(proj).split(".")[0]
    _sync_dispatched()
    _dispatch_batch()
    return jsonify({"model_version": "ranker_v1"})


@app.route('/predict', methods=['POST'])
def predict():
    global project_id, cached_tasks
    data = request.get_json(force=True)

    if "project" in data:
        project_id = data["project"]

    tasks = data.get("tasks", [])
    results = []

    for task in tasks:
        tid = task.get("id")
        task_data = task.get("data", {})
        raw = task_data.get("raw_text", "")

        cached_tasks[tid] = {
            "raw_text": raw,
            "file_name": task_data.get("file_name", ""),
            "page_nr": task_data.get("page_nr"),
            "sentence_index": task_data.get("sentence_index"),
        }

        if tid in annotated_ids:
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
            score = _compute_score(raw)
            results.append({
                "task": tid,
                "score": score,
                "result": [],
                "model_version": "ranker_v1"
            })

    return jsonify({"results": results})


@app.route('/webhook', methods=['POST'])
def webhook():
    global project_id, known_words, tagged_data
    data = request.get_json(force=True)

    project_info = data.get("project", {})
    if isinstance(project_info, dict) and project_info.get("id"):
        project_id = project_info["id"]
    elif isinstance(project_info, str) and "." in project_info:
        project_id = project_info.split(".")[0]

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
            annotated_ids.add(tid)

        if status_choice == "Rejected":
            tagged_data.append({
                "before": cached_tasks.get(tid, {}).get("raw_text", ""),
                "tagged": None,
                "rejected": True,
                "author": "server",
            })
            _save_manual_tagged(MANUAL_TAGGED_PATH, tagged_data)

        elif curated_text:
            tagged_data.append({
                "before": cached_tasks.get(tid, {}).get("raw_text", ""),
                "tagged": curated_text,
                "rejected": False,
                "author": "server",
            })
            _save_manual_tagged(MANUAL_TAGGED_PATH, tagged_data)
            known_words.update(_extract_words(curated_text))
            ranker.add_tagged(curated_text)

            if len(tagged_data) % BATCH_SIZE == 0:
                _dispatch_batch()

    elif action == "ANNOTATION_DELETED":
        task = data.get("task", {})
        tid = task.get("id")
        if tid is not None:
            annotated_ids.discard(tid)

    return jsonify({"result": "ok", "status": "ok"}), 201


@app.route('/rebuild', methods=['POST'])
def rebuild():
    ranker._train_models()
    _push_predictions_after_retrain()
    return jsonify({"ok": True, "message": "Models retrained and predictions updated."})


# ---------- startup ----------

def startup():
    global ranker, known_words, tagged_data, _sentences

    print(f"Loading corpus from {CORPUS_PATH}...")
    ranker = SentenceRanker(CORPUS_PATH, limit_first_file=False, retrain_every=BATCH_SIZE)

    for s in ranker._sentences:
        _sentences.append({
            "index": s["index"],
            "text": s["text"],
            "file_name": s["file"],
            "page_nr": s["page_number"] - 1,
            "sentence_index": s["sentence_index"],
            "total": s["page_total"],
        })

    print(f"Total sentences: {len(_sentences)}")
    print(f"Loading manual tagged data from {MANUAL_TAGGED_PATH}...")
    tagged_data, known_words, old_texts = _load_manual_tagged(MANUAL_TAGGED_PATH)
    if old_texts:
        print(f"Restoring {len(old_texts)} previously tagged texts...")
        ranker.restore(old_texts)

    print(f"Known words: {len(known_words)}")
    print(f"Server ready on port {RANKER_PORT}.")


if __name__ == '__main__':
    startup()
    app.run(host='0.0.0.0', port=RANKER_PORT, debug=False)
