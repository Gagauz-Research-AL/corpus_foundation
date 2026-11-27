import json
import os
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


from ranker_server_files import config as ranker_config
from ranker_server_files import dispatch, handlers, manual_corpus, project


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
    def test_load_does_not_migrate_existing_duplicate_keys(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]
        manual = [
            _manual_entry(corrected="First."),
            _manual_entry(corrected="Second."),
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
                    self.addCleanup(loaded.manual_corpus.close)

        self.assertEqual(loaded.tagged_data, manual)
        self.assertEqual(loaded.ranker._tagged_texts, ["First.", "Second."])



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
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manual_path = Path(self.tmp.name) / "manual_tagged_corpus.json"
        self.project.manual_corpus = manual_corpus.ManualCorpusStore(
            self.project, self.manual_path, self.project.tagged_data,
        )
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

    def test_missing_coordinates_return_400_without_mutation(self):
        payload = {
            "action": "ANNOTATION_CREATED",
            "annotation": {
                "result": [
                    {
                        "from_name": "curated",
                        "value": {"text": ["Ana Sözü bir."]},
                    }
                ]
            },
            "task": {
                "id": 7,
                "data": {"raw_text": "Ana Sözü bir."},
            },
        }

        response = self._post(payload)

        self.assertEqual(response[1], 400)
        self.assertEqual(self.project.tagged_data, [])
        self.assertEqual(self.project.known_words, set())
        self.assertEqual(self.project.annotated_ids, set())
        self.assertFalse(self.manual_path.exists())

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
        self.assertEqual(
            json.loads(self.manual_path.read_text(encoding="utf-8")),
            self.project.tagged_data,
        )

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
                "data": {
                    "raw_text": "İkinci cümle.",
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 2,
                    "total_sentences": 4,
                },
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


def _manual_entry(corrected="Ana Sözü bir.", rejected=False,
                  file_name="book.pdf", relative_path="nested/book.pdf",
                  page_nr=2, sentence_index=1):
    return {
        "original": "Ana Sözü bir.",
        "corrected": corrected,
        "rejected": rejected,
        "author": "annotator",
        "source": {
            "file_name": file_name,
            "relative_path": relative_path,
            "page_nr": page_nr,
            "sentence_index": sentence_index,
            "total_sentences": 4,
        },
        "tags": [],
    }


class _FakeTimer:
    def __init__(self, interval, callback):
        self.interval = interval
        self.callback = callback
        self.started = False
        self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


class _FakeTimerFactory:
    def __init__(self):
        self.timers = []

    def __call__(self, interval, callback):
        timer = _FakeTimer(interval, callback)
        self.timers.append(timer)
        return timer


class ManualCorpusIdentityTests(unittest.TestCase):
    def test_identity_normalizes_strings_and_numeric_coordinates(self):
        self.assertEqual(
            manual_corpus.require_identity_key({
                "file_name": " book.pdf ",
                "relative_path": " nested/book.pdf ",
                "page_nr": "02",
                "sentence_index": 3,
            }),
            ("book.pdf", "nested/book.pdf", "2", "3"),
        )

    def test_identity_rejects_missing_empty_and_non_numeric_coordinates(self):
        valid = {
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 1,
        }
        cases = [
            {**valid, "file_name": ""},
            {**valid, "relative_path": ""},
            {**valid, "page_nr": None},
            {**valid, "page_nr": True},
            {**valid, "page_nr": "two"},
            {**valid, "sentence_index": "1.5"},
            {key: value for key, value in valid.items() if key != "relative_path"},
        ]
        for source in cases:
            with self.subTest(source=source):
                with self.assertRaises(manual_corpus.InvalidManualCorpusRecord):
                    manual_corpus.require_identity_key(source)
                self.assertIsNone(manual_corpus.identity_key({"source": source}))


class ManualCorpusStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "manual_tagged_corpus.json"
        self.project = _FakeProject()

    def _store(self, **kwargs):
        store = manual_corpus.ManualCorpusStore(
            self.project, self.path, self.project.tagged_data, **kwargs,
        )
        self.addCleanup(store.close)
        return store

    def test_upsert_replaces_approve_reject_transitions_and_refreshes_caches(self):
        store = self._store()

        store.upsert(_manual_entry(corrected="First sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertEqual(self.project.ranker._tagged_texts, ["First sentence."])
        self.assertIn("first", self.project.known_words)

        store.upsert(_manual_entry(corrected="Second sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertEqual(self.project.tagged_data[0]["corrected"], "Second sentence.")
        self.assertEqual(self.project.ranker._tagged_texts, ["Second sentence."])
        self.assertNotIn("first", self.project.known_words)
        self.assertIn("second", self.project.known_words)

        store.upsert(_manual_entry(corrected=None, rejected=True))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertTrue(self.project.tagged_data[0]["rejected"])
        self.assertEqual(self.project.ranker._tagged_texts, [])
        self.assertEqual(self.project.known_words, set())

        store.upsert(_manual_entry(corrected="Third sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertFalse(self.project.tagged_data[0]["rejected"])
        self.assertEqual(self.project.ranker._tagged_texts, ["Third sentence."])
        self.assertEqual(self.project.known_words, {"third", "sentence"})

        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk, self.project.tagged_data)
        self.assertEqual(
            sorted(path.name for path in Path(self.tmp.name).iterdir()),
            [self.path.name],
        )

    def test_upsert_replaces_all_matching_duplicates_but_leaves_other_keys(self):
        duplicate_one = _manual_entry(corrected="Old one.")
        duplicate_two = _manual_entry(corrected="Old two.")
        other = _manual_entry(
            corrected="Other.", file_name="other.pdf", sentence_index=9,
        )
        self.project.tagged_data.extend([duplicate_one, other, duplicate_two])
        store = self._store()

        replacement = _manual_entry(corrected="Replacement.")
        store.upsert(replacement)

        self.assertEqual(len(self.project.tagged_data), 2)
        self.assertEqual(
            [entry["corrected"] for entry in self.project.tagged_data],
            ["Other.", "Replacement."],
        )
        self.assertEqual(self.project.ranker._tagged_texts, ["Other.", "Replacement."])
        self.assertNotIn("old", self.project.known_words)

    def test_invalid_incoming_record_does_not_mutate_memory_or_disk(self):
        store = self._store()
        before = list(self.project.tagged_data)

        with self.assertRaises(manual_corpus.InvalidManualCorpusRecord):
            store.upsert({
                "original": "Missing coordinates.",
                "corrected": "Missing coordinates.",
                "rejected": False,
                "author": "annotator",
                "source": {"file_name": "book.pdf"},
            })

        self.assertEqual(self.project.tagged_data, before)
        self.assertEqual(self.project.known_words, set())
        self.assertFalse(self.path.exists())

    def test_failed_immediate_write_does_not_mutate_memory_or_caches(self):
        store = self._store()

        with mock.patch.object(
            manual_corpus, "atomic_write_json", side_effect=OSError("disk full"),
        ):
            with self.assertRaises(OSError):
                store.upsert(_manual_entry(corrected="First sentence."))

        self.assertEqual(self.project.tagged_data, [])
        self.assertEqual(self.project.known_words, set())
        self.assertEqual(self.project.ranker._tagged_texts, [])

    def test_buffered_mode_acks_in_memory_then_flushes_on_fixed_tick(self):
        factory = _FakeTimerFactory()
        store = self._store(
            buffered_mode=True, flush_seconds=7, timer_factory=factory,
        )

        store.upsert(_manual_entry(corrected="First sentence."))

        self.assertFalse(self.path.exists())
        self.assertEqual(len(factory.timers), 1)
        self.assertEqual(factory.timers[0].interval, 7)
        self.assertTrue(factory.timers[0].started)
        self.assertTrue(store._flusher.hasPendingChanges)
        self.assertEqual(self.project.ranker._tagged_texts, ["First sentence."])

        factory.timers[0].callback()

        self.assertTrue(self.path.exists())
        self.assertFalse(store._flusher.hasPendingChanges)
        self.assertEqual(len(factory.timers), 2)
        self.assertTrue(factory.timers[1].started)

        with mock.patch.object(manual_corpus, "atomic_write_json") as write:
            factory.timers[1].callback()
        write.assert_not_called()
        self.assertEqual(len(factory.timers), 3)

        store.close()
        self.assertTrue(factory.timers[2].cancelled)

    def test_buffered_close_flushes_pending_changes(self):
        factory = _FakeTimerFactory()
        store = self._store(
            buffered_mode=True, flush_seconds=7, timer_factory=factory,
        )
        store.upsert(_manual_entry(corrected="Pending sentence."))

        store.close()

        self.assertTrue(self.path.exists())
        self.assertTrue(factory.timers[0].cancelled)
        self.assertFalse(store._flusher.hasPendingChanges)
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8")),
            self.project.tagged_data,
        )

    def test_failed_buffered_flush_keeps_changes_pending_for_retry(self):
        factory = _FakeTimerFactory()
        store = self._store(
            buffered_mode=True, flush_seconds=7, timer_factory=factory,
        )
        store.upsert(_manual_entry(corrected="Pending sentence."))

        with mock.patch.object(
            manual_corpus, "atomic_write_json", side_effect=OSError("disk full"),
        ):
            with self.assertLogs(manual_corpus.logger, level="ERROR"):
                factory.timers[0].callback()

        self.assertTrue(store._flusher.hasPendingChanges)
        self.assertEqual(len(factory.timers), 2)
        self.assertFalse(self.path.exists())

        factory.timers[1].callback()
        self.assertFalse(store._flusher.hasPendingChanges)
        self.assertTrue(self.path.exists())
        store.close()


class ManualCorpusConfigTests(unittest.TestCase):
    def test_bool_env_parser_accepts_explicit_values_and_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(ranker_config._parse_bool_env("MODE", False))
        for raw in ("1", "true", "YES", "on"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"MODE": raw}, clear=True):
                    self.assertTrue(ranker_config._parse_bool_env("MODE", False))
        for raw in ("0", "false", "NO", "off"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"MODE": raw}, clear=True):
                    self.assertFalse(ranker_config._parse_bool_env("MODE", True))

    def test_bool_env_parser_rejects_invalid_values(self):
        for raw in ("", "maybe", "2"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"MODE": raw}, clear=True):
                    with self.assertRaises(ValueError):
                        ranker_config._parse_bool_env("MODE", False)

    def test_positive_int_env_parser_rejects_invalid_values(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ranker_config._parse_positive_int_env("SECONDS", 60), 60)
        with mock.patch.dict(os.environ, {"SECONDS": "15"}, clear=True):
            self.assertEqual(ranker_config._parse_positive_int_env("SECONDS", 60), 15)
        for raw in ("", "0", "-1", "1.5", "abc"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"SECONDS": raw}, clear=True):
                    with self.assertRaises(ValueError):
                        ranker_config._parse_positive_int_env("SECONDS", 60)




class PushAutoSetupTests(unittest.TestCase):
    def _project(self, ls_project_id=None):
        project = _FakeProject()
        project.config["ls_project_id"] = ls_project_id
        project._dispatched_indices = set()
        project._sentences = [{"index": 0, "text": "Ana Sözü bir."}]
        return project

    def test_push_without_setup_configures_project_then_pushes(self):
        project = self._project()
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "sync_dispatched") as sync,              mock.patch.object(handlers, "dispatch_batch") as dispatch,              mock.patch.object(handlers, "get_next_batch", return_value=[
                 {"idx": 0, "score": 1.0},
             ]) as next_batch,              mock.patch.object(handlers, "build_ls_tasks", return_value=[
                 {"data": {"raw_text": "Ana Sözü bir."}},
             ]),              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response["result"], "ok")
        self.assertEqual(project.config["ls_project_id"], "1")
        self.assertTrue(project.config["created_at"])
        sync.assert_called_once_with(project)
        dispatch.assert_not_called()
        next_batch.assert_called_once_with(project, 1)
        import_tasks.assert_called_once_with(
            id=1, request=[{"data": {"raw_text": "Ana Sözü bir."}}],
        )
        self.assertEqual(project._dispatched_indices, {0})

    def test_push_without_setup_returns_push_error_when_project_id_missing(self):
        project = self._project()
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "sync_dispatched"),              mock.patch.object(handlers, "dispatch_batch") as dispatch,              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response[1], 400)
        self.assertEqual(response[0]["result"], "error")
        self.assertEqual(response[0]["message"], "No LS project ID configured")
        self.assertIsNone(project.config["ls_project_id"])
        dispatch.assert_not_called()
        import_tasks.assert_not_called()

    def test_push_with_existing_setup_does_not_reconfigure(self):
        project = self._project(ls_project_id="7")
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "sync_dispatched") as sync,              mock.patch.object(handlers, "_configure_project") as configure,              mock.patch.object(handlers, "get_next_batch", return_value=[
                 {"idx": 0, "score": 1.0},
             ]),              mock.patch.object(handlers, "build_ls_tasks", return_value=[
                 {"data": {"raw_text": "Ana Sözü bir."}},
             ]),              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response["result"], "ok")
        configure.assert_not_called()
        sync.assert_called_once_with(project)
        import_tasks.assert_called_once()
        self.assertEqual(import_tasks.call_args.kwargs["id"], 7)




if __name__ == "__main__":
    unittest.main()
