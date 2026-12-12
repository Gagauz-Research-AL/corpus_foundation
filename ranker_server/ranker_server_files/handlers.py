import logging
import threading
from datetime import datetime

from flask import Response, jsonify, request

from ranker_server_files.background import start_background_rebuild, train_project_models
from ranker_server_files.config import DEBUG_WORD_PERPLEXITY, DEFAULT_BATCH_SIZE
from ranker_server_files.dispatch import (
    build_ls_tasks,
    dispatch_batch,
    get_next_batch,
    mark_batch_fail,
    mark_batch_success,
)
from ranker_server_files.ls_client import label_studio
from ranker_server_files.manual_corpus import (
    EXPORT_BUNDLE_NAME,
    InvalidManualCorpusRecord,
)
from ranker_server_files.project import project_registry
from ranker_server_files.tag_candidates import deromanise
from ranker_server_files.nlp.scorer import tokenize, tokenize_morph
from ranker_server_files.nlp.utils import (
    MORFESSOR_NUMBER_PLACEHOLDER,
    SPM_NUMBER_PLACEHOLDER,
    normalize_lm_text,
    strip_outer_punctuation,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


def build_source(task_data):
    return {
        "file_name": task_data.get("file_name", ""),
        "relative_path": task_data.get("relative_path", ""),
        "page_nr": task_data.get("page_nr"),
        "sentence_index": task_data.get("sentence_index"),
        "total_sentences": task_data.get("total_sentences"),
    }


def _full_span_turkism_tag(text):
    return {
        "left_pos": 0,
        "right_pos": len(text),
        "type": "turkism",
        "source_word": text,
    }


def _turkism_tags(task, annotation, raw_text):
    data = task.get("data") or {}
    tags = data.get("tags")
    if not isinstance(tags, list) or not tags:
        annotation_tags = annotation.get("tags")
        if isinstance(annotation_tags, list) and annotation_tags:
            tags = annotation_tags
    tags = list(tags) if isinstance(tags, list) else []
    has_turkism = any(
        isinstance(tag, dict)
        and str(tag.get("type", "")).strip().lower() == "turkism"
        for tag in tags
    )
    if not has_turkism:
        tags.append(_full_span_turkism_tag(raw_text))
    return tags


def _annotation_author(annotation):
    if not isinstance(annotation, dict):
        return None
    author = annotation.get("author")
    if not isinstance(author, dict):
        return None
    author_id = str(author.get("author_id") or "").strip()
    author_username = str(author.get("author_username") or "").strip()
    if not author_id or not author_username:
        return None
    return {
        "author_id": author_id,
        "author_username": author_username,
    }


def _persist_manual_entry(project, entry):
    """Upsert one reviewed record or return an HTTP error response."""
    try:
        project.manual_corpus.upsert(entry)
    except InvalidManualCorpusRecord as error:
        logger.error("[%s] Invalid manual corpus record: %s", project.name, error)
        return jsonify({"result": "error", "message": str(error)}), 400
    except Exception as error:
        logger.exception("[%s] Could not persist manual corpus record", project.name)
        return jsonify({"result": "error", "message": str(error)}), 500
    return None


_VALIDATED_NAME_TAG_TYPES = frozenset({
    "proper-name", "proper-name-validated",
    "proper-term", "proper-term-validated",
})


def _validated_name_candidates(text, tags):
    names = set()
    for tag in tags:
        if not isinstance(tag, dict):
            continue
        tag_type = tag.get("type")
        tag_type = (
            tag_type.strip().lower() if isinstance(tag_type, str) else ""
        )
        if tag_type not in _VALIDATED_NAME_TAG_TYPES:
            continue
        left_pos = tag.get("left_pos")
        right_pos = tag.get("right_pos")
        if (
            isinstance(left_pos, bool) or not isinstance(left_pos, int)
            or isinstance(right_pos, bool) or not isinstance(right_pos, int)
            or left_pos < 0 or right_pos <= left_pos
            or right_pos > len(text)
        ):
            continue
        name = text[left_pos:right_pos]
        if not name:
            continue
        if "-" in name or deromanise(name) != name:
            names.add(name)
    return names


def _refresh_validated_proper_names(project):
    bank = getattr(project, "validated_proper_names_bank", None)
    if bank is None:
        return
    project.validated_proper_names = bank.load_names()


def _learn_validated_proper_names(project, text, tags, source, author):
    bank = getattr(project, "validated_proper_names_bank", None)
    if bank is None:
        return
    names = _validated_name_candidates(text, tags)
    try:
        bank.replace_for_identity(source, names, author)
        _refresh_validated_proper_names(project)
    except Exception:
        logger.exception(
            "[%s] Could not update validated proper names", project.name,
        )


def _delete_validated_proper_names(project, source):
    bank = getattr(project, "validated_proper_names_bank", None)
    if bank is None:
        return
    try:
        bank.delete_for_identity(source)
        _refresh_validated_proper_names(project)
    except Exception:
        logger.exception(
            "[%s] Could not delete validated proper names", project.name,
        )


def _maybe_retrain_after_manual_change(project):
    batch_size = project.config.get("batch_size", DEFAULT_BATCH_SIZE)
    should_retrain = len(project.tagged_data) % batch_size == 0
    if not should_retrain and getattr(project, "model_phase", "bootstrap") == "bootstrap":
        all_reviewed = getattr(project, "all_import_reviewed", None)
        if all_reviewed is not None:
            should_retrain = bool(all_reviewed())
    if should_retrain:
        dispatch_batch(project)
        start_background_rebuild(project)


def _run_async_dispatch(project):
    try:
        _maybe_retrain_after_manual_change(project)
    except Exception:
        logger.exception("[%s] Async dispatch worker failed", project.name)


def schedule_async_dispatch(project):
    try:
        thread = threading.Thread(
            target=_run_async_dispatch,
            args=(project,),
            daemon=True,
            name=f"webhook-dispatch-{project.name}",
        )
        thread.start()
    except Exception:
        logger.exception("[%s] Could not start async dispatch worker", project.name)


def _schedule_async_dispatch_safely(project):
    try:
        schedule_async_dispatch(project)
    except Exception:
        logger.exception("[%s] Could not schedule async dispatch", project.name)


def _configure_project(project_name, project, data, dispatch):
    """Apply the setup initialization used by /setup and /push."""
    ls_id = label_studio.extract_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        if not project.config.get("created_at"):
            project.config["created_at"] = datetime.utcnow().isoformat()
        project_registry._save_config(project)
        logger.info(f"[{project_name}] LS project ID extracted: {ls_id}")
    else:
        logger.info(f"[{project_name}] WARNING: could not extract LS project ID from request body")

    if dispatch:
        dispatch_batch(project)
    return ls_id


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
    _configure_project(project_name, project, data, dispatch=True)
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
    action = data.get("action", "")

    if action in ("ANNOTATION_CREATED", "ANNOTATION_UPDATED"):
        annotation = data.get("annotation", {})
        if annotation.get("was_cancelled"):
            return jsonify({"result": "ok", "status": "ok"}), 201

        author = _annotation_author(annotation)
        if author is None:
            return jsonify({
                "result": "error",
                "message": (
                    "annotation.author with author_id and author_username "
                    "is required"
                ),
            }), 400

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

        raw_text = task.get("data", {}).get("raw_text", "")
        source = build_source(task.get("data", {}))
        status_kind = (
            status_choice.strip().lower()
            if isinstance(status_choice, str) else ""
        )

        if status_kind in ("rejected", "turkism"):
            entry = {
                "original": raw_text,
                "corrected": None,
                "rejected": True,
                "author": author,
                "source": source,
            }
            if status_kind == "turkism":
                entry["tags"] = _turkism_tags(task, annotation, raw_text)
            error = _persist_manual_entry(project, entry)
            if error is not None:
                return error
            _delete_validated_proper_names(project, source)
            if tid is not None:
                project.annotated_ids.add(tid)
            _schedule_async_dispatch_safely(project)

        elif curated_text:
            tags = task.get("data", {}).get("tags") or annotation.get("tags") or []
            entry = {
                "original": raw_text,
                "corrected": curated_text,
                "rejected": False,
                "author": author,
                "source": source,
                "tags": tags,
            }
            error = _persist_manual_entry(project, entry)
            if error is not None:
                return error
            _learn_validated_proper_names(
                project, curated_text, tags, source, author,
            )
            if tid is not None:
                project.annotated_ids.add(tid)
            _schedule_async_dispatch_safely(project)

        else:
            logger.error(
                "[%s] Annotation is neither rejected nor has curated text",
                project_name,
            )
            return jsonify({
                "result": "error",
                "message": "approval requires non-empty curated text",
            }), 400

    elif action == "START_TRAINING":
        logger.info(f"[{project_name}] START_TRAINING received")
        revision_before = project.dataset_revision
        train_project_models(project)
        project.mark_dataset_trained(revision_before)
        logger.info(f"[{project_name}] START_TRAINING completed")

    elif action == "ANNOTATION_DELETED":
        task = data.get("task", {})
        tid = task.get("id")
        source = build_source(task.get("data", {}))
        _delete_validated_proper_names(project, source)
        if tid is not None:
            project.annotated_ids.discard(tid)

    return jsonify({"result": "ok", "status": "ok"}), 201


def handle_push(project_name):
    project = project_registry.load_or_create(project_name)
    logger.info(f"[{project_name}] /push called")

    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        try:
            data = request.get_json(force=True) or {}
        except Exception:
            data = {}
        ls_id = _configure_project(project_name, project, data, dispatch=False)

    if not ls_id:
        return jsonify({"result": "error", "message": "No LS project ID configured"}), 400

    batch_size = project.config.get("batch_size", DEFAULT_BATCH_SIZE)
    batch = get_next_batch(project, batch_size)
    if not batch:
        return jsonify({"result": "ok", "message": "No undispatched sentences remaining"})

    tx_id = batch[0].get("tx_id")
    ls_tasks = build_ls_tasks(project, batch)
    indices = [entry["idx"] for entry in batch]
    first_index = indices[0]
    raw_text = ls_tasks[0]["data"]["raw_text"]

    try:
        label_studio.instance().projects.import_tasks(id=int(ls_id), request=ls_tasks)
        mark_batch_success(project, tx_id)
        project._dispatched_indices.update(indices)
        logger.info(
            f"[{project_name}] /push dispatched {len(indices)} sentences: {indices}",
        )
    except Exception as error:
        mark_batch_fail(project, tx_id, error)
        logger.info(f"[{project_name}] /push failed: {error}")
        return jsonify({"result": "error", "message": str(error)}), 500

    count = len(indices)
    return jsonify({
        "result": "ok",
        "message": f"Pushed {count} sentence{'s' if count != 1 else ''}",
        "count": count,
        "indices": indices,
        "index": first_index,
        "raw_text": raw_text[:120],
    })


def handle_export(project_id):
    project = project_registry.find_by_ls_project_id(project_id)
    if project is None:
        return jsonify({
            "result": "error",
            "message": f"unknown project ID: {project_id}",
        }), 404
    try:
        _, payload, entries = project.manual_corpus.export_bundle_with_entries()
    except Exception as error:
        logger.exception("[%s] Manual corpus export failed", project.name)
        return jsonify({"result": "error", "message": str(error)}), 500
    return Response(
        payload,
        status=200,
        content_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{EXPORT_BUNDLE_NAME}"'
            ),
            "X-Export-Count": str(len(entries)),
        },
    )


def _word_perplexities(text, ranker):
    """Compute per-word perplexities using the ranker's trained models."""
    state_fn = getattr(ranker, "get_scoring_state", None)
    if state_fn is not None:
        state = state_fn()
    else:
        state = {
            "tokenizer": getattr(ranker, "_tokenizer", "morph"),
            "klm": getattr(ranker, "_klm", None),
            "sp": getattr(ranker, "_sp", None),
            "klm_morph": getattr(ranker, "_klm_morph", None),
            "morfessor": getattr(ranker, "_morfessor", None),
        }
    mode = "spm" if state.get("tokenizer", "morph") == "spm" else "morph"
    if mode == "spm":
        klm = state.get("klm")
        model = state.get("sp")
    else:
        klm = state.get("klm_morph")
        model = state.get("morfessor")

    entries = []
    for raw_word in text.split():
        word = strip_outer_punctuation(raw_word)
        if not word:
            continue
        tokenized = None
        if model is not None:
            if mode == "morph":
                normalized = normalize_lm_text(word, MORFESSOR_NUMBER_PLACEHOLDER)
                tokenized = tokenize_morph(normalized, model)
            else:
                normalized = normalize_lm_text(word, SPM_NUMBER_PLACEHOLDER)
                tokenized = tokenize(normalized, model)
        perplexity = None
        if klm is not None and tokenized:
            try:
                perplexity = klm.perplexity(tokenized)
            except Exception:
                perplexity = None
        entries.append({
            "word": word,
            "perplexity": perplexity,
            "tokenized": tokenized,
        })
    return entries


def format_word_perplexities(entries):
    """Return a compact word=perplexity map."""
    parts = []
    for entry in entries:
        word = str(entry.get("word", ""))
        perplexity = entry.get("perplexity")
        score = f"{perplexity:.2f}" if isinstance(perplexity, (int, float)) else "?"
        parts.append(f"{word}={score}")
    return ", ".join(parts)


def handle_predict(project_name):
    project = project_registry.load_or_create(project_name)
    results = []
    for task in request.get_json(force=True).get("tasks", []):
        raw_text = task.get("data", {}).get("raw_text", "")
        details_fn = getattr(project.ranker, "score_sentence_details", None)
        if details_fn is not None:
            details = details_fn(raw_text, project.known_words)
            score = details["score"]
            perplexity = details.get("sentence_perplexity")
            perplexity_text = (
                f"{perplexity:.4f}"
                if isinstance(perplexity, (int, float)) else "None"
            )
            logger.info(
                "[%s] predict diagnostics: score=%.6f mode=%s phase=%s "
                "known_words=%s unique_words=%s novelty=%s novelty_ratio=%.4f "
                "sentence_perplexity=%s",
                project_name, score, details["mode"],
                getattr(project, "model_phase", "unknown"),
                len(project.known_words), details["unique_words"],
                details["novelty"], details["novelty_ratio"], perplexity_text,
            )
        else:
            score = project.ranker.score_sentence(raw_text, project.known_words)
        if DEBUG_WORD_PERPLEXITY:
            logger.info(
                "[%s] predict sentence: %s score: %s",
                project_name, raw_text[:20], score,
            )
            entries = _word_perplexities(raw_text, project.ranker)
            logger.info(
                "[%s] word perplexity: %s",
                project_name,
                format_word_perplexities(entries),
            )
        results.append({
            "result": [{
                "from_name": "status", "to_name": "original",
                "type": "choices", "value": {"choices": ["Accepted"]},
            }],
            "score": score,
            "model_version": "ranker_v1",
        })
    return jsonify({"results": results})
