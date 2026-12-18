import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
TEXT_TAGGER_ROOT = Path("/workspace/text-tagger")
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(TEXT_TAGGER_ROOT) not in sys.path:
    sys.path.append(str(TEXT_TAGGER_ROOT))

_USER = {"user_id": "user-annotator", "username": "annotator"}

os.environ.setdefault(
    "LABEL_STUDIO_URL", "http://text-tagger.test:8080",
)


# The ranker modules import the model stack (kenlm/morfessor/sentencepiece) and
# Flask/SDK at import time, so provide light stand-ins when those optional
# runtime packages are absent. Same approach as tests/test_ranker_server.py.
try:
    import ranker_server_files.nlp.trainer  # noqa: F401
except Exception:
    _trainer_stub = types.ModuleType("ranker_server_files.nlp.trainer")

    class _SentenceTrainer:
        def __init__(self, *args, **kwargs):
            pass

        def train(self, tagged_texts):
            return {}

    _trainer_stub.SentenceTrainer = _SentenceTrainer
    sys.modules["ranker_server_files.nlp.trainer"] = _trainer_stub

try:
    import flask
except Exception:
    flask = types.ModuleType("flask")

    class _FakeRequest:
        def __init__(self):
            self._json = None

        def get_json(self, force=False):
            return self._json

    class _FakeRequestContext:
        def __init__(self, req, data):
            self._req = req
            self._data = data
            self._previous = None

        def __enter__(self):
            self._previous = self._req._json
            self._req._json = self._data
            return self

        def __exit__(self, *exc):
            self._req._json = self._previous
            return False

    class _FakeFlask:
        def __init__(self, *args, **kwargs):
            pass

        def test_request_context(self, *args, **kwargs):
            return _FakeRequestContext(flask.request, kwargs.get("json"))

    class _FakeResponse:
        def __init__(self, body=b"", status=200, headers=None,
                     content_type=None, **kwargs):
            self.body = body if isinstance(body, bytes) else str(body).encode()
            self.status_code = status
            self.headers = dict(headers or {})
            if content_type is not None:
                self.headers["Content-Type"] = content_type

        @property
        def content_type(self):
            return self.headers.get("Content-Type")

        def get_data(self, as_text=False):
            return self.body.decode() if as_text else self.body

    def _fake_jsonify(value):
        return value

    flask.request = _FakeRequest()
    flask.Response = _FakeResponse
    flask.jsonify = _fake_jsonify
    flask.Flask = _FakeFlask
    sys.modules["flask"] = flask

try:
    import label_studio_sdk  # noqa: F401
except Exception:
    _sdk_stub = types.ModuleType("label_studio_sdk")

    class _LabelStudio:
        def __init__(self, *args, **kwargs):
            pass

    _sdk_stub.LabelStudio = _LabelStudio
    sys.modules["label_studio_sdk"] = _sdk_stub


import backlog as text_tagger_backlog
import server as text_tagger_server

from ranker_server_files import (
    dispatch,
    handlers,
    manual_corpus,
    proper_name_bank,
)


RAW_TEXT = "AAA-BBB xxx http://example.com/x"
URL = "http://example.com/x"
# The URL occupies [12, 32) in RAW_TEXT. Keep the tag offsets aligned with the
# actual substring so this test exercises real offset alignment.
URL_LEFT = RAW_TEXT.index(URL)
URL_RIGHT = URL_LEFT + len(URL)
HYPHEN_LEFT = 0
HYPHEN_RIGHT = 7
FILE_NAME = "synthetic.pdf"
RELATIVE_PATH = "nested"
PAGE_NR = 2
SENTENCE_INDEX = 3
TOTAL_SENTENCES = 7


def make_task():
    return {
        "data": {
            "raw_text": RAW_TEXT,
            "file_name": FILE_NAME,
            "relative_path": RELATIVE_PATH,
            "page_nr": PAGE_NR,
            "sentence_index": SENTENCE_INDEX,
            "total_sentences": TOTAL_SENTENCES,
            "file_line": f"{FILE_NAME} | page {PAGE_NR + 1}",
            "page_line": f"sentence {SENTENCE_INDEX}/{TOTAL_SENTENCES} (43%)",
            "tags": [
                {
                    "left_pos": HYPHEN_LEFT,
                    "right_pos": HYPHEN_RIGHT,
                    "type": "hyphenised",
                    "candidates": [],
                },
                {
                    "left_pos": HYPHEN_LEFT,
                    "right_pos": HYPHEN_RIGHT,
                    "type": "romanism",
                    "candidates": [],
                },
                {
                    "left_pos": URL_LEFT,
                    "right_pos": URL_RIGHT,
                    "type": "url",
                    "candidates": [],
                },
                {
                    "left_pos": URL_LEFT,
                    "right_pos": URL_RIGHT,
                    "type": "proper-name",
                    "candidates": [],
                },
            ],
        }
    }


class _FakeRanker:
    def __init__(self, *args, **kwargs):
        self._tagged_texts = []


class _FakeProject:
    def __init__(self):
        self.name = "Demo"
        self.config = {
            "ls_project_id": None,
            "batch_size": 100,
            "created_at": "",
        }
        self.tagged_data = []
        self.known_words = set()
        self.ranker = _FakeRanker()
        self.annotated_ids = set()
        self._dataset_revision = 0
        self._trained_revision = 0
        self._sentences = [{
            "text": RAW_TEXT,
            "file_name": FILE_NAME,
            "relative_path": RELATIVE_PATH,
            "page_nr": PAGE_NR,
            "sentence_index": SENTENCE_INDEX,
        }]

    @property
    def dataset_revision(self):
        return self._dataset_revision

    @property
    def trained_revision(self):
        return self._trained_revision

    @property
    def needs_retrain(self):
        return self._dataset_revision > self._trained_revision

    def mark_dataset_changed(self):
        self._dataset_revision += 1
        return self._dataset_revision

    def mark_dataset_trained(self, revision=None):
        if revision is None:
            revision = self._dataset_revision
        self._trained_revision = revision
        return self._trained_revision


class _FakeRegistry:
    def __init__(self, project):
        self.project = project

    def load_or_create(self, name):
        return self.project

    def _save_config(self, project):
        pass


def fake_project_from_job(job):
    data = job["data"]
    sentence = {
        "index": 0,
        "text": data["raw_text"],
        "file_name": data["file_name"],
        "relative_path": data.get("relative_path", ""),
        "page_nr": data["page_nr"],
        "sentence_index": data["sentence_index"],
        "total": data["total_sentences"],
        "data": data,
    }
    return types.SimpleNamespace(_sentences=[sentence])


class EndToEndAlignmentTests(unittest.TestCase):
    def _handle_webhook(self, payload, manual_path):
        project = _FakeProject()
        db_path = Path(str(manual_path) + ".sqlite3")
        project.manual_corpus = manual_corpus.ManualCorpusStore(
            project, db_path, manual_path, project.tagged_data,
        )
        self.addCleanup(project.manual_corpus.close)
        project.base = str(Path(manual_path).parent)
        project.validated_proper_names_bank = (
            proper_name_bank.ValidatedProperNameBank(
                Path(str(manual_path) + ".proper_names.sqlite3"),
            )
        )
        project.validated_proper_names_bank.initialize()
        registry = _FakeRegistry(project)
        with mock.patch.object(handlers, "project_registry", registry), \
                mock.patch.object(handlers, "schedule_async_dispatch"), \
                mock.patch.object(handlers, "dispatch_batch"), \
                mock.patch.object(handlers, "start_background_rebuild"):
            app = flask.Flask(__name__)
            with app.test_request_context(json=payload):
                handlers.handle_webhook("Demo")
        return project, registry

    def test_end_to_end_alignment(self):
        # 1. Build a synthetic task.
        task = make_task()
        task_tags = task["data"]["tags"]

        with tempfile.TemporaryDirectory() as tmp:
            # 2. Import into text-tagger's backlog and verify overlaps survive.
            repo = text_tagger_backlog.SqliteBacklogRepository(Path(tmp) / "backlog.sqlite3")
            result = repo.add_tasks([task])
            self.assertEqual(result["task_count"], 1)
            job = repo.get_job(result["task_ids"][0])
            self.assertEqual(job["data"]["raw_text"], RAW_TEXT)

            stored_tags = text_tagger_backlog.task_tags(job)
            self.assertEqual(len(stored_tags), 4)
            self.assertEqual(
                [
                    (tag["left_pos"], tag["right_pos"], tag["type"])
                    for tag in stored_tags
                ],
                [
                    (HYPHEN_LEFT, HYPHEN_RIGHT, "hyphenised"),
                    (HYPHEN_LEFT, HYPHEN_RIGHT, "romanism"),
                    (URL_LEFT, URL_RIGHT, "proper-name"),
                    (URL_LEFT, URL_RIGHT, "url"),
                ],
            )
            self.assertEqual(stored_tags[0]["original"], "AAA-BBB")
            self.assertEqual(stored_tags[2]["original"], URL)
            self.assertEqual(stored_tags[3]["original"], URL)

            # 3. Build the approval webhook; all tags reach the ranker.
            payload = text_tagger_server.build_webhook_payload(job, RAW_TEXT, _USER)
            surviving_tags = payload["task"]["data"]["tags"]
            self.assertEqual(payload["annotation"]["tags"], surviving_tags)
            self.assertEqual(
                {tag["type"] for tag in surviving_tags},
                {"hyphenised", "romanism", "proper-name", "url"},
            )
            self.assertEqual(
                [(tag["left_pos"], tag["right_pos"], tag["type"]) for tag in surviving_tags],
                [
                    (HYPHEN_LEFT, HYPHEN_RIGHT, "hyphenised"),
                    (HYPHEN_LEFT, HYPHEN_RIGHT, "romanism"),
                    (URL_LEFT, URL_RIGHT, "proper-name"),
                    (URL_LEFT, URL_RIGHT, "url"),
                ],
            )
            self.assertEqual(
                [tag["source_word"] for tag in surviving_tags],
                ["AAA-BBB", "AAA-BBB", URL, URL],
            )
            self.assertEqual(payload["task"]["data"]["raw_text"], RAW_TEXT)

            # 4. Feed the webhook to the ranker; accepted tags are stored.
            manual_path = Path(tmp) / "manual_approved.jsonl"
            project, registry = self._handle_webhook(payload, manual_path)
            self.assertEqual(len(project.tagged_data), 1)
            entry = project.tagged_data[-1]
            self.assertFalse(entry["rejected"])
            self.assertEqual(entry["original"], RAW_TEXT)
            self.assertEqual(entry["corrected"], RAW_TEXT)
            self.assertEqual(entry["source"], {
                "file_name": FILE_NAME,
                "relative_path": RELATIVE_PATH,
                "page_nr": PAGE_NR,
                "sentence_index": SENTENCE_INDEX,
                "total_sentences": TOTAL_SENTENCES,
            })
            self.assertEqual(
                entry["tags"],
                [
                    {key: value for key, value in tag.items() if key != "original"}
                    for tag in surviving_tags
                ],
            )
            self.assertEqual(
                {tag["type"] for tag in entry["tags"]},
                {"hyphenised", "romanism", "proper-name", "url"},
            )
            project.manual_corpus.export_json()
            self.assertEqual(
                [
                    json.loads(line)
                    for line in manual_path.read_text(encoding="utf-8").splitlines()
                ],
                project.tagged_data,
            )

            # 4b. Reject case carries no tags through to the ranker.
            rejection_payload = text_tagger_server.build_rejection_payload(job, _USER)
            self.assertNotIn("tags", rejection_payload["task"]["data"])
            self.assertNotIn("tags", rejection_payload["annotation"])
            rejected_path = Path(tmp) / "manual_rejected.jsonl"
            rejected_project, _ = self._handle_webhook(
                rejection_payload, rejected_path,
            )
            rejected_entry = rejected_project.tagged_data[-1]
            self.assertEqual(rejected_entry["original"], RAW_TEXT)
            self.assertIsNone(rejected_entry["corrected"])
            self.assertTrue(rejected_entry["rejected"])
            self.assertEqual(rejected_entry["source"], {
                "file_name": FILE_NAME,
                "relative_path": RELATIVE_PATH,
                "page_nr": PAGE_NR,
                "sentence_index": SENTENCE_INDEX,
                "total_sentences": TOTAL_SENTENCES,
            })
            self.assertNotIn("tags", rejected_entry)

            # 4c. Turkism case carries a full-span tag to the ranker.
            turkism_payload = text_tagger_server.build_turkism_payload(job, _USER)
            expected_turkism_tag = {
                "left_pos": 0,
                "right_pos": len(RAW_TEXT),
                "type": "turkism",
                "source_word": RAW_TEXT,
            }
            self.assertEqual(
                turkism_payload["annotation"]["result"][0]["value"]["choices"],
                ["Turkism"],
            )
            self.assertEqual(
                turkism_payload["task"]["data"]["tags"],
                [expected_turkism_tag],
            )
            self.assertEqual(
                turkism_payload["annotation"]["tags"],
                [expected_turkism_tag],
            )
            turkism_path = Path(tmp) / "manual_turkism.jsonl"
            turkism_project, _ = self._handle_webhook(
                turkism_payload, turkism_path,
            )
            turkism_entry = turkism_project.tagged_data[-1]
            self.assertEqual(turkism_entry["original"], RAW_TEXT)
            self.assertIsNone(turkism_entry["corrected"])
            self.assertTrue(turkism_entry["rejected"])
            self.assertEqual(turkism_entry["tags"], [expected_turkism_tag])

            # 5. Dispatch the same imported task back out; tags and coordinates survive.
            dispatch_project = fake_project_from_job(job)
            ls_tasks = dispatch.build_ls_tasks(
                dispatch_project,
                [{"idx": 0, "score": 1.0}],
            )
            self.assertEqual(len(ls_tasks), 1)
            data = ls_tasks[0]["data"]
            self.assertEqual(
                [tag["candidates"] for tag in data["tags"]],
                [["AAABBB"], ["AAABBB"], [], []],
            )
            self.assertEqual(
                [tag["source_word"] for tag in data["tags"]],
                ["AAA-BBB", "AAA-BBB", URL, URL],
            )
            self.assertEqual(
                [tag["candidates"] for tag in task_tags],
                [[], [], [], []],
            )
            self.assertEqual(data["raw_text"], RAW_TEXT)
            self.assertEqual(data["file_name"], FILE_NAME)
            self.assertEqual(data["relative_path"], RELATIVE_PATH)
            self.assertEqual(data["page_nr"], PAGE_NR)
            self.assertEqual(data["sentence_index"], SENTENCE_INDEX)
            self.assertEqual(data["total_sentences"], TOTAL_SENTENCES)
            self.assertEqual(data["file_line"], f"{FILE_NAME} | page {PAGE_NR + 1}")
            self.assertEqual(
                data["page_line"],
                f"sentence {SENTENCE_INDEX}/{TOTAL_SENTENCES} (43%)",
            )
            self.assertEqual(data["raw_text"][HYPHEN_LEFT:HYPHEN_RIGHT], "AAA-BBB")
            self.assertEqual(data["raw_text"][URL_LEFT:URL_RIGHT], URL)
            for tag in data["tags"]:
                self.assertGreaterEqual(tag["left_pos"], 0)
                self.assertGreater(tag["right_pos"], tag["left_pos"])
                self.assertLessEqual(tag["right_pos"], len(data["raw_text"]))


    def test_end_to_end_auto_rewrite_after_approval(self):
        raw_text = "premyer-ministru"
        final_text = "premyerministru"
        task = make_task()
        task["data"]["raw_text"] = raw_text
        task["data"]["original"] = raw_text
        task["data"]["tags"] = [{
            "left_pos": 0,
            "right_pos": len(raw_text),
            "type": "hyphenised",
            "candidates": [],
        }]
        dispatch_task = json.loads(json.dumps(task))

        with tempfile.TemporaryDirectory() as tmp:
            repo = text_tagger_backlog.SqliteBacklogRepository(
                Path(tmp) / "backlog.sqlite3",
            )
            result = repo.add_tasks([task])
            job_id = result["task_ids"][0]
            repo.update_tags(job_id, [{
                "left_pos": 0,
                "right_pos": len(final_text),
                "type": "hyphenised",
                "candidates": [],
                "source_word": raw_text,
            }], text=final_text)
            job = repo.get_job(job_id)
            payload = text_tagger_server.build_webhook_payload(
                job, final_text, _USER,
            )

            manual_path = Path(tmp) / "manual_approved.jsonl"
            project, _ = self._handle_webhook(payload, manual_path)

            self.assertIn(final_text, project.known_words)

            dispatch_project = fake_project_from_job(dispatch_task)
            dispatch_project.known_words = project.known_words
            ls_tasks = dispatch.build_ls_tasks(
                dispatch_project,
                [{"idx": 0, "score": 1.0}],
            )

        data = ls_tasks[0]["data"]
        self.assertEqual(data["raw_text"], final_text)
        self.assertEqual(data["original"], raw_text)
        self.assertTrue(data["autocorrected_by_ranker"])
        self.assertEqual(len(data["tags"]), 1)
        auto_tag = data["tags"][0]
        self.assertEqual(auto_tag["type"], "dehyphenised-auto-ranker")
        self.assertEqual(auto_tag["source_word"], raw_text)
        self.assertEqual(
            (auto_tag["left_pos"], auto_tag["right_pos"]),
            (0, len(final_text)),
        )
        self.assertIn(raw_text, auto_tag["candidates"])


    def test_end_to_end_approved_hyphenated_form_auto_tags_future_occurrence(self):
        raw_text = "Gagauz-Eli"
        task = make_task()
        task["data"]["raw_text"] = raw_text
        task["data"]["original"] = raw_text
        task["data"]["tags"] = [{
            "left_pos": 0,
            "right_pos": len(raw_text),
            "type": "hyphenised",
            "candidates": [],
        }]
        dispatch_task = json.loads(json.dumps(task))

        with tempfile.TemporaryDirectory() as tmp:
            repo = text_tagger_backlog.SqliteBacklogRepository(
                Path(tmp) / "backlog.sqlite3",
            )
            result = repo.add_tasks([task])
            job_id = result["task_ids"][0]
            repo.update_tags(job_id, [{
                "left_pos": 0,
                "right_pos": len(raw_text),
                "type": "hyphenised",
                "candidates": [],
                "source_word": raw_text,
            }], text=raw_text)
            job = repo.get_job(job_id)
            payload = text_tagger_server.build_webhook_payload(job, raw_text, _USER)

            manual_path = Path(tmp) / "manual_approved.jsonl"
            project, _ = self._handle_webhook(payload, manual_path)

            self.assertEqual(
                project.approved_forms,
                {"gagauz-eli": {raw_text}},
            )

            dispatch_project = fake_project_from_job(dispatch_task)
            dispatch_project.approved_forms = project.approved_forms
            ls_tasks = dispatch.build_ls_tasks(
                dispatch_project,
                [{"idx": 0, "score": 1.0}],
            )

        data = ls_tasks[0]["data"]
        self.assertEqual(data["raw_text"], raw_text)
        self.assertEqual(data["original"], raw_text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertEqual(len(data["tags"]), 1)
        self.assertEqual(data["tags"][0]["type"], "hyphenised-auto-ranker")
        self.assertEqual(data["tags"][0]["source_word"], raw_text)


if __name__ == "__main__":
    unittest.main()
