import json
import logging
import os
import re
from datetime import datetime

from flask import request, jsonify
from label_studio_sdk import LabelStudio

from tagger_files.sentence_ranker import SentenceRanker, _extract_words, _strip_tags
from dehyphenise_util import dehyphenise_v2, _HYPHEN_CANDIDATE_RE


RANKER_PROJECTS_DIR = os.environ.get("RANKER_PROJECTS_DIR", "ranker_projects")
LABEL_STUDIO_URL = os.environ.get("LABEL_STUDIO_URL", "http://localhost:8080")
LABEL_STUDIO_API_KEY = os.environ.get("LABEL_STUDIO_API_KEY", "")
DEFAULT_BATCH_SIZE = 5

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

    def sync(self, project):
        ls_id = project.config.get("ls_project_id")
        if not ls_id:
            logger.info(f"[{project.name}] sync: no LS project ID, skipping")
            return
        current_file = project._current_file
        if not current_file:
            logger.info(f"[{project.name}] sync: no current file, skipping")
            return
        pf = project._per_file.get(current_file)
        if not pf:
            return
        try:
            logger.info(f"[{project.name}] sync: fetching tasks for LS project {ls_id}")
            tasks_data = list(self.instance().tasks.list(project=int(ls_id)))
            logger.info(f"[{project.name}] sync: {len(tasks_data)} existing tasks in LS")
            before = len(pf["dispatched"])
            for task in tasks_data:
                td = task.data
                fn = str(td.get("file_name", ""))
                pn = str(td.get("page_nr", ""))
                si = str(td.get("sentence_index", ""))
                for s in pf["sentences"]:
                    if str(s["file_name"]) == fn and str(s["page_nr"]) == pn and str(s["sentence_index"]) == si:
                        pf["dispatched"].add(s["index"])
                        project._source_file_for_tid[task.id] = current_file
                        break
            new_matched = len(pf["dispatched"]) - before
            logger.info(f"[{project.name}] sync: matched {new_matched} new tasks (total dispatched: {len(pf['dispatched'])})")
        except Exception as e:
            logger.info(f"[{project.name}] sync: request failed: {e}")

    def dispatch(self, project):
        ls_id = project.config.get("ls_project_id")
        if not ls_id:
            logger.info(f"[{project.name}] dispatch: no LS project ID, skipping")
            return
        current_file = project._current_file
        if not current_file:
            logger.info(f"[{project.name}] dispatch: no current file, skipping")
            return
        pf = project._per_file.get(current_file)
        if not pf:
            return
        batch_size = max(1, project.config.get("batch_size", DEFAULT_BATCH_SIZE))
        candidates = self._rebuild_novelty_cache(project, pf)
        logger.info(f"[{project.name}] dispatch: {len(candidates)} candidates, {len(pf['dispatched'])} already dispatched, batch_size={batch_size}")
        if not candidates:
            logger.info(f"[{project.name}] dispatch: no candidates (total: {pf['total']})")
            return
        batch = candidates[:batch_size]
        ls_tasks = []
        for idx, _ in batch:
            s = pf["sentences"][idx]
            raw_text = s["text"]
            if project.known_words and _HYPHEN_CANDIDATE_RE.search(raw_text):
                known_lower = {w.lower() for w in project.known_words}
                dehyphenised = dehyphenise_v2(raw_text, project.known_words, known_lower, "known-auto-")
                if len(dehyphenised["text"]) != len(raw_text):
                    logger.info(
                        f"[{project.name}] Dehyphenated: {raw_text[:80]} -> {dehyphenised['text'][:80]}"
                    )
                raw_text = dehyphenised["text"]
            raw_text = LabelStudioClient._resolve_romanisms(raw_text, project.known_words)
            clean = _strip_tags(raw_text)

            word_scores = project.ranker.get_word_scores(raw_text)
            html_parts = []
            for word, _, flag in word_scores:
                if flag:
                    html_parts.append(f'<u style="text-decoration-style: wavy;">{word}</u>')
                else:
                    html_parts.append(word)
            perplexity_html = " ".join(html_parts)

            ls_tasks.append({
                'data': {
                    'original': clean,
                    'raw_text': raw_text,
                    'perplexity_html': perplexity_html,
                    'source_file': s["source_file"],
                    'file_name': s["file_name"],
                    'page_nr': s["page_nr"],
                    'sentence_index': s["sentence_index"],
                    'total_sentences': s["total"],
                    'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                    'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
                }
            })
            pf["dispatched"].add(idx)
        try:
            logger.info(f"[{project.name}] dispatch: importing {len(ls_tasks)} tasks to LS project {ls_id}")
            self.instance().projects.import_tasks(id=int(ls_id), request=ls_tasks)
            logger.info(f"[{project.name}] Dispatched {len(ls_tasks)} tasks from {current_file}")
        except Exception as e:
            logger.info(f"[{project.name}] Failed to dispatch batch: {e}")

    def push_predictions(self, project):
        ls_id = project.config.get("ls_project_id")
        if not ls_id:
            return
        try:
            logger.info(f"[{project.name}] push_predictions: fetching tasks for LS project {ls_id}")
            tasks = list(self.instance().tasks.list(project=int(ls_id)))
        except Exception as e:
            logger.info(f"[{project.name}] push_predictions: failed to fetch tasks: {e}")
            return

        for task in tasks:
            tid = task.id
            if tid in project.annotated_ids:
                continue
            raw_text = task.data.get("raw_text", "")
            original = task.data.get("original", "")
            if not raw_text or not original:
                continue

            _, label_results = LabelFormatter.to_labels(raw_text)
            score = project.ranker.score_sentence(original, project.known_words)

            try:
                self.instance().predictions.create(
                    task=tid,
                    result=label_results,
                    score=score,
                    model_version="ranker_v1"
                )
                logger.info(f"[{project.name}] push_predictions: pushed {len(label_results)} labels + score {score:.3f} for task {tid}")
            except Exception as e:
                logger.info(f"[{project.name}] push_predictions: failed for task {tid}: {e}")

    @staticmethod
    def _rebuild_novelty_cache(project, pf):
        candidates = []
        for s in pf["sentences"]:
            if s["index"] in pf["dispatched"]:
                continue
            score = project.ranker.score_sentence(s["text"], project.known_words)
            candidates.append((s["index"], score))
        candidates.sort(key=lambda x: -x[1])
        return candidates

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
        """was extract_ls_project_id(data)"""
        proj = data.get("project", {})
        if isinstance(proj, dict):
            return proj.get("id")
        if isinstance(proj, (str, int)):
            proj_str = str(proj)
            if "." in proj_str:
                return proj_str.split(".")[0]
            return proj_str
        return None

    _ROMANISM_RE = re.compile(r'<romanism>([^<]+)</romanism>')

    @staticmethod
    def _resolve_romanisms(text, known_words):
        known_lower = {w.lower() for w in known_words}
        def replacer(m):
            word = m.group(1)
            corrected = (word.replace('ț', 'ţ').replace('ș', 'ş')
                             .replace('Ț', 'Ţ').replace('Ș', 'Ş'))
            if corrected.lower() in known_lower:
                return corrected
            return m.group(0)
        return LabelStudioClient._ROMANISM_RE.sub(replacer, text)


class ProjectRegistry:
    def __init__(self):
        self._projects = {}

    def load_or_create(self, name):
        if name in self._projects:
            return self._projects[name]

        project = ProjectState(name)
        project.config = self._load_config(name)

        os.makedirs(project.input_dir, exist_ok=True)
        all_files = sorted([
            f for f in os.listdir(project.input_dir)
            if f.endswith('.json')
        ])
        project._file_queue = all_files
        if not all_files:
            logger.warning(f"[{name}] No input files found in {project.input_dir}")

        if all_files:
            first = all_files[0]
            project._current_file = first
            self._load_file_into_project(project, first)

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
    def _load_file_into_project(project, filename):
        path = os.path.join(project.input_dir, filename)
        with open(path) as f:
            tasks = json.load(f)
        sentences = []
        skipped = 0
        for i, task in enumerate(tasks):
            td = task.get("data", {})
            raw = td.get("raw_text", "")
            if not raw.strip():
                skipped += 1
                continue
            sentences.append({
                "index": len(sentences),
                "text": raw,
                "source_file": filename,
                "file_name": td.get("file_name", ""),
                "page_nr": td.get("page_nr", 0),
                "sentence_index": td.get("sentence_index", i + 1),
                "total": td.get("total_sentences", 1),
            })
        project._per_file[filename] = {
            "sentences": sentences,
            "dispatched": set(),
            "annotated": set(),
            "total": len(sentences),
        }
        log_msg = f"[{project.name}] Loaded {len(sentences)} sentences from {filename}"
        if skipped:
            log_msg += f" ({skipped} empty skipped)"
        logger.info(log_msg)

    @staticmethod
    def _advance_to_next_file(project):
        current = project._current_file
        if current and current in project._per_file:
            pf = project._per_file[current]
            if len(pf["annotated"]) < pf["total"]:
                return False
            logger.info(f"[{project.name}] File {current} fully annotated ({pf['total']}/{pf['total']}). Advancing.")
            if project._file_queue and project._file_queue[0] == current:
                project._file_queue.pop(0)

        if not project._file_queue:
            project._current_file = None
            logger.info(f"[{project.name}] All files processed.")
            return False

        next_file = project._file_queue.pop(0)
        project._current_file = next_file
        ProjectRegistry._load_file_into_project(project, next_file)
        logger.info(f"[{project.name}] Advanced to {next_file}")
        label_studio.dispatch(project)
        return True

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


class ProjectState:
    def __init__(self, name):
        self.name = name
        self.base = os.path.join(RANKER_PROJECTS_DIR, name)
        self.config_path = os.path.join(self.base, "config.json")
        self.input_dir = os.path.join(self.base, "input")
        self.manual_path = os.path.join(self.base, "manual_tagged_corpus.json")
        self.models_dir = os.path.join(self.base, "models")

        self.config = {"ls_project_id": None, "batch_size": DEFAULT_BATCH_SIZE, "created_at": ""}
        self.ranker = None
        self.known_words = set()
        self.tagged_data = []
        self.cached_tasks = {}
        self.annotated_ids = set()
        self._file_queue = []
        self._current_file = None
        self._per_file = {}
        self._source_file_for_tid = {}
        self._setup_complete = False


class LabelFormatter:
    _TAG_TO_LABEL = {
        'romanism': 'Romanism',
        'hyphenated': 'Hyphenated',
        'candidate': 'Hyphenated',
    }

    _OPEN_TAG_RE = re.compile(r'<([a-zA-Z0-9\-_]+)>')

    @classmethod
    def to_labels(cls, raw_text):
        clean_parts = []
        labels = []
        pos = 0
        i = 0

        while i < len(raw_text):
            m = cls._OPEN_TAG_RE.search(raw_text, i)
            if not m:
                clean_parts.append(raw_text[i:])
                break

            tag_name = m.group(1)

            if tag_name not in cls._TAG_TO_LABEL:
                # Skip unknown tag and its matching close tag entirely
                clean_parts.append(raw_text[i:m.start()])
                pos += len(raw_text[i:m.start()])
                close_tag = f'</{tag_name}>'
                close_idx = raw_text.find(close_tag, m.end())
                if close_idx != -1:
                    i = close_idx + len(close_tag)
                else:
                    i = m.end()
                continue

            clean_parts.append(raw_text[i:m.start()])
            pos += len(raw_text[i:m.start()])

            depth = 1
            content_start = m.end()
            j = content_start
            search_re = re.compile(f'<{re.escape(tag_name)}>|</{re.escape(tag_name)}>')
            close_match = None

            while j < len(raw_text) and depth > 0:
                hit = search_re.search(raw_text, j)
                if not hit:
                    break
                if hit.group(0).startswith('</'):
                    depth -= 1
                    if depth == 0:
                        close_match = hit
                else:
                    depth += 1
                j = hit.end()

            if close_match is None:
                clean_parts.append(raw_text[m.start():])
                break

            content = raw_text[content_start:close_match.start()]
            inner_clean = re.sub(r'<[^>]+>', '', content)

            label_name = cls._TAG_TO_LABEL[tag_name]
            labels.append({
                "from_name": "label",
                "to_name": "original",
                "type": "labels",
                "value": {
                    "start": pos,
                    "end": pos + len(inner_clean),
                    "text": inner_clean,
                    "labels": [label_name],
                }
            })
            clean_parts.append(inner_clean)
            pos += len(inner_clean)
            i = close_match.end()

        return ''.join(clean_parts), labels



def rebuild_novelty_cache(project):
    if not project._current_file or project._current_file not in project._per_file:
        return []
    pf = project._per_file[project._current_file]
    return LabelStudioClient._rebuild_novelty_cache(project, pf)


label_studio = LabelStudioClient()
project_registry = ProjectRegistry()


def handle_setup(project_name):
    project = project_registry.load_or_create(project_name)
    sentences_count = 0
    current_file = project._current_file
    if current_file and current_file in project._per_file:
        sentences_count = project._per_file[current_file]["total"]
    logger.info(f"[{project_name}] Setup: {sentences_count} sentences, LS project ID: {project.config.get('ls_project_id')}")

    batch_size_arg = request.args.get("batch_size")
    if batch_size_arg is not None:
        try:
            batch_size_arg = int(batch_size_arg)
        except (ValueError, TypeError):
            logger.info(f"[{project_name}] Invalid batch_size value: {batch_size_arg}, ignoring")
            batch_size_arg = None
    if batch_size_arg is not None:
        project.config["batch_size"] = batch_size_arg
        ProjectRegistry._save_config(project)
        logger.info(f"[{project_name}] Batch size set to {batch_size_arg}")
        return jsonify({"ok": True})

    data = request.get_json(force=True)
    ls_id = label_studio.extract_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        if not project.config.get("created_at"):
            project.config["created_at"] = datetime.utcnow().isoformat()
        ProjectRegistry._save_config(project)
        logger.info(f"[{project_name}] LS project ID extracted: {ls_id}")
    else:
        logger.info(f"[{project_name}] WARNING: could not extract LS project ID from request body")

    label_studio.sync(project)
    if project._setup_complete:
        logger.info(f"[{project_name}] Setup already done this session, skipping dispatch")
        return jsonify({"model_version": "ranker_v1"})

    label_studio.dispatch(project)
    project._setup_complete = True

    ls_id = project.config.get("ls_project_id")
    if ls_id:
        try:
            if current_file and current_file in project._per_file:
                s = project._per_file[current_file]["sentences"][0]
                verification_raw = s["text"]
                if project.known_words and _HYPHEN_CANDIDATE_RE.search(verification_raw):
                    known_lower = {w.lower() for w in project.known_words}
                    dehyphenised = dehyphenise_v2(verification_raw, project.known_words, known_lower, "known-auto-")
                    if len(dehyphenised["text"]) != len(verification_raw):
                        logger.info(
                            f"[{project_name}] Verif dehyphenated: {verification_raw[:80]} -> {dehyphenised['text'][:80]}"
                        )
                    verification_raw = dehyphenised["text"]
                verification_raw = LabelStudioClient._resolve_romanisms(verification_raw, project.known_words)
                clean = _strip_tags(verification_raw)

                word_scores = project.ranker.get_word_scores(verification_raw)
                html_parts = []
                for word, _, flag in word_scores:
                    if flag:
                        html_parts.append(f'<u style="text-decoration-style: wavy;">{word}</u>')
                    else:
                        html_parts.append(word)
                perplexity_html = " ".join(html_parts)

                verification_data = {
                    'original': clean,
                    'raw_text': verification_raw,
                    'perplexity_html': perplexity_html,
                    'source_file': s["source_file"],
                    'file_name': s["file_name"],
                    'page_nr': s["page_nr"],
                    'sentence_index': s["sentence_index"],
                    'total_sentences': s["total"],
                    'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
                    'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
                }
            else:
                verification_data = {"source": "ranker_setup", "message": "setup verification (no sentences)"}
            label_studio.instance().tasks.create(
                project=int(ls_id),
                data=verification_data,
            )
            logger.info(f"[{project_name}] Setup verification task created in project {ls_id}")
        except Exception as e:
            logger.info(f"[{project_name}] Setup verification FAILED: {e}")

    return jsonify({"model_version": "ranker_v1"})


def handle_predict(project_name):
    project = project_registry.load_or_create(project_name)
    data = request.get_json(force=True)

    ls_id = label_studio.extract_project_id(data)
    if ls_id:
        project.config["ls_project_id"] = ls_id
        ProjectRegistry._save_config(project)

    tasks = data.get("tasks", [])
    results = []

    for task in tasks:
        tid = task.get("id")
        task_data = task.get("data", {})
        raw_text = task_data.get("raw_text", "")
        original = task_data.get("original", "")

        project.cached_tasks[tid] = {
            "raw_text": raw_text,
            "original": original,
            "file_name": task_data.get("file_name", ""),
            "page_nr": task_data.get("page_nr"),
            "sentence_index": task_data.get("sentence_index"),
        }

        source_file = task_data.get("source_file", "")
        if source_file and tid is not None:
            project._source_file_for_tid[tid] = source_file

        _, label_results = LabelFormatter.to_labels(raw_text)
        score = project.ranker.score_sentence(original, project.known_words)

        results.append({
            "task": tid,
            "score": score,
            "result": label_results,
            "model_version": "ranker_v1"
        })

    return jsonify({"results": results})


def handle_webhook(project_name):
    project = project_registry.load_or_create(project_name)
    data = request.get_json(force=True)

    project_info = data.get("project", {})
    if isinstance(project_info, dict) and project_info.get("id"):
        project.config["ls_project_id"] = project_info["id"]
    elif isinstance(project_info, str) and "." in project_info:
        project.config["ls_project_id"] = project_info.split(".")[0]
    ProjectRegistry._save_config(project)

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

        label_results_raw = [r for r in result_list if r.get("type") == "labels"]
        textarea_results = [r for r in result_list if r.get("type") == "textarea"]
        choice_results = [r for r in result_list if r.get("type") == "choices"]

        status_choice = None
        for r in choice_results:
            choices = r.get("value", {}).get("choices", [])
            if choices:
                status_choice = choices[0]

        cached = project.cached_tasks.get(tid, {})
        original = cached.get("original", "")
        raw_text = cached.get("raw_text", "")

        region_spans = {}
        for r in label_results_raw:
            rid = r.get("id")
            val = r.get("value", {})
            region_spans[rid] = (val.get("start"), val.get("end"))

        edits = []
        for r in textarea_results:
            rid = r.get("id")
            if rid in region_spans:
                start, end = region_spans[rid]
                new_text = r.get("value", {}).get("text", [None])[0]
                if new_text and new_text != original[start:end]:
                    edits.append((start, end, new_text))

        # Collect Drop string regions
        drops = []
        for r in label_results_raw:
            if "Drop string" in r.get("value", {}).get("labels", []):
                v = r["value"]
                drops.append((v["start"], v["end"]))

        # Merge edits and drops (edit wins over drop on same span)
        edit_spans = {(s, e) for (s, e, _) in edits}
        all_changes = list(edits)
        for start, end in drops:
            if (start, end) not in edit_spans:
                all_changes.append((start, end, ""))

        # Apply right-to-left to preserve offsets
        curated = original
        for start, end, replacement in sorted(all_changes, key=lambda x: -x[0]):
            curated = curated[:start] + replacement + curated[end:]

        if tid is not None:
            project.annotated_ids.add(tid)
            source_file = project._source_file_for_tid.get(tid)
            if source_file and source_file in project._per_file:
                pf = project._per_file[source_file]
                for s in pf["sentences"]:
                    key_match = (
                        str(s["file_name"]) == str(cached.get("file_name", ""))
                        and str(s["page_nr"]) == str(cached.get("page_nr", ""))
                        and str(s["sentence_index"]) == str(cached.get("sentence_index", ""))
                    )
                    if key_match:
                        pf["annotated"].add(s["index"])
                        break

        entry = {
            "before": raw_text,
            "tagged": None if status_choice == "Rejected" else curated,
            "rejected": status_choice == "Rejected",
            "source_file": cached.get("source_file", ""),
            "author": author,
            "label_result": label_results_raw,
        }
        project.tagged_data.append(entry)
        ProjectRegistry._save_manual_tagged(project)

        if status_choice != "Rejected":
            project.known_words.update(_extract_words(curated))
            project.ranker.add_tagged(curated)

            if len(project.tagged_data) % project.config.get("batch_size", DEFAULT_BATCH_SIZE) == 0:
                label_studio.dispatch(project)

        ProjectRegistry._advance_to_next_file(project)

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


def handle_train(project_name):
    project = project_registry.load_or_create(project_name)
    logger.info(f"[{project_name}] /train called")

    project.ranker._tagged_texts = [
        _strip_tags(e["tagged"]) for e in project.tagged_data if e.get("tagged")
    ]
    project.ranker._train_models()
    logger.info(f"[{project_name}] Retrained on {len(project.ranker._tagged_texts)} texts")

    label_studio.push_predictions(project)

    proj_id = project.config.get("ls_project_id", "unknown")
    return jsonify({
        "result": "ok",
        "message": f"Project {proj_id} retrained on {len(project.ranker._tagged_texts)} tagged texts",
    })


def handle_push(project_name):
    project = project_registry.load_or_create(project_name)
    logger.info(f"[{project_name}] /push called")

    current_file = project._current_file
    if not current_file:
        return jsonify({"result": "ok", "message": "All files processed"})
    pf = project._per_file.get(current_file)
    if not pf:
        return jsonify({"result": "ok", "message": "No current file data"})

    ls_id = project.config.get("ls_project_id")
    if not ls_id:
        return jsonify({"result": "error", "message": "No LS project ID configured"}), 400

    label_studio.sync(project)
    candidates = rebuild_novelty_cache(project)
    if not candidates:
        return jsonify({"result": "ok", "message": "No undispatched sentences remaining"})

    idx, _ = candidates[0]
    s = pf["sentences"][idx]
    raw_text = s["text"]
    if project.known_words and _HYPHEN_CANDIDATE_RE.search(raw_text):
        known_lower = {w.lower() for w in project.known_words}
        dehyphenised = dehyphenise_v2(raw_text, project.known_words, known_lower, "known-auto-")
        if len(dehyphenised["text"]) != len(raw_text):
            logger.info(f"[{project_name}] /push dehyphenated: {raw_text[:80]} -> {dehyphenised['text'][:80]}")
        raw_text = dehyphenised["text"]

    raw_text = LabelStudioClient._resolve_romanisms(raw_text, project.known_words)
    clean = _strip_tags(raw_text)

    word_scores = project.ranker.get_word_scores(raw_text)
    html_parts = []
    for word, _, flag in word_scores:
        if flag:
            html_parts.append(f'<u style="text-decoration-style: wavy;">{word}</u>')
        else:
            html_parts.append(word)
    perplexity_html = " ".join(html_parts)

    task_data = {
        'data': {
            'original': clean,
            'raw_text': raw_text,
            'perplexity_html': perplexity_html,
            'source_file': s["source_file"],
            'file_name': s["file_name"],
            'page_nr': s["page_nr"],
            'sentence_index': s["sentence_index"],
            'total_sentences': s["total"],
            'file_line': f'{s["file_name"]} | page {s["page_nr"] + 1}',
            'page_line': f'sentence {s["sentence_index"]}/{s["total"]} ({(s["sentence_index"] / s["total"]) * 100:.0f}%)',
        }
    }

    try:
        label_studio.instance().projects.import_tasks(id=int(ls_id), request=[task_data])
        pf["dispatched"].add(idx)
        logger.info(f"[{project_name}] /push dispatched sentence {idx} from {current_file}")
    except Exception as error:
        logger.info(f"[{project_name}] /push failed: {error}")
        return jsonify({"result": "error", "message": str(error)}), 500

    return jsonify({
        "result": "ok",
        "message": "Pushed 1 sentence",
        "index": idx,
        "original": clean[:120],
    })
