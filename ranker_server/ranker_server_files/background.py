import json
import logging
import os
import threading
import time
from datetime import datetime


logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


def start_background_rebuild(project):
    if project._rebuilding:
        logger.info("[%s] Training already running; not starting another", project.name)
        return
    logger.info("[%s] Scheduling background training", project.name)
    project._rebuilding = True
    t = threading.Thread(target=background_rebuild, args=(project,), daemon=True)
    t.start()


def train_project_models(project):
    """Train models for the project's current phase."""
    project.validate_approved_entries()
    approved = project.approved_texts()
    phase = project.model_phase
    import_count = len(getattr(project, "_sentences", []) or [])
    all_reviewed = project.all_import_reviewed()
    logger.info(
        "[%s] Training decision: phase=%s, imports=%s, approved=%s, all_import_reviewed=%s",
        project.name, phase, import_count, len(approved), all_reviewed,
    )

    tokenizer_texts = project.tokenizer_texts()

    final_ready = phase == "bootstrap" and all_reviewed
    if final_ready and approved:
        started = time.time()
        logger.info(
            "[%s] Final approved-only training starting: %s tokenizer sentences, "
            "%s approved LM sentences",
            project.name, len(tokenizer_texts), len(approved),
        )
        project.ranker._train_approved_only(tokenizer_texts, approved)
        project.set_model_phase("approved_only")
        logger.info(
            "[%s] Final approved-only training completed on %s tokenizer sentences and "
            "%s approved LM sentences in %.2fs",
            project.name, len(tokenizer_texts), len(approved),
            time.time() - started,
        )
        return

    if phase == "approved_only":
        if not tokenizer_texts and not approved:
            project.ranker._clear_selected_models()
            logger.info(
                "[%s] Approved-only phase has no tokenizer or approved sentences; "
                "cleared trained models", project.name,
            )
            return
        started = time.time()
        logger.info(
            "[%s] Approved-only training starting: %s tokenizer sentences, "
            "%s approved LM sentences",
            project.name, len(tokenizer_texts), len(approved),
        )
        project.ranker._train_approved_only(tokenizer_texts, approved)
        logger.info(
            "[%s] Approved-only training completed on %s tokenizer sentences and "
            "%s approved LM sentences in %.2fs",
            project.name, len(tokenizer_texts), len(approved),
            time.time() - started,
        )
        return

    if not tokenizer_texts:
        project.ranker._clear_selected_models()
        logger.info(
            "[%s] No tokenizer sentences; cleared trained models", project.name,
        )
        return

    started = time.time()
    logger.info(
        "[%s] Bootstrap training starting: %s tokenizer sentences, "
        "%s approved LM sentences",
        project.name, len(tokenizer_texts), len(approved),
    )
    project.ranker._train_bootstrap(tokenizer_texts, approved)
    logger.info(
        "[%s] Bootstrap training completed on %s tokenizer sentences and "
        "%s approved LM sentences in %.2fs",
        project.name, len(tokenizer_texts), len(approved), time.time() - started,
    )


def background_rebuild(project):
    revision_before = project.dataset_revision
    logger.info(
        "[%s] Background training started at dataset revision %s",
        project.name, revision_before,
    )
    try:
        train_project_models(project)
        project.mark_dataset_trained(revision_before)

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
                logger.warning(
                    "[%s] scoring crashed idx=%s: %s", project.name, s["index"], e,
                )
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
        save_crashing(project, new_crashing)
        score_time = time.time() - t1

        logger.info(
            "[%s] Scored %s sentences in %.2fs (%.0f sentences/s), %s crashed",
            project.name, len(new_scores), score_time,
            len(new_scores) / max(score_time, 0.001), len(new_crashing),
        )
    except Exception:
        logger.exception("[%s] Background training failed", project.name)
    finally:
        project._rebuilding = False
        if project.dataset_revision > revision_before:
            logger.info(
                "[%s] Dataset changed during training; scheduling another run",
                project.name,
            )
            start_background_rebuild(project)


def load_crashing(project):
    if not os.path.exists(project.crashing_path):
        return []
    with open(project.crashing_path, "r") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_crashing(project, entries):
    with open(project.crashing_path, "w") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
