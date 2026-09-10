import logging
import os
from datetime import datetime

from flask import request, jsonify
from label_studio_sdk import LabelStudio

from ranker_server_files.services_logic_impl import (
    project_registry, _get_next_batch, _start_background_rebuild,
    _strip_tags, _extract_words, DEFAULT_BATCH_SIZE, RANKER_PROJECTS_DIR,
)


LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


class LabelStudioClient:
    _instance = None
    _user_cache = {}

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = LabelStudio(
                base_url=LABEL_STUDIO_URL,
                api_key=LABEL_STUDIO_API_KEY,
            )
        return cls._instance

    def resolve_user(self, user_id):
        if user_id in self._user_cache:
            return self._user_cache[user_id]
        user = self.instance().users.get(id=user_id)
        name = (
            user.username
            or f"{user.first_name} {user.last_name}".strip()
            or user.email
            or str(user_id)
        )
        self._user_cache[user_id] = name
        return name

    @staticmethod
    def extract_project_id(data):
        proj = data.get("project", {})
        if isinstance(proj, dict):
            return proj.get("id")
        if isinstance(proj, (str, int)):
            proj_str = str(proj)
            if "." in proj_str:
                return proj_str.split(".")[0]
            return proj_str
        return None


label_studio = LabelStudioClient()


def _sync_dispatched(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        logger.info(f"[{project.name}] sync: no LS project ID, skipping")
        return
    project._dispatched_indices.clear()
    try:
        logger.info(f"[{project.name}] sync: fetching tasks for LS project {ls_id}")
        tasks_data = list(label_studio.instance().tasks.list(project=int(ls_id)))
        logger.info(f"[{project.name}] sync: {len(tasks_data)} existing tasks in LS")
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
        logger.info(f"[{project.name}] sync: matched {new_matched} new tasks (total dispatched: {len(project._dispatched_indices)})")
    except Exception as e:
        logger.info(f"[{project.name}] sync: request failed: {e}")


def _build_ls_tasks(project, batch):
    ls_tasks = []
    for entry in batch:
        s = project._sentences[entry["idx"]]
        raw_text = _strip_tags(s["text"])
        ls_tasks.append({
            'data': {
                'original': raw_text,
                'raw_text': raw_text,
                'file_name': s["file_name"],
                'page_nr': s["page_nr"],
                'sentence_index': s["sentence_index"],
                'total_sentences': s["total"],
                'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
            },
            'predictions': [{
                'result': [{'from_name': 'status', 'to_name': 'original', 'type': 'choices', 'value': {'choices': ['Accepted']}}],
                'score': entry["score"],
                'model_version': 'ranker_v1',
            }],
        })
    return ls_tasks


def _dispatch_batch(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        logger.info(f"[{project.name}] dispatch: no LS project ID, skipping")
        return
    batch_size = max(1, project.config.get("batch_size", DEFAULT_BATCH_SIZE))
    batch = _get_next_batch(project, batch_size)
    logger.info(f"[{project.name}] dispatch: {len(batch)} candidates, batch_size={batch_size}")
    if not batch:
        logger.info(f"[{project.name}] dispatch: no candidates (total sentences: {len(project._sentences)})")
        return
    ls_tasks = _build_ls_tasks(project, batch)
    try:
        logger.info(f"[{project.name}] dispatch: importing {len(ls_tasks)} tasks to LS project {ls_id}")
        label_studio.instance().projects.import_tasks(id=int(ls_id), request=ls_tasks)
        for entry in batch:
            project._dispatched_indices.add(entry["idx"])
        logger.info(f"[{project.name}] Dispatched {len(ls_tasks)} tasks")
    except Exception as e:
        logger.info(f"[{project.name}] Failed to dispatch batch: {e}")


def handle_setup(project_name):
    project = project_registry.load_or_create(project_name)
    logger.info(f"[{project_name}] Setup: {len(project._sentences)} sentences, LS project ID: {project.config.get('ls_project_id')}")

    batch_size_arg = request.args.get("batch_size")
    if batch_size_arg is not None:
        try:
            batch_size_arg = int(batch_size_arg)
        except (ValueError, TypeError):
            logger.info(f"[{project_name}] Invalid batch_size value: {batch_size_arg}, ignoring")
            batch_size_arg = None
    if batch_size_arg is not None:
        project.config["batch_size"] = batch_size_arg
        project_registry._save_config(project)
        logger.info(f"[{project_name}] Batch size set to {batch_size_arg}")
        return jsonify({"ok": True})

    data = request.get_json(force=True)
    ls_id = label_studio.extract_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        if not project.config.get("created_at"):
            project.config["created_at"] = datetime.utcnow().isoformat()
        project_registry._save_config(project)
        logger.info(f"[{project_name}] LS project ID extracted: {ls_id}")
    else:
        logger.info(f"[{project_name}] WARNING: could not extract LS project ID from request body")

    _sync_dispatched(project)
    if len(project._dispatched_indices) == 0:
        _dispatch_batch(project)
    return jsonify({"model_version": "ranker_v1"})


def handle_webhook(project_name):
    project = project_registry.load_or_create(project_name)
    data = request.get_json(force=True)

    project_info = data.get("project", {})
    if isinstance(project_info, dict) and project_info.get("id"):
        project.config["ls_project_id"] = project_info["id"]
    elif isinstance(project_info, str) and "." in project_info:
        project.config["ls_project_id"] = project_info.split(".")[0]
    project_registry._save_config(project)

    annotation = data.get("annotation", {})
    completed_by = annotation.get("completed_by")
    author = "unknown"
    if completed_by:
        if completed_by not in label_studio._user_cache:
            user = label_studio.instance().users.get(id=completed_by)
            label_studio._user_cache[completed_by] = (
                user.username
                or f"{user.first_name} {user.last_name}".strip()
                or user.email
                or str(completed_by)
            )
        author = label_studio._user_cache[completed_by]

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

        raw_text = task.get("data", {}).get("raw_text", "")

        if status_choice == "Rejected":
            project.tagged_data.append({
                "before": raw_text,
                "tagged": None,
                "rejected": True,
                "author": author,
            })
            project_registry._save_manual_tagged(project)

        elif curated_text:
            project.tagged_data.append({
                "before": raw_text,
                "tagged": curated_text,
                "rejected": False,
                "author": author,
            })
            project_registry._save_manual_tagged(project)
            project.known_words.update(_extract_words(curated_text))
            project.ranker._tagged_texts.append(_strip_tags(curated_text))

            if len(project.tagged_data) % project.config.get("batch_size", DEFAULT_BATCH_SIZE) == 0:
                _sync_dispatched(project)
                _dispatch_batch(project)
                _start_background_rebuild(project)

    elif action == "START_TRAINING":
        logger.info(f"[{project_name}] START_TRAINING received")
        project.ranker._tagged_texts = [
            _strip_tags(e["tagged"]) for e in project.tagged_data if e.get("tagged")
        ]
        project.ranker._train_models()
        logger.info(f"[{project_name}] Retrained on {len(project.ranker._tagged_texts)} texts")

    elif action == "ANNOTATION_DELETED":
        task = data.get("task", {})
        tid = task.get("id")
        if tid is not None:
            project.annotated_ids.discard(tid)

    return jsonify({"result": "ok", "status": "ok"}), 201


def handle_push(project_name):
    project = project_registry.load_or_create(project_name)
    logger.info(f"[{project_name}] /push called")

    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        return jsonify({"result": "error", "message": "No LS project ID configured"}), 400

    _sync_dispatched(project)
    batch = _get_next_batch(project, 1)
    if not batch:
        return jsonify({"result": "ok", "message": "No undispatched sentences remaining"})

    entry = batch[0]
    sentence = project._sentences[entry["idx"]]
    raw_text = _strip_tags(sentence["text"])
    task_data = {
        'data': {
            'original': raw_text,
            'raw_text': raw_text,
            'file_name': sentence["file_name"],
            'page_nr': sentence["page_nr"],
            'sentence_index': sentence["sentence_index"],
            'total_sentences': sentence["total"],
            'file_line': f'{sentence["file_name"]} | page {sentence["page_nr"] + 1}',
            'page_line': f'sentence {sentence["sentence_index"]}/{sentence["total"]} ({(sentence["sentence_index"] / sentence["total"]) * 100:.0f}%)',
        },
        'predictions': [{
            'result': [{'from_name': 'status', 'to_name': 'original', 'type': 'choices', 'value': {'choices': ['Accepted']}}],
            'score': entry["score"],
            'model_version': 'ranker_v1',
        }],
    }

    try:
        label_studio.instance().projects.import_tasks(id=int(ls_id), request=[task_data])
        project._dispatched_indices.add(entry["idx"])
        logger.info(f"[{project_name}] /push dispatched sentence {entry['idx']}")
    except Exception as error:
        logger.info(f"[{project_name}] /push failed: {error}")
        return jsonify({"result": "error", "message": str(error)}), 500

    return jsonify({
        "result": "ok",
        "message": "Pushed 1 sentence",
        "index": entry["idx"],
        "raw_text": raw_text[:120],
    })


def handle_predict(project_name):
    project = project_registry.load_or_create(project_name)
    results = []
    for task in request.get_json(force=True).get("tasks", []):
        raw_text = task.get("data", {}).get("raw_text", "")
        score = project.ranker.score_sentence(raw_text, project.known_words)
        results.append({
            "result": [{
                "from_name": "status", "to_name": "original",
                "type": "choices", "value": {"choices": ["Accepted"]},
            }],
            "score": score,
            "model_version": "ranker_v1",
        })
    return jsonify({"results": results})
