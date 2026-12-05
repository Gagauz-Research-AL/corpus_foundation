import logging
import re
import threading

from tagger_files.scorer import novelty_fallback_score
from tagger_files.utils import (
    ATOMIC_LM_TOKENS,
    _looks_like_url_or_code,
    _split_outer_punctuation,
    extract_words,
    is_numeric_token,
    strip_tags,
)

from ranker_server_files.config import DEFAULT_BATCH_SIZE
from ranker_server_files.dispatch_tx import FAIL, IN_PROGRESS, SourceIdentity
from ranker_server_files.ls_client import label_studio
from ranker_server_files.tag_candidates import (
    add_source_words,
    auto_tag_types_for_kinds,
    dehyphenate,
    deromanise,
    enrich_tags,
    group_action_tags,
    validate_task_data,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


RETRY_INTERVAL_SECONDS = 5
_GLOBAL_CLAIM_LOCK = threading.RLock()


def _manager(project):
    return getattr(project, "dispatch_tx_manager", None)


def _claim_lock(project):
    return getattr(project, "_dispatch_lock", None) or _GLOBAL_CLAIM_LOCK


def _worker_lock(project):
    lock = getattr(project, "_dispatch_worker_lock", None)
    if lock is None:
        lock = threading.Lock()
        try:
            project._dispatch_worker_lock = lock
        except Exception:
            pass
    return lock


def _pending_indices(project):
    pending = getattr(project, "pending_indices", None)
    if pending is not None:
        if callable(pending):
            pending = pending()
        return set(pending)
    dispatched = set(getattr(project, "_dispatched_indices", set()))
    return {
        sentence["index"]
        for sentence in getattr(project, "_sentences", [])
        if sentence["index"] not in dispatched
    }


def _mark_dispatched(project, indices):
    indices = set(indices)
    mark = getattr(project, "mark_dispatched", None)
    if mark is not None:
        mark(indices)
        return
    dispatched = getattr(project, "_dispatched_indices", None)
    if dispatched is None:
        dispatched = set()
        try:
            project._dispatched_indices = dispatched
        except Exception:
            return
    dispatched.update(indices)


def _sentence_identity(project, index):
    return SourceIdentity.from_sentence(project._sentences[index])


def _claim_batch(project, batch):
    manager = _manager(project)
    indices = [entry["idx"] for entry in batch]
    if manager is None:
        _mark_dispatched(project, indices)
        return batch
    identities = [
        _sentence_identity(project, entry["idx"])
        for entry in batch
    ]
    transaction = manager.claim(identities)
    for entry in batch:
        entry["tx_id"] = transaction.tx_id
    _mark_dispatched(project, indices)
    return batch


def _select_batch(project, batch_size, pending):
    batch = []
    selected = set()
    cached = list(getattr(project, "_cached_scores", []) or [])
    for entry in cached:
        idx = entry.get("idx")
        if idx not in pending or idx in selected:
            continue
        batch.append({"idx": idx, "score": entry.get("score", 0.0)})
        selected.add(idx)
        if len(batch) >= batch_size:
            return batch

    known_words = getattr(project, "known_words", set()) or set()
    candidates = []
    for sentence in getattr(project, "_sentences", []):
        idx = sentence["index"]
        if idx not in pending or idx in selected:
            continue
        words = extract_words(strip_tags(sentence.get("text", "")))
        novelty = len(words - known_words)
        candidates.append({
            "idx": idx,
            "score": novelty_fallback_score(novelty),
        })
    candidates.sort(key=lambda entry: (-entry["score"], entry["idx"]))
    batch.extend(candidates[:max(0, batch_size - len(batch))])
    return batch


def _drop_cached(project, indices):
    if not indices:
        return
    cached = getattr(project, "_cached_scores", None)
    if cached is None:
        return
    project._cached_scores = [
        entry for entry in cached
        if entry.get("idx") not in indices
    ]


def get_next_batch(project, batch_size):
    if batch_size <= 0:
        return []
    lock = _claim_lock(project)
    for _ in range(3):
        with lock:
            pending = _pending_indices(project)
            batch = _select_batch(project, batch_size, pending)
            if not batch:
                return []
            try:
                claimed = _claim_batch(project, batch)
            except Exception as error:
                logger.warning(
                    "[%s] dispatch claim failed: %s", project.name, error,
                )
                refresh = getattr(project, "refresh_dispatched_indices", None)
                if refresh is not None:
                    refresh()
                if _manager(project) is None:
                    raise
                continue
            _drop_cached(project, {entry["idx"] for entry in claimed})
            return claimed
    return []


_VALIDATABLE_INFO_TAG_TYPES = frozenset({"proper-name", "proper-term"})


def _validated_proper_name_tags(project, text, tags):
    validated = getattr(project, "validated_proper_names", None)
    if not validated:
        return tags

    prepared = []
    for tag in tags:
        tag_type = tag.get("type")
        tag_type = tag_type.strip().lower() if isinstance(tag_type, str) else ""
        if tag_type not in _VALIDATABLE_INFO_TAG_TYPES:
            prepared.append(tag)
            continue
        span = text[tag["left_pos"]:tag["right_pos"]]
        if span not in validated:
            prepared.append(tag)
            continue
        copied = dict(tag)
        copied["type"] = f"{tag_type}-validated"
        copied["candidates"] = []
        prepared.append(copied)
    return prepared


def _group_candidates(group, text):
    kinds = set(group["kinds"])
    has_romanism = "romanism" in kinds
    has_hyphen = bool(
        kinds & {"hyphenised", "hyphenated-multi-variant"}
    )
    expected = None
    if has_romanism and has_hyphen:
        span = text[group["left_pos"]:group["right_pos"]]
        expected = dehyphenate(deromanise(span)).lower()

    candidates = []
    for tag in group["tags"]:
        for candidate in tag.get("candidates", []):
            if not isinstance(candidate, str) or not candidate:
                continue
            if expected is not None and candidate.lower() != expected:
                continue
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def _group_source_word(group, text):
    source_words = {
        tag.get("source_word")
        for tag in group["tags"]
        if isinstance(tag.get("source_word"), str)
        and tag.get("source_word")
    }
    if len(source_words) == 1:
        return next(iter(source_words))
    return text[group["left_pos"]:group["right_pos"]]


def _apply_known_word_rewrites(project, text, tags):
    known_words = getattr(project, "known_words", None) or set()
    approved_forms = getattr(project, "approved_forms", None) or {}
    groups = group_action_tags(tags)
    if not groups or (not known_words and not approved_forms):
        return text, tags, False

    plans = []
    conflicts = {}
    for group in groups:
        kinds = set(group["kinds"])
        has_hyphen = bool(kinds & {"hyphenised", "hyphenated-multi-variant"})
        approved_targets = None
        if has_hyphen and approved_forms:
            source_word = _group_source_word(group, text)
            approved_targets = approved_forms.get(source_word.lower())
        if approved_targets:
            if len(approved_targets) == 1:
                plans.append({
                    "left_pos": group["left_pos"],
                    "right_pos": group["right_pos"],
                    "target_word": next(iter(approved_targets)),
                    "source_word": _group_source_word(group, text),
                    "group": group,
                })
            else:
                conflicts[id(group)] = set(approved_targets)
            continue

        if not known_words:
            continue
        known_candidates = [
            candidate
            for candidate in _group_candidates(group, text)
            if candidate.lower() in known_words
            and candidate != text[group["left_pos"]:group["right_pos"]]
        ]
        if len(known_candidates) != 1:
            continue
        plans.append({
            "left_pos": group["left_pos"],
            "right_pos": group["right_pos"],
            "target_word": known_candidates[0],
            "source_word": _group_source_word(group, text),
            "group": group,
        })

    for group in groups:
        targets = conflicts.get(id(group))
        if not targets:
            continue
        ordered = sorted(targets, key=lambda value: (value.lower(), value))
        for tag in group["tags"]:
            existing = [
                candidate
                for candidate in tag.get("candidates", [])
                if isinstance(candidate, str) and candidate not in ordered
            ]
            tag["candidates"] = ordered + existing

    if not plans:
        return text, tags, False

    tag_groups = {}
    for group in groups:
        for tag in group["tags"]:
            tag_groups[id(tag)] = group

    new_text = text
    for plan in sorted(plans, key=lambda item: item["left_pos"], reverse=True):
        left_pos = plan["left_pos"]
        right_pos = plan["right_pos"]
        replacement = plan["target_word"]
        delta = len(replacement) - (right_pos - left_pos)
        new_text = new_text[:left_pos] + replacement + new_text[right_pos:]
        for tag in tags:
            tag_left = tag["left_pos"]
            tag_right = tag["right_pos"]
            if (tag_left, tag_right) == (left_pos, right_pos):
                tag["right_pos"] = left_pos + len(replacement)
            elif tag_left >= right_pos:
                tag["left_pos"] = tag_left + delta
                tag["right_pos"] = tag_right + delta
            elif tag_right > left_pos and tag_left < right_pos:
                tag["left_pos"] = min(tag_left, left_pos)
                tag["right_pos"] = max(
                    tag_right + delta, left_pos + len(replacement),
                )

    auto_tags_by_group = {}
    for plan in plans:
        group = plan["group"]
        group_tags = group["tags"]
        left_pos = group_tags[0]["left_pos"]
        right_pos = group_tags[0]["right_pos"]
        candidates = []
        for tag in group_tags:
            for candidate in tag.get("candidates", []):
                if candidate not in candidates:
                    candidates.append(candidate)
        if plan["source_word"] not in candidates:
            candidates.append(plan["source_word"])

        base = dict(group_tags[0])
        base["left_pos"] = left_pos
        base["right_pos"] = right_pos
        base["source_word"] = plan["source_word"]
        base["candidates"] = list(candidates)
        auto_tags = []
        for auto_type in auto_tag_types_for_kinds(
            group["kinds"], plan["target_word"],
        ):
            auto_tag = dict(base)
            auto_tag["type"] = auto_type
            auto_tag["candidates"] = list(candidates)
            auto_tags.append(auto_tag)
        auto_tags_by_group[id(group)] = auto_tags

    planned_groups = {id(plan["group"]) for plan in plans}
    rewritten_tags = []
    emitted_groups = set()
    for tag in tags:
        group = tag_groups.get(id(tag))
        if group is None:
            rewritten_tags.append(tag)
            continue
        group_id = id(group)
        if group_id in conflicts:
            rewritten_tags.append(tag)
            continue
        if group_id not in planned_groups:
            rewritten_tags.append(tag)
            continue
        if group_id not in emitted_groups:
            rewritten_tags.extend(auto_tags_by_group.get(group_id, []))
            emitted_groups.add(group_id)

    return new_text, rewritten_tags, new_text != text


NEW_WORD_TAG_TYPE = "new-word"


def _overlaps_existing_tag(tags, left_pos, right_pos):
    for tag in tags:
        tag_left = tag.get("left_pos")
        tag_right = tag.get("right_pos")
        if not isinstance(tag_left, int) or not isinstance(tag_right, int):
            continue
        if left_pos < tag_right and right_pos > tag_left:
            return True
    return False


def _new_word_tags(project, text, tags):
    """Build new-word tags for words absent from the approved dictionary."""
    known_words = getattr(project, "known_words", None) or set()
    if not known_words:
        return []

    new_tags = []
    for match in re.finditer(r"\S+", text):
        raw_token = match.group(0)
        prefix, word, _ = _split_outer_punctuation(raw_token)
        if not word:
            continue
        if any(item in raw_token for item in ATOMIC_LM_TOKENS):
            continue
        if _looks_like_url_or_code(raw_token) or _looks_like_url_or_code(word):
            continue
        if is_numeric_token(raw_token) or is_numeric_token(word):
            continue
        if word.lower() in known_words:
            continue

        left_pos = match.start() + len(prefix)
        right_pos = left_pos + len(word)
        if _overlaps_existing_tag(tags, left_pos, right_pos):
            continue
        new_tags.append({
            "left_pos": left_pos,
            "right_pos": right_pos,
            "type": NEW_WORD_TAG_TYPE,
            "source_word": word,
            "original": word,
            "candidates": [],
        })
    return new_tags


def build_ls_tasks(project, batch):
    known_word_count = len(getattr(project, "known_words", None) or set())
    if not known_word_count:
        logger.info(
            "[%s] new-word skipped: known_words=0",
            getattr(project, "name", "?"),
        )
    new_word_count = 0
    ls_tasks = []
    for entry in batch:
        s = project._sentences[entry["idx"]]
        data = dict(s.get("data") or {})
        context = {
            "project": getattr(project, "name", ""),
            "task_index": entry["idx"],
            "file_name": s.get("file_name", ""),
            "relative_path": s.get("relative_path", ""),
            "page_nr": s.get("page_nr", 0),
            "sentence_index": s.get("sentence_index", 0),
        }
        tags = validate_task_data(data, s["text"], context)
        tags = add_source_words(s["text"], tags)
        tags = _validated_proper_name_tags(project, s["text"], tags)
        tags = enrich_tags(s["text"], tags, context)
        rewritten_text, tags, autocorrected = _apply_known_word_rewrites(
            project, s["text"], tags,
        )
        new_word_tags = _new_word_tags(project, rewritten_text, tags)
        new_word_count += len(new_word_tags)
        tags.extend(new_word_tags)
        data['tags'] = tags
        data['original'] = s["text"]
        data['raw_text'] = rewritten_text
        if autocorrected:
            data['autocorrected_by_ranker'] = True
        data['file_name'] = s["file_name"]
        data['relative_path'] = s.get("relative_path") or data.get("relative_path", "")
        data['page_nr'] = s["page_nr"]
        data['sentence_index'] = s["sentence_index"]
        data['total_sentences'] = s["total"]
        data['file_line'] = f'{s["file_name"]} | page {s["page_nr"] + 1}'
        data['page_line'] = f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)'
        ls_tasks.append({
            'data': data,
            'predictions': [{
                'result': [{'from_name': 'status', 'to_name': 'original', 'type': 'choices', 'value': {'choices': ['Accepted']}}],
                'score': entry["score"],
                'model_version': 'ranker_v1',
            }],
        })
    if known_word_count:
        logger.info(
            "[%s] new-word: count=%d known_words=%d",
            getattr(project, "name", "?"), new_word_count, known_word_count,
        )
    return ls_tasks


def mark_batch_success(project, tx_id):
    manager = _manager(project)
    if manager is None or tx_id is None:
        return False
    return bool(manager.success(tx_id))


def mark_batch_fail(project, tx_id, error):
    manager = _manager(project)
    if manager is None or tx_id is None:
        return False
    return bool(manager.fail(tx_id, error))


def _import_tasks(project, ls_id, ls_tasks):
    label_studio.instance().projects.import_tasks(
        id=int(ls_id), request=ls_tasks,
    )


def dispatch_batch(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        logger.info(f"[{project.name}] dispatch: no LS project ID, skipping")
        return False
    lock = _worker_lock(project)
    if not lock.acquire(blocking=False):
        logger.info("[%s] dispatch worker already active; dropping trigger", project.name)
        return False
    try:
        batch_size = max(1, project.config.get("batch_size", DEFAULT_BATCH_SIZE))
        batch = get_next_batch(project, batch_size)
        logger.info(
            f"[{project.name}] dispatch: {len(batch)} candidates, "
            f"batch_size={batch_size}",
        )
        if not batch:
            logger.info(
                f"[{project.name}] dispatch: no candidates "
                f"(total sentences: {len(project._sentences)})",
            )
            return False
        tx_id = batch[0].get("tx_id")
        ls_tasks = build_ls_tasks(project, batch)
        try:
            logger.info(
                f"[{project.name}] dispatch: importing {len(ls_tasks)} "
                f"tasks to LS project {ls_id}",
            )
            _import_tasks(project, ls_id, ls_tasks)
            mark_batch_success(project, tx_id)
            logger.info(f"[{project.name}] Dispatched {len(ls_tasks)} tasks")
            return True
        except Exception as error:
            mark_batch_fail(project, tx_id, error)
            logger.info(f"[{project.name}] Failed to dispatch batch: {error}")
            return False
    finally:
        lock.release()


def _transaction_batch(project, transaction):
    identity_to_index = {}
    for sentence in getattr(project, "_sentences", []):
        identity = SourceIdentity.try_from_value(sentence)
        if identity is not None and identity not in identity_to_index:
            identity_to_index[identity] = sentence["index"]
    batch = []
    missing = []
    for identity in transaction.items:
        index = identity_to_index.get(identity)
        if index is None:
            missing.append(identity)
            continue
        batch.append({
            "idx": index,
            "score": 0.0,
            "tx_id": transaction.tx_id,
        })
    return batch, missing


def retry_active_transactions(project, include_in_progress=False):
    manager = _manager(project)
    if manager is None:
        return 0
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        return 0
    lock = _worker_lock(project)
    if not lock.acquire(blocking=False):
        return 0
    processed = 0
    try:
        if include_in_progress:
            transactions = manager.load_active()
        else:
            transactions = manager.load_by_status(FAIL)
        for transaction in transactions:
            if transaction.status == FAIL:
                if not manager.claim_retry(transaction.tx_id):
                    continue
            elif transaction.status != IN_PROGRESS or not include_in_progress:
                continue
            batch, missing = _transaction_batch(project, transaction)
            if missing:
                logger.error(
                    "[%s] dispatch tx %s has no matching import identities: %s",
                    project.name, transaction.tx_id, missing,
                )
                mark_batch_success(project, transaction.tx_id)
                continue
            if not batch:
                mark_batch_success(project, transaction.tx_id)
                continue
            ls_tasks = build_ls_tasks(project, batch)
            try:
                _import_tasks(project, ls_id, ls_tasks)
                mark_batch_success(project, transaction.tx_id)
                processed += 1
                logger.info(
                    "[%s] Retried dispatch tx %s with %s tasks",
                    project.name, transaction.tx_id, len(ls_tasks),
                )
            except Exception as error:
                mark_batch_fail(project, transaction.tx_id, error)
                logger.info(
                    "[%s] Retry failed for dispatch tx %s: %s",
                    project.name, transaction.tx_id, error,
                )
    finally:
        lock.release()
    return processed


def _retry_loop(project, interval):
    stop = getattr(project, "_retry_stop", None)
    if stop is None:
        stop = threading.Event()
        try:
            project._retry_stop = stop
        except Exception:
            pass
    try:
        retry_active_transactions(project, include_in_progress=True)
    except Exception:
        logger.exception("[%s] Startup dispatch retry failed", project.name)
    while not stop.wait(interval):
        try:
            retry_active_transactions(project, include_in_progress=False)
        except Exception:
            logger.exception("[%s] Dispatch retry failed", project.name)


def start_retry_loop(project, interval=RETRY_INTERVAL_SECONDS):
    if _manager(project) is None:
        return False
    if getattr(project, "_retry_thread_started", False):
        return False
    try:
        project._retry_thread_started = True
    except Exception:
        return False
    thread = threading.Thread(
        target=_retry_loop,
        args=(project, interval),
        daemon=True,
        name=f"dispatch-retry-{getattr(project, 'name', 'project')}",
    )
    thread.start()
    return True


retry_failed_transactions = retry_active_transactions
retry_transactions = retry_active_transactions
mark_transaction_success = mark_batch_success
mark_transaction_fail = mark_batch_fail
