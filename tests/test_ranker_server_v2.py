import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# The ranker tests must stay fast and isolated. The server modules import the
# model stack (kenlm/morfessor/sentencepiece) and Flask/SDK at import time, so
# provide light stand-ins when those optional runtime packages are absent.
try:
    import tagger_files.trainer  # noqa: F401
except Exception:
    _trainer_stub = types.ModuleType("tagger_files.trainer")

    class _SentenceTrainer:
        def __init__(self, *args, **kwargs):
            pass

        def train(self, tagged_texts):
            return {}

    _trainer_stub.SentenceTrainer = _SentenceTrainer
    sys.modules["tagger_files.trainer"] = _trainer_stub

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

    def _fake_jsonify(value):
        return value

    flask.request = _FakeRequest()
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


from ranker_server_files import dispatch, handlers, project


class _FakeRanker:
    def __init__(self, *args, **kwargs):
        self._tagged_texts = []


class LoadOrCreateTests(unittest.TestCase):
    def test_preserves_full_task_data_and_tags(self):
        tasks = [
            {
                "data": {
                    "raw_text": "Ana Sözü bir.",
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                    "total_sentences": 4,
                    "file_line": "book.pdf | page 3",
                    "page_line": "sentence 1/4 (25%)",
                    "tags": [
                        {
                            "left_pos": 0,
                            "right_pos": 3,
                            "type": "proper-term",
                            "candidates": [],
                        }
                    ],
                    "custom": {"source": "v2"},
                }
            },
            {
                "data": {
                    "raw_text": "   ",
                    "file_name": "book.pdf",
                    "page_nr": 2,
                    "sentence_index": 2,
                    "total_sentences": 4,
                }
            },
            {
                "data": {
                    "raw_text": "İkinci cümle.",
                    "file_name": "book.pdf",
                    "page_nr": 2,
                    "sentence_index": 3,
                    "total_sentences": 4,
                    "underlines": [{"word": "İkinci", "type": "proper-name"}],
                }
            },
            {
                "data": {
                    "raw_text": "Üçüncü.",
                    "file_name": "book.pdf",
                    "page_nr": 2,
                    "sentence_index": 4,
                    "total_sentences": 4,
                }
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")

        sentences = loaded._sentences
        self.assertEqual(len(sentences), 3)

        self.assertEqual(sentences[0]["index"], 0)
        self.assertEqual(sentences[0]["text"], "Ana Sözü bir.")
        self.assertEqual(sentences[0]["file_name"], "book.pdf")
        self.assertEqual(sentences[0]["relative_path"], "nested/book.pdf")
        self.assertEqual(sentences[0]["page_nr"], 2)
        self.assertEqual(sentences[0]["sentence_index"], 1)
        self.assertEqual(sentences[0]["total"], 4)
        self.assertEqual(sentences[0]["data"], tasks[0]["data"])
        self.assertEqual(sentences[0]["tags"], tasks[0]["data"]["tags"])
        self.assertEqual(sentences[0]["data"]["custom"], {"source": "v2"})

        self.assertEqual(sentences[1]["index"], 1)
        self.assertEqual(sentences[1]["text"], "İkinci cümle.")
        self.assertEqual(sentences[1]["data"], tasks[2]["data"])
        self.assertEqual(
            sentences[1]["tags"],
            [{"word": "İkinci", "type": "proper-name"}],
        )

        self.assertEqual(sentences[2]["index"], 2)
        self.assertEqual(sentences[2]["text"], "Üçüncü.")
        self.assertEqual(sentences[2]["tags"], [])

    def test_loads_corrected_manual_entries_and_ignores_legacy(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]
        manual = [
            {
                "original": "Ana Sözü bir.",
                "corrected": "Ana Sözü bir.",
                "rejected": False,
                "author": "annotator",
                "source": {"file_name": "book.pdf", "relative_path": "book.pdf"},
                "tags": [],
            },
            {
                "original": "Reddet.",
                "corrected": None,
                "rejected": True,
                "author": "annotator",
                "source": {"file_name": "book.pdf", "relative_path": "book.pdf"},
            },
            {
                "original": "Legacy.",
                "tagged": "Legacy words here.",
                "rejected": False,
                "author": "annotator",
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )
            (project_dir / "manual_tagged_corpus.json").write_text(
                json.dumps(manual, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")

        self.assertEqual(loaded.tagged_data, manual)
        self.assertIn("ana", loaded.known_words)
        self.assertNotIn("legacy", loaded.known_words)
        self.assertEqual(loaded.ranker._tagged_texts, ["Ana Sözü bir."])


class BuildLsTasksTests(unittest.TestCase):
    def test_reemits_tags_and_preserves_coordinates_and_predictions(self):
        sentence_tags = [
            {
                "left_pos": 0,
                "right_pos": 3,
                "type": "proper-term",
                "candidates": [],
            }
        ]
        data_tags = [
            {
                "left_pos": 4,
                "right_pos": 8,
                "type": "romanism",
                "candidates": [],
            }
        ]
        sentences = [
            {
                "index": 0,
                "text": "Ana Sözü bir.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 3,
                "total": 4,
                "data": {
                    "original": "stale original",
                    "raw_text": "stale raw",
                    "file_name": "stale.pdf",
                    "relative_path": "stale/book.pdf",
                    "page_nr": 99,
                    "sentence_index": 99,
                    "total_sentences": 99,
                    "file_line": "stale line",
                    "page_line": "stale page",
                    "tags": sentence_tags,
                    "custom_field": "kept",
                },
                "tags": sentence_tags,
            },
            {
                "index": 1,
                "text": "İkinci cümle.",
                "file_name": "book.pdf",
                "page_nr": 2,
                "sentence_index": 4,
                "total": 4,
                "data": {"tags": data_tags},
            },
            {
                "index": 2,
                "text": "Üçüncü.",
                "file_name": "book.pdf",
                "page_nr": 2,
                "sentence_index": 5,
                "total": 5,
            },
        ]
        fake_project = types.SimpleNamespace(_sentences=sentences)
        batch = [
            {"idx": 0, "score": 1.5},
            {"idx": 1, "score": 0.5},
            {"idx": 2, "score": 0.1},
        ]

        tasks = dispatch.build_ls_tasks(fake_project, batch)

        self.assertEqual(len(tasks), 3)

        first = tasks[0]["data"]
        self.assertEqual(first["original"], "Ana Sözü bir.")
        self.assertEqual(first["raw_text"], "Ana Sözü bir.")
        self.assertEqual(first["file_name"], "book.pdf")
        self.assertEqual(first["relative_path"], "nested/book.pdf")
        self.assertEqual(first["page_nr"], 2)
        self.assertEqual(first["sentence_index"], 3)
        self.assertEqual(first["total_sentences"], 4)
        self.assertEqual(first["file_line"], "book.pdf | page 3")
        self.assertEqual(first["page_line"], "sentence 3/4 (75%)")
        self.assertEqual(first["tags"], sentence_tags)
        self.assertEqual(first["custom_field"], "kept")
        self.assertEqual(
            tasks[0]["predictions"],
            [
                {
                    "result": [
                        {
                            "from_name": "status",
                            "to_name": "original",
                            "type": "choices",
                            "value": {"choices": ["Accepted"]},
                        }
                    ],
                    "score": 1.5,
                    "model_version": "ranker_v1",
                }
            ],
        )

        second = tasks[1]["data"]
        self.assertEqual(second["raw_text"], "İkinci cümle.")
        self.assertEqual(second["relative_path"], "")
        self.assertEqual(second["file_line"], "book.pdf | page 3")
        self.assertEqual(second["page_line"], "sentence 4/4 (100%)")
        self.assertEqual(second["tags"], data_tags)
        self.assertEqual(tasks[1]["predictions"][0]["score"], 0.5)

        third = tasks[2]["data"]
        self.assertEqual(third["raw_text"], "Üçüncü.")
        self.assertEqual(third["relative_path"], "")
        self.assertEqual(third["file_line"], "book.pdf | page 3")
        self.assertEqual(third["page_line"], "sentence 5/5 (100%)")
        self.assertEqual(third["tags"], [])
        self.assertEqual(tasks[2]["predictions"][0]["score"], 0.1)


class _FakeProject:
    def __init__(self):
        self.name = "Demo"
        self.config = {
            "ls_project_id": None,
            "batch_size": 5,
            "created_at": "",
        }
        self.tagged_data = []
        self.known_words = set()
        self.ranker = _FakeRanker()
        self.annotated_ids = set()


class _FakeRegistry:
    def __init__(self, project):
        self.project = project
        self.saved = []

    def load_or_create(self, name):
        return self.project

    def _save_config(self, project):
        pass

    def _save_manual_tagged(self, project):
        self.saved.append(list(project.tagged_data))


class WebhookTagTests(unittest.TestCase):
    def setUp(self):
        self.project = _FakeProject()
        self.registry = _FakeRegistry(self.project)
        self.app = flask.Flask(__name__)

        patches = [
            mock.patch.object(handlers, "project_registry", self.registry),
            mock.patch.object(handlers, "sync_dispatched"),
            mock.patch.object(handlers, "dispatch_batch"),
            mock.patch.object(handlers, "start_background_rebuild"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _post(self, payload):
        with self.app.test_request_context(json=payload):
            return handlers.handle_webhook("Demo")

    def test_curated_entry_stores_task_data_tags(self):
        tags = [
            {
                "left_pos": 0,
                "right_pos": 3,
                "type": "proper-term",
                "candidates": [],
            }
        ]
        payload = {
            "action": "ANNOTATION_CREATED",
            "project": {"id": 11},
            "annotation": {
                "result": [
                    {
                        "from_name": "curated",
                        "value": {"text": ["Ana Sözü bir."]},
                    },
                    {
                        "from_name": "status",
                        "value": {"choices": ["Accepted"]},
                    },
                ]
            },
            "task": {
                "id": 7,
                "data": {
                    "raw_text": "Ana Sözü bir.",
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                    "total_sentences": 4,
                    "tags": tags,
                },
            },
        }

        self._post(payload)

        self.assertEqual(len(self.project.tagged_data), 1)
        entry = self.project.tagged_data[0]
        self.assertEqual(entry["original"], "Ana Sözü bir.")
        self.assertEqual(entry["corrected"], "Ana Sözü bir.")
        self.assertFalse(entry["rejected"])
        self.assertEqual(entry["author"], "unknown")
        self.assertEqual(entry["source"], {
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 1,
            "total_sentences": 4,
        })
        self.assertEqual(entry["tags"], tags)
        self.assertEqual(self.project.ranker._tagged_texts, ["Ana Sözü bir."])
        self.assertIn("ana", self.project.known_words)
        self.assertEqual(len(self.registry.saved), 1)
        self.assertEqual(self.registry.saved[0], self.project.tagged_data)

    def test_curated_entry_falls_back_to_annotation_tags(self):
        tags = [
            {
                "left_pos": 0,
                "right_pos": 7,
                "type": "romanism",
                "candidates": [],
            }
        ]
        payload = {
            "action": "ANNOTATION_UPDATED",
            "annotation": {
                "tags": tags,
                "result": [
                    {
                        "from_name": "curated",
                        "value": {"text": ["İkinci cümle."]},
                    },
                    {
                        "from_name": "status",
                        "value": {"choices": ["Accepted"]},
                    },
                ],
            },
            "task": {
                "id": 8,
                "data": {"raw_text": "İkinci cümle."},
            },
        }

        self._post(payload)

        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertEqual(
            self.project.tagged_data[0]["corrected"], "İkinci cümle."
        )
        self.assertEqual(self.project.tagged_data[0]["tags"], tags)

    def test_rejected_entry_has_no_tags(self):
        tags = [
            {
                "left_pos": 0,
                "right_pos": 6,
                "type": "romanism",
                "candidates": [],
            }
        ]
        payload = {
            "action": "ANNOTATION_CREATED",
            "annotation": {
                "result": [
                    {
                        "from_name": "status",
                        "value": {"choices": ["Rejected"]},
                    }
                ]
            },
            "task": {
                "id": 9,
                "data": {
                    "raw_text": "Reddet.",
                    "file_name": "book.pdf",
                    "relative_path": "book.pdf",
                    "page_nr": 3,
                    "sentence_index": 2,
                    "total_sentences": 5,
                    "tags": tags,
                },
            },
        }

        self._post(payload)

        self.assertEqual(len(self.project.tagged_data), 1)
        entry = self.project.tagged_data[0]
        self.assertEqual(entry["original"], "Reddet.")
        self.assertIsNone(entry["corrected"])
        self.assertTrue(entry["rejected"])
        self.assertEqual(entry["source"], {
            "file_name": "book.pdf",
            "relative_path": "book.pdf",
            "page_nr": 3,
            "sentence_index": 2,
            "total_sentences": 5,
        })
        self.assertNotIn("tags", entry)
        self.assertEqual(self.project.ranker._tagged_texts, [])
        self.assertEqual(self.project.known_words, set())


class _FakeMorfessor:
    def viterbi_segment(self, word):
        return ([word], None)


class _FakeKlm:
    def __init__(self, values):
        self.values = values

    def perplexity(self, text):
        if text not in self.values:
            raise RuntimeError("unknown token")
        return self.values[text]


class WordPerplexityHelperTests(unittest.TestCase):
    def test_word_perplexities_orders_words_and_scores(self):
        ranker = types.SimpleNamespace(
            _tokenizer="morph",
            _morfessor=_FakeMorfessor(),
            _klm_morph=_FakeKlm({"this <w>": 2.5, "is <w>": 3.0}),
        )

        entries = handlers._word_perplexities("this is fail", ranker)

        self.assertEqual([e["word"] for e in entries], ["this", "is", "fail"])
        self.assertEqual([e["perplexity"] for e in entries], [2.5, 3.0, None])
        self.assertEqual(entries[0]["tokenized"], "this <w>")

    def test_missing_model_returns_none_scores(self):
        ranker = types.SimpleNamespace(_tokenizer="morph")
        entries = handlers._word_perplexities("a b", ranker)

        self.assertEqual([e["word"] for e in entries], ["a", "b"])
        self.assertEqual([e["perplexity"] for e in entries], [None, None])


class FormatWordPerplexitiesTests(unittest.TestCase):
    def test_compact_map_and_missing_scores(self):
        formatted = handlers.format_word_perplexities([
            {"word": "a", "perplexity": 1.2},
            {"word": "long", "perplexity": None},
        ])

        self.assertEqual(formatted, "a=1.20, long=?")


class PredictPerplexityLoggingTests(unittest.TestCase):
    def test_logs_sentence_and_word_perplexities(self):
        project = _FakeProject()
        project.ranker = types.SimpleNamespace(
            score_sentence=lambda text, known: 0.5,
        )
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "DEBUG_WORD_PERPLEXITY", True), \
             mock.patch.object(handlers, "_word_perplexities", return_value=[
                 {"word": "this", "perplexity": 2.5},
                 {"word": "is", "perplexity": None},
             ]), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value), \
             mock.patch.object(handlers.logger, "info") as log:
            with app.test_request_context(
                json={"tasks": [{"data": {"raw_text": "this is"}}]}
            ):
                response = handlers.handle_predict("Demo")

        self.assertEqual(response["results"][0]["score"], 0.5)
        logged = [call.args for call in log.call_args_list]
        self.assertTrue(any("predict sentence" in args[0] for args in logged))
        self.assertTrue(any("predict score" in args[0] for args in logged))
        self.assertTrue(any("word perplexity" in args[0] for args in logged))
        self.assertTrue(any(
            args[0] == "[%s] word perplexity: %s"
            and args[2] == "this=2.50, is=?"
            for args in logged
        ))


if __name__ == "__main__":
    unittest.main()
