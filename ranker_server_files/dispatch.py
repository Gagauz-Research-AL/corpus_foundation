import logging

from tagger_files.scorer import novelty_fallback_score
from tagger_files.utils import extract_words, strip_tags

from ranker_server_files.config import DEFAULT_BATCH_SIZE
from ranker_server_files.ls_client import label_studio

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


def sync_dispatched(project):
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


def get_next_batch(project, batch_size):
    if project._cached_scores:
        batch = project._cached_scores[:batch_size]
        project._cached_scores = project._cached_scores[batch_size:]
        return batch

    candidates = []
    for s in project._sentences:
        if s["index"] in project._dispatched_indices:
            continue
        words = extract_words(strip_tags(s["text"]))
        novelty = len(words - project.known_words)
        candidates.append({
            "idx": s["index"],
            "score": novelty_fallback_score(novelty),
        })
    candidates.sort(key=lambda x: -x["score"])
    return candidates[:batch_size]


def build_ls_tasks(project, batch):
    ls_tasks = []
    for entry in batch:
        s = project._sentences[entry["idx"]]
        data = dict(s.get("data") or {})
        data['original'] = s["text"]
        data['raw_text'] = s["text"]
        data['file_name'] = s["file_name"]
        data['relative_path'] = s.get("relative_path") or data.get("relative_path", "")
        data['page_nr'] = s["page_nr"]
        data['sentence_index'] = s["sentence_index"]
        data['total_sentences'] = s["total"]
        data['file_line'] = f'{s["file_name"]} | page {s["page_nr"] + 1}'
        data['page_line'] = f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)'
        data['tags'] = s.get("tags") or data.get("tags") or []
        ls_tasks.append({
            'data': data,
            'predictions': [{
                'result': [{'from_name': 'status', 'to_name': 'original', 'type': 'choices', 'value': {'choices': ['Accepted']}}],
                'score': entry["score"],
                'model_version': 'ranker_v1',
            }],
        })
    return ls_tasks


def dispatch_batch(project):
    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        logger.info(f"[{project.name}] dispatch: no LS project ID, skipping")
        return
    batch_size = max(1, project.config.get("batch_size", DEFAULT_BATCH_SIZE))
    batch = get_next_batch(project, batch_size)
    logger.info(f"[{project.name}] dispatch: {len(batch)} candidates, batch_size={batch_size}")
    if not batch:
        logger.info(f"[{project.name}] dispatch: no candidates (total sentences: {len(project._sentences)})")
        return
    ls_tasks = build_ls_tasks(project, batch)
    try:
        logger.info(f"[{project.name}] dispatch: importing {len(ls_tasks)} tasks to LS project {ls_id}")
        label_studio.instance().projects.import_tasks(id=int(ls_id), request=ls_tasks)
        for entry in batch:
            project._dispatched_indices.add(entry["idx"])
        logger.info(f"[{project.name}] Dispatched {len(ls_tasks)} tasks")
    except Exception as e:
        logger.info(f"[{project.name}] Failed to dispatch batch: {e}")