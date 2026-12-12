import copy
import io
import json
import math
import os
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_AUTHOR = {
    "author_id": "user-annotator",
    "author_username": "annotator",
}


# The ranker tests must stay fast and isolated. The server modules import the
# model stack (kenlm/morfessor/sentencepiece) and Flask/SDK at import time, so
# provide light stand-ins when those optional runtime packages are absent.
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


from ranker_server_files import background, config as ranker_config
from ranker_server_files import (
    dispatch,
    dispatch_tx,
    dispatch_tx_manager,
    dispatch_tx_sqlite,
    handlers,
    manual_corpus,
    project,
    proper_name_bank,
    tag_candidates,
)
from ranker_server_files.nlp.scorer import novelty_fallback_score
from ranker_server_files.nlp.sentence_ranker import SentenceRanker
from ranker_server_files.nlp import sentence_ranker as sentence_ranker_module
from ranker_server_files.nlp.utils import (
    TOKENIZATION_VERSION,
    TOKENIZATION_VERSION_FILE,
)


class _FakeRanker:
    def __init__(self, *args, **kwargs):
        self._tagged_texts = []
        self.train_count = 0
        self.trained_texts = []
        self.trained_approved = []
        self.trained_phase = None
        self._has_trained_pair = False
        self.clear_count = 0
        self.load_persisted_calls = 0

    def load_persisted_models(self):
        self.load_persisted_calls += 1
        return False

    def _train_models(self, texts=None):
        self.train_count += 1
        self.trained_texts = list(self._tagged_texts if texts is None else texts)
        self.trained_phase = "legacy"

    def has_trained_pair(self):
        return self._has_trained_pair

    def _train_bootstrap(self, tokenizer_texts, approved_texts):
        self.train_count += 1
        self.trained_texts = list(tokenizer_texts)
        self.trained_approved = list(approved_texts)
        self.trained_phase = "bootstrap"
        self._has_trained_pair = bool(approved_texts)

    def _train_approved_only(self, tokenizer_texts, approved_texts):
        self.train_count += 1
        self.trained_texts = list(tokenizer_texts)
        self.trained_approved = list(approved_texts)
        self.trained_phase = "approved_only"
        self._has_trained_pair = bool(approved_texts)

    def _clear_selected_models(self):
        self.clear_count += 1
        self._has_trained_pair = False


class LoadOrCreateTests(unittest.TestCase):
    def setUp(self):
        self._start_patcher = mock.patch.object(background, "start_background_rebuild")
        self.start_background_rebuild = self._start_patcher.start()
        self.addCleanup(self._start_patcher.stop)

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
                    "tags": [
                        {
                            "left_pos": 0,
                            "right_pos": 6,
                            "type": "proper-name",
                            "candidates": [],
                        }
                    ],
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
        self.assertEqual(sentences[0]["data"]["custom"], {"source": "v2"})

        self.assertEqual(sentences[1]["index"], 1)
        self.assertEqual(sentences[1]["text"], "İkinci cümle.")
        self.assertEqual(sentences[1]["data"], tasks[2]["data"])
        self.assertEqual(
            sentences[1]["data"]["tags"],
            [{
                "left_pos": 0,
                "right_pos": 6,
                "type": "proper-name",
                "candidates": [],
            }],
        )

        self.assertEqual(sentences[2]["index"], 2)
        self.assertEqual(sentences[2]["text"], "Üçüncü.")
        self.assertEqual(sentences[2]["data"], tasks[3]["data"])

    def test_load_skips_duplicate_raw_text_and_renumbers(self):
        tasks = [
            {
                "data": {
                    "raw_text": "Ana Sözü bir.",
                    "file_name": "book.pdf",
                    "sentence_index": 1,
                }
            },
            {
                "data": {
                    "raw_text": "  Ana Sözü bir.  ",
                    "file_name": "other.pdf",
                    "sentence_index": 2,
                }
            },
            {
                "data": {
                    "raw_text": "İkinci cümle.",
                    "file_name": "book.pdf",
                    "sentence_index": 3,
                }
            },
            {
                "data": {
                    "raw_text": "   ",
                    "file_name": "book.pdf",
                    "sentence_index": 4,
                }
            },
            {
                "data": {
                    "raw_text": "İkinci cümle.",
                    "file_name": "other.pdf",
                    "sentence_index": 5,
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
        self.assertEqual(len(sentences), 2)
        self.assertEqual(sentences[0]["index"], 0)
        self.assertEqual(sentences[0]["text"], "Ana Sözü bir.")
        self.assertEqual(sentences[0]["file_name"], "book.pdf")
        self.assertEqual(sentences[0]["sentence_index"], 1)
        self.assertEqual(sentences[1]["index"], 1)
        self.assertEqual(sentences[1]["text"], "İkinci cümle.")
        self.assertEqual(sentences[1]["file_name"], "book.pdf")
        self.assertEqual(sentences[1]["sentence_index"], 3)

    def test_load_rejects_legacy_underlines(self):
        tasks = [{"data": {
            "raw_text": "İkinci cümle.",
            "underlines": [{"word": "İkinci", "type": "proper-name"}],
        }}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with self.assertLogs(
                "ranker_server_files.tag_candidates", level="ERROR",
            ) as captured:
                with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                    with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                        with self.assertRaises(tag_candidates.MalformedTagError):
                            project.ProjectRegistry().load_or_create("Demo")

        self.assertIn("underlines", "\n".join(captured.output))

    def test_load_rejects_word_only_tags(self):
        tasks = [{"data": {
            "raw_text": "İkinci cümle.",
            "tags": [{"word": "İkinci", "type": "proper-name"}],
        }}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with self.assertLogs(
                "ranker_server_files.tag_candidates", level="ERROR",
            ) as captured:
                with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                    with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                        with self.assertRaises(tag_candidates.MalformedTagError):
                            project.ProjectRegistry().load_or_create("Demo")

        self.assertIn("left_pos", "\n".join(captured.output))

    def test_load_fails_loudly_for_unmatched_approved_entries(self):
        tasks = [{"data": {
            "raw_text": "Import one.",
            **_sentence("book.pdf", "nested/book.pdf", 2, 1),
        }}]
        manual = [{
            "original": "Other.",
            "corrected": "Other.",
            "rejected": False,
            "author": _AUTHOR,
            "source": _sentence("book.pdf", "nested/book.pdf", 2, 99),
        }]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )
            _write_manual_db(project_dir, manual)

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    with self.assertRaises(manual_corpus.UnmatchedApprovedSentence):
                        project.ProjectRegistry().load_or_create("Demo")

    def test_loads_manual_entries_from_sqlite_and_ignores_legacy_json(self):
        tasks = [{"data": {
            "raw_text": "Ana Sözü bir.",
            **_sentence("book.pdf", "book.pdf", 2, 1),
        }}]
        manual = [
            {
                "original": "Ana Sözü bir.",
                "corrected": "Ana Sözü bir.",
                "rejected": False,
                "author": _AUTHOR,
                "source": {
                    **_sentence("book.pdf", "book.pdf", 2, 1),
                    "total_sentences": 4,
                },
                "tags": [],
            },
            {
                "original": "Reddet.",
                "corrected": None,
                "rejected": True,
                "author": _AUTHOR,
                "source": {
                    **_sentence("book.pdf", "book.pdf", 2, 2),
                    "total_sentences": 4,
                },
            },
        ]
        legacy = [{
            "original": "Legacy.",
            "corrected": "Legacy words here.",
            "rejected": False,
            "author": _AUTHOR,
            "source": {
                **_sentence("legacy.pdf", "legacy.pdf", 1, 1),
                "total_sentences": 1,
            },
        }]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )
            (project_dir / "manual_tagged_corpus.json").write_text(
                json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
            )
            _write_manual_db(project_dir, manual)

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")
                    self.addCleanup(loaded.manual_corpus.close)

        self.assertEqual(loaded.tagged_data, manual)
        self.assertIn("ana", loaded.known_words)
        self.assertNotIn("legacy", loaded.known_words)
        self.assertEqual(loaded.ranker._tagged_texts, ["Ana Sözü bir."])

    def test_loads_validated_proper_names_cache_from_sqlite(self):
        tasks = [{"data": {
            "raw_text": "Gagauz-Eli.",
            **_sentence("book.pdf", "nested/book.pdf", 2, 1),
        }}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )
            bank = proper_name_bank.ValidatedProperNameBank(
                project_dir / "validated_proper_names.sqlite3",
            )
            bank.initialize()
            bank.replace_for_identity(
                _sentence("book.pdf", "nested/book.pdf", 2, 1),
                {"Gagauz-Eli"},
                _AUTHOR,
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")
                    self.addCleanup(loaded.manual_corpus.close)

        self.assertEqual(
            loaded.validated_proper_names_path,
            str(project_dir / "validated_proper_names.sqlite3"),
        )
        self.assertEqual(loaded.validated_proper_names, {"Gagauz-Eli"})

    def test_load_uses_latest_sqlite_upsert_for_duplicate_keys(self):
        tasks = [{"data": {
            "raw_text": "Ana Sözü bir.",
            **_sentence("book.pdf", "nested/book.pdf", 2, 1),
        }}]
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
            _write_manual_db(project_dir, manual)

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")
                    self.addCleanup(loaded.manual_corpus.close)

        self.assertEqual(loaded.tagged_data, [_manual_entry(corrected="Second.")])
        self.assertEqual(loaded.ranker._tagged_texts, ["Second."])

    def test_find_by_ls_project_id_loads_matching_project(self):
        tasks = [{"data": {
            "raw_text": "Ana Sözü bir.",
            **_sentence("book.pdf", "book.pdf", 2, 1),
        }}]

        with tempfile.TemporaryDirectory() as tmp:
            for name, ls_id in (("First", 11), ("Second", 22)):
                project_dir = Path(tmp) / name
                project_dir.mkdir()
                (project_dir / "import.json").write_text(
                    json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
                )
                (project_dir / "config.json").write_text(
                    json.dumps({"ls_project_id": ls_id}), encoding="utf-8"
                )
            config_only = Path(tmp) / "ConfigOnly"
            config_only.mkdir()
            (config_only / "config.json").write_text(
                json.dumps({"ls_project_id": 33}), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    registry = project.ProjectRegistry()
                    loaded = registry.find_by_ls_project_id(22)
                    self.assertIsNone(registry.find_by_ls_project_id(33))
                    self.assertIsNone(registry.find_by_ls_project_id(99))
                    loaded.manual_corpus.close()

        self.assertEqual(loaded.name, "Second")
        self.assertEqual(str(loaded.config["ls_project_id"]), "22")

    def test_new_project_starts_with_empty_retrain_marker(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    loaded = project.ProjectRegistry().load_or_create("Demo")

        self.assertEqual(loaded.dataset_revision, 0)
        self.assertEqual(loaded.trained_revision, 0)
        self.assertFalse(loaded.needs_retrain)
        self.assertNotIn("_dataset_revision", loaded.config)
        self.assertNotIn("_trained_revision", loaded.config)


    def test_initial_training_starts_once_after_project_is_initialized(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                with mock.patch.object(project, "SentenceRanker", _FakeRanker):
                    registry = project.ProjectRegistry()
                    loaded = registry.load_or_create("Demo")
                    loaded_again = registry.load_or_create("Demo")

        self.assertIs(loaded, loaded_again)
        self.start_background_rebuild.assert_called_once_with(loaded)
        self.assertEqual(loaded.ranker.load_persisted_calls, 1)
        self.assertTrue(loaded._initial_training_started)
        self.assertFalse(loaded.begin_initial_training())

    def test_project_passes_configured_tokenizer_to_ranker(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp), \
                    mock.patch.object(project, "RANKER_TOKENIZER", "spm"), \
                    mock.patch.object(project, "SentenceRanker") as ranker_cls:
                ranker_cls.return_value = _FakeRanker()
                project.ProjectRegistry().load_or_create("Demo")

        self.assertEqual(ranker_cls.call_args.kwargs["tokenizer"], "spm")

    def test_before_initial_training_scoring_uses_novelty_then_formula(self):
        tasks = [{"data": {"raw_text": "Ana Sözü bir."}}]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks, ensure_ascii=False), encoding="utf-8"
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp):
                loaded = project.ProjectRegistry().load_or_create("Demo")

        ranker = loaded.ranker
        self.assertFalse(ranker._use_perplexity)
        self.assertEqual(ranker.score_sentence("Ana Sözü bir.", set()), 0.75)

        ranker._use_perplexity = True
        ranker._morfessor = _FakeMorfessor()
        ranker._klm_morph = _FakeKlm({"Ana <w> Sözü <w> bir <w>": 10.0})
        expected = (0.7 * math.log(10.0) + 0.3 * 3) / 100.0
        self.assertAlmostEqual(
            ranker.score_sentence("Ana Sözü bir.", set()), expected,
        )

    def test_tokenizer_and_approved_corpora_are_split(self):
        state = project.ProjectState("Demo")
        state._sentences = [
            {
                "text": "Import one x.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 1,
            },
            {
                "text": "Rejected import two.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 2,
            },
            {
                "text": "Third import.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 3,
            },
            {
                "text": "   ",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 4,
            },
        ]
        state.tagged_data = [
            {
                "corrected": "Corrected one.",
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                },
            },
            {
                "corrected": "Rejected override must be ignored.",
                "rejected": True,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 2,
                },
            },
            {
                "corrected": "Approved third.",
                "rejected": False,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 3,
                },
            },
            {
                "corrected": "   ",
                "rejected": False,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 4,
                },
            },
        ]

        self.assertEqual(
            state.tokenizer_texts(),
            [
                "Corrected one.",
                "Approved third.",
            ],
        )
        self.assertEqual(
            state.approved_texts(),
            ["Corrected one.", "Approved third."],
        )
        self.assertTrue(state.all_import_reviewed())

    def test_tokenizer_corpus_keeps_unreviewed_imports(self):
        state = project.ProjectState("Demo")
        state._sentences = [{
            "text": "Unreviewed import.",
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 1,
        }]

        self.assertEqual(state.tokenizer_texts(), ["Unreviewed import."])

    def test_unmatched_approved_entries_raise_before_training(self):
        state = project.ProjectState("Demo")
        state._sentences = [{
            "text": "Import.",
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 1,
        }]
        state.tagged_data = [{
            "corrected": "Extra correction.",
            "rejected": False,
            "source": {
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 9,
                "sentence_index": 1,
            },
        }]

        with self.assertRaises(manual_corpus.UnmatchedApprovedSentence):
            state.validate_approved_entries()
        self.assertFalse(state.all_import_reviewed())


def _canonical_tag(text, word, tag_type, candidates=None):
    left_pos = text.index(word)
    return {
        "left_pos": left_pos,
        "right_pos": left_pos + len(word),
        "type": tag_type,
        "candidates": [] if candidates is None else list(candidates),
    }


class TagCandidateTests(unittest.TestCase):
    def test_romanism_appends_deromanised_candidate_without_mutation(self):
        text = "Ședința"
        tags = [_canonical_tag(text, text, "romanism")]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})

        self.assertEqual(enriched[0]["candidates"], ["Şedinţa"])
        self.assertEqual(tags[0]["candidates"], [])
        self.assertIsNot(enriched, tags)
        self.assertIsNot(enriched[0], tags[0])

    def test_hyphenised_appends_dehyphenated_candidate(self):
        text = "premyer-minis-tru"
        tags = [_canonical_tag(text, text, "hyphenised")]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})

        self.assertEqual(enriched[0]["candidates"], ["premyerministru"])

    def test_multi_variant_preserves_existing_and_dedupes(self):
        text = "foo-bar"
        cases = (
            ([], ["foobar"]),
            (["existing"], ["existing", "foobar"]),
            (["foobar"], ["foobar"]),
        )

        for candidates, expected in cases:
            with self.subTest(candidates=candidates):
                tags = [_canonical_tag(
                    text, text, "hyphenated-multi-variant", candidates,
                )]
                enriched = tag_candidates.enrich_tags(
                    text, tags, {"project": "Demo"},
                )
                self.assertEqual(enriched[0]["candidates"], expected)

    def test_reduplication_gets_no_naive_candidate(self):
        text = "bir-bir"
        tags = [_canonical_tag(
            text, text, "hyphenised-reduplication", ["existing"],
        )]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})

        self.assertEqual(enriched[0]["candidates"], ["existing"])

    def test_exact_span_collision_produces_own_and_combined_only(self):
        text = "Ședin-ța"
        tags = [
            _canonical_tag(text, text, "romanism"),
            _canonical_tag(text, text, "hyphenised"),
        ]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})
        by_type = {tag["type"]: tag for tag in enriched}

        self.assertEqual(
            by_type["romanism"]["candidates"], ["Şedin-ţa", "Şedinţa"],
        )
        self.assertEqual(
            by_type["hyphenised"]["candidates"], ["Ședința", "Şedinţa"],
        )

    def test_proper_tags_get_deromanised_and_dehyphenated_candidates(self):
        cases = (
            (
                "GAV-RİLİȚAnın",
                ["GAV-RİLİŢAnın", "GAVRİLİȚAnın", "GAVRİLİŢAnın"],
            ),
            ("KA-RANFİL", ["KARANFİL"]),
        )

        for tag_type in ("proper-name", "proper-term"):
            for text, expected in cases:
                with self.subTest(tag_type=tag_type, text=text):
                    tags = [_canonical_tag(text, text, tag_type)]
                    enriched = tag_candidates.enrich_tags(
                        text, tags, {"project": "Demo"},
                    )
                    self.assertEqual(enriched[0]["candidates"], expected)

    def test_non_word_tags_are_not_transformed(self):
        text = "http://a-b.com 022 28-18-04 x-y@a-b.com"
        tags = [
            _canonical_tag(text, "http://a-b.com", "url"),
            _canonical_tag(text, "022 28-18-04", "phone"),
            _canonical_tag(text, "x-y@a-b.com", "email"),
        ]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})

        self.assertEqual(
            [tag["candidates"] for tag in enriched], [[], [], []],
        )

    def test_partial_overlap_does_not_combine(self):
        text = "Ședin-ța"
        tags = [
            _canonical_tag(text, "Ședin-ț", "romanism"),
            _canonical_tag(text, "Ședin-ța", "hyphenised"),
        ]

        enriched = tag_candidates.enrich_tags(text, tags, {"project": "Demo"})

        self.assertEqual(enriched[0]["candidates"], ["Şedin-ţ"])
        self.assertEqual(enriched[1]["candidates"], ["Ședința"])
        self.assertNotIn("Şedinţa", enriched[0]["candidates"])

    def test_validation_rejects_malformed_tags(self):
        cases = (
            ("non-object", ["not-a-tag"]),
            ("missing-type", [{"left_pos": 0, "right_pos": 1}]),
            ("empty-type", [{"left_pos": 0, "right_pos": 1, "type": ""}]),
            ("bool-left", [{
                "left_pos": True, "right_pos": 1, "type": "romanism",
            }]),
            ("non-int-left", [{
                "left_pos": "0", "right_pos": 1, "type": "romanism",
            }]),
            ("negative-left", [{
                "left_pos": -1, "right_pos": 1, "type": "romanism",
            }]),
            ("reversed-offsets", [{
                "left_pos": 2, "right_pos": 2, "type": "romanism",
            }]),
            ("out-of-range", [{
                "left_pos": 0, "right_pos": 4, "type": "romanism",
            }]),
            ("candidates-not-list", [{
                "left_pos": 0,
                "right_pos": 1,
                "type": "romanism",
                "candidates": "bad",
            }]),
            ("candidate-not-string", [{
                "left_pos": 0,
                "right_pos": 1,
                "type": "romanism",
                "candidates": [1],
            }]),
        )

        with self.assertLogs(
            "ranker_server_files.tag_candidates", level="ERROR",
        ):
            for name, tags in cases:
                with self.subTest(name=name):
                    with self.assertRaises(tag_candidates.MalformedTagError):
                        tag_candidates.validate_tags(
                            "abc", tags, {"project": "Demo"},
                        )

    def test_validation_rejects_non_list_tag_container(self):
        with self.assertLogs(
            "ranker_server_files.tag_candidates", level="ERROR",
        ):
            with self.assertRaises(tag_candidates.MalformedTagError):
                tag_candidates.validate_tags(
                    "abc", {"type": "romanism"}, {"project": "Demo"},
                )


class ValidatedProperNameBankTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "validated_proper_names.sqlite3"
        self.bank = proper_name_bank.ValidatedProperNameBank(self.path)
        self.bank.initialize()

    def _identity(self, sentence_index):
        return {
            "file_name": "book.pdf",
            "relative_path": "2014",
            "page_nr": 2,
            "sentence_index": sentence_index,
        }

    def test_replace_loads_exact_case_names_and_delete_removes_identity(self):
        identity = self._identity(1)
        self.bank.replace_for_identity(
            identity, {"Gagauz-Eli", "Gagauz-Eli", "Ştefan"}, _AUTHOR,
        )

        self.assertEqual(
            self.bank.names_for_identity(identity), ["Gagauz-Eli", "Ştefan"],
        )
        self.assertEqual(self.bank.load_names(), {"Gagauz-Eli", "Ştefan"})
        self.assertEqual(
            self.bank.delete_for_identity(identity), 2,
        )
        self.assertEqual(self.bank.load_names(), set())

        with sqlite3.connect(self.path) as connection:
            self.assertEqual(
                connection.execute("PRAGMA journal_mode").fetchone()[0], "wal",
            )

    def test_reapproval_replaces_only_that_identity(self):
        first = self._identity(1)
        second = self._identity(2)
        self.bank.replace_for_identity(first, {"Old-Name"}, _AUTHOR)
        self.bank.replace_for_identity(second, {"Other-Name"}, _AUTHOR)

        self.bank.replace_for_identity(first, {"New-Name"}, _AUTHOR)

        self.assertEqual(self.bank.names_for_identity(first), ["New-Name"])
        self.assertEqual(self.bank.names_for_identity(second), ["Other-Name"])
        self.assertEqual(
            self.bank.load_names(), {"New-Name", "Other-Name"},
        )

    def test_restart_reloads_names_from_sqlite(self):
        self.bank.replace_for_identity(
            self._identity(1), {"Gagauz-Eli"}, _AUTHOR,
        )

        restarted = proper_name_bank.ValidatedProperNameBank(self.path)
        restarted.initialize()

        self.assertEqual(restarted.load_names(), {"Gagauz-Eli"})


class SentenceRankerExplicitTextsTests(unittest.TestCase):
    def test_explicit_texts_are_used_and_models_are_rebuilt_each_time(self):
        class _Trainer:
            def __init__(self):
                self.calls = []
                self.count = 0

            def train(self, texts):
                self.calls.append(list(texts))
                self.count += 1
                return {
                    "sp": f"sp-{self.count}",
                    "klm": f"klm-{self.count}",
                }

        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="spm")
            trainer = _Trainer()
            ranker._trainer = trainer
            ranker._tagged_texts = ["stale cache"]

            ranker._train_models(["first corpus"])
            self.assertEqual(trainer.calls, [["first corpus"]])
            self.assertEqual((ranker._sp, ranker._klm), ("sp-1", "klm-1"))
            self.assertTrue(ranker._use_perplexity)

            ranker._train_models(["second corpus", "third corpus"])
            self.assertEqual(
                trainer.calls,
                [["first corpus"], ["second corpus", "third corpus"]],
            )
            self.assertEqual((ranker._sp, ranker._klm), ("sp-2", "klm-2"))
            self.assertEqual(ranker._tagged_texts, ["stale cache"])


class DispatchFallbackScoreTests(unittest.TestCase):
    def test_dispatch_fallback_matches_predict_and_is_bounded(self):
        project = types.SimpleNamespace(
            _cached_scores=[],
            _sentences=[
                {"index": 0, "text": "known"},
                {"index": 1, "text": "known new"},
                {"index": 2, "text": "known new words"},
            ],
            _dispatched_indices=set(),
            known_words={"known"},
        )

        batch = dispatch.get_next_batch(project, 3)

        self.assertEqual([entry["idx"] for entry in batch], [2, 1, 0])
        self.assertEqual(
            [entry["score"] for entry in batch],
            [
                novelty_fallback_score(2),
                novelty_fallback_score(1),
                novelty_fallback_score(0),
            ],
        )
        self.assertTrue(all(0.0 <= entry["score"] <= 1.0 for entry in batch))


class BuildLsTasksTests(unittest.TestCase):
    def test_reemits_tags_and_preserves_coordinates_and_predictions(self):
        first_tags = [
            {
                "left_pos": 0,
                "right_pos": 3,
                "type": "proper-term",
                "candidates": [],
            }
        ]
        data_tags = [
            {
                "left_pos": 0,
                "right_pos": 6,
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
                    "tags": first_tags,
                    "custom_field": "kept",
                },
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
        self.assertEqual(
            first["tags"], [{**first_tags[0], "source_word": "Ana"}],
        )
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
        self.assertEqual(
            second["tags"], [{**data_tags[0], "source_word": "İkinci"}],
        )
        self.assertEqual(tasks[1]["predictions"][0]["score"], 0.5)

        third = tasks[2]["data"]
        self.assertEqual(third["raw_text"], "Üçüncü.")
        self.assertEqual(third["relative_path"], "")
        self.assertEqual(third["file_line"], "book.pdf | page 3")
        self.assertEqual(third["page_line"], "sentence 5/5 (100%)")
        self.assertEqual(third["tags"], [])
        self.assertEqual(tasks[2]["predictions"][0]["score"], 0.1)

    def test_enriches_import_task_data_copy_without_mutating_it(self):
        text = "Ședința și premyer-minis-tru."
        source_tags = [
            _canonical_tag(text, "Ședința", "romanism"),
            _canonical_tag(text, "premyer-minis-tru", "hyphenised"),
        ]
        task_data = {
            "raw_text": text,
            "tags": source_tags,
            "custom_field": "kept",
        }
        sentences = [{
            "index": 0,
            "text": text,
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 3,
            "total": 4,
            "data": task_data,
        }]
        fake_project = types.SimpleNamespace(_sentences=sentences)

        tasks = dispatch.build_ls_tasks(
            fake_project, [{"idx": 0, "score": 1.0}],
        )

        enriched_tags = tasks[0]["data"]["tags"]
        self.assertEqual(
            enriched_tags[0]["candidates"], ["Şedinţa"],
        )
        self.assertEqual(
            enriched_tags[1]["candidates"], ["premyerministru"],
        )
        self.assertEqual(tasks[0]["data"]["custom_field"], "kept")
        self.assertEqual(task_data["tags"], source_tags)
        self.assertEqual(source_tags[0]["candidates"], [])

    def _build_task(self, text, tags, known_words=None, validated_names=None,
                    approved_forms=None):
        task_data = {"raw_text": text, "tags": tags}
        sentences = [{
            "index": 0,
            "text": text,
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 3,
            "total": 4,
            "data": task_data,
        }]
        fake_project = types.SimpleNamespace(
            _sentences=sentences,
            known_words=set(known_words or ()),
            approved_forms={
                key: set(values)
                for key, values in (approved_forms or {}).items()
            },
            validated_proper_names=set(validated_names or ()),
        )
        tasks = dispatch.build_ls_tasks(
            fake_project, [{"idx": 0, "score": 1.0}],
        )
        return tasks[0]["data"], task_data

    def test_known_combined_candidate_rewrites_and_emits_auto_tags(self):
        text = "Ședin-ța și x."
        later_left = text.index("x")
        source_tags = [
            _canonical_tag(text, "Ședin-ța", "hyphenised"),
            _canonical_tag(text, "Ședin-ța", "romanism"),
            {
                "left_pos": later_left,
                "right_pos": later_left + 1,
                "type": "proper-term",
                "candidates": [],
            },
        ]

        data, task_data = self._build_task(
            text, source_tags, {"şedinţa"},
        )

        self.assertEqual(data["raw_text"], "Şedinţa și x.")
        self.assertEqual(data["original"], text)
        self.assertTrue(data["autocorrected_by_ranker"])
        auto_types = {
            "deromanised-auto-ranker", "dehyphenised-auto-ranker",
        }
        auto_tags = [
            tag for tag in data["tags"] if tag["type"] in auto_types
        ]
        self.assertEqual({tag["type"] for tag in auto_tags}, auto_types)
        for tag in auto_tags:
            self.assertEqual((tag["left_pos"], tag["right_pos"]), (
                0, len("Şedinţa"),
            ))
            self.assertEqual(tag["source_word"], "Ședin-ța")
            self.assertIn("Ședin-ța", tag["candidates"])
        self.assertCountEqual(
            [tag["type"] for tag in data["tags"]],
            [
                "deromanised-auto-ranker",
                "dehyphenised-auto-ranker",
                "proper-term",
                "new-word",
            ],
        )
        later_tag = next(
            tag for tag in data["tags"] if tag["type"] == "proper-term"
        )
        self.assertEqual(later_tag["left_pos"], later_left - 1)
        self.assertEqual(task_data["tags"], source_tags)

    def test_multiple_rewrites_shift_all_later_tags_right_to_left(self):
        text = "Ședin-ța și premyer-ministru."
        second_left = text.index("premyer-ministru")
        source_tags = [
            _canonical_tag(text, "Ședin-ța", "hyphenised"),
            _canonical_tag(text, "Ședin-ța", "romanism"),
            _canonical_tag(text, "premyer-ministru", "hyphenised"),
            {
                "left_pos": len(text) - 1,
                "right_pos": len(text),
                "type": "proper-term",
                "candidates": [],
            },
        ]

        data, _ = self._build_task(
            text, source_tags, {"şedinţa", "premyerministru"},
        )

        expected = "Şedinţa și premyerministru."
        self.assertEqual(data["raw_text"], expected)
        self.assertTrue(data["autocorrected_by_ranker"])
        auto_types = {
            "deromanised-auto-ranker", "dehyphenised-auto-ranker",
        }
        auto_tags = [
            tag for tag in data["tags"] if tag["type"] in auto_types
        ]
        first_autos = [tag for tag in auto_tags if tag["left_pos"] == 0]
        second_auto = [tag for tag in auto_tags if tag["left_pos"] != 0]
        self.assertEqual(
            {tag["type"] for tag in first_autos}, auto_types,
        )
        for tag in first_autos:
            self.assertEqual(
                expected[tag["left_pos"]:tag["right_pos"]], "Şedinţa",
            )
        self.assertEqual(len(second_auto), 1)
        self.assertEqual(second_auto[0]["type"], "dehyphenised-auto-ranker")
        self.assertEqual(
            expected[
                second_auto[0]["left_pos"]:second_auto[0]["right_pos"]
            ],
            "premyerministru",
        )
        source_types = [tag["type"] for tag in data["tags"]]
        self.assertNotIn("hyphenised", source_types)
        self.assertNotIn("romanism", source_types)
        proper_term = next(
            tag for tag in data["tags"] if tag["type"] == "proper-term"
        )
        self.assertEqual(proper_term["left_pos"], len(expected) - 1)
        self.assertGreater(second_left, 0)

    def test_unknown_candidate_stays_a_suggestion(self):
        text = "premyer-ministru"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(text, tags, {"other"})

        self.assertEqual(data["raw_text"], text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertEqual(data["tags"][0]["candidates"], ["premyerministru"])

    def test_multiple_known_candidates_do_not_rewrite(self):
        text = "foo-bar"
        tags = [_canonical_tag(
            text, text, "hyphenised", ["foobar", "foo-baz"],
        )]

        data, _ = self._build_task(text, tags, {"foobar", "foo-baz"})

        self.assertEqual(data["raw_text"], text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertEqual(
            data["tags"][0]["candidates"], ["foobar", "foo-baz"],
        )

    def test_known_lookup_is_case_insensitive_and_preserves_candidate(self):
        text = "FOO-BAR"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(text, tags, {"foobar"})

        self.assertEqual(data["raw_text"], "FOOBAR")
        self.assertTrue(data["autocorrected_by_ranker"])

    def test_approved_unchanged_hyphenated_form_becomes_hyphenised_auto(self):
        text = "foo-bar"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(
            text, tags, approved_forms={"foo-bar": {"foo-bar"}},
        )

        self.assertEqual(data["raw_text"], text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertEqual(len(data["tags"]), 1)
        self.assertEqual(data["tags"][0]["type"], "hyphenised-auto-ranker")
        self.assertEqual(data["tags"][0]["source_word"], "foo-bar")

    def test_approved_dehyphenated_form_replaces_source_tag(self):
        text = "foo-bar"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(
            text, tags, approved_forms={"foo-bar": {"foobar"}},
        )

        self.assertEqual(data["raw_text"], "foobar")
        self.assertTrue(data["autocorrected_by_ranker"])
        self.assertEqual(len(data["tags"]), 1)
        self.assertEqual(
            data["tags"][0]["type"], "dehyphenised-auto-ranker",
        )
        self.assertEqual(data["tags"][0]["source_word"], "foo-bar")

    def test_approved_combined_form_replaces_whole_source_group(self):
        text = "Ședin-ța"
        tags = [
            _canonical_tag(text, text, "hyphenised"),
            _canonical_tag(text, text, "romanism"),
        ]

        data, _ = self._build_task(
            text, tags, approved_forms={"ședin-ța": {"Şedinţa"}},
        )

        self.assertEqual(data["raw_text"], "Şedinţa")
        self.assertTrue(data["autocorrected_by_ranker"])
        self.assertCountEqual(
            [tag["type"] for tag in data["tags"]],
            ["deromanised-auto-ranker", "dehyphenised-auto-ranker"],
        )

    def test_approved_conflict_prepends_candidates_without_known_fallback(self):
        text = "foo-bar"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(
            text,
            tags,
            {"foobar"},
            approved_forms={"foo-bar": {"foo-qux", "foo-baz"}},
        )

        self.assertEqual(data["raw_text"], text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertEqual([tag["type"] for tag in data["tags"]], ["hyphenised"])
        self.assertEqual(
            data["tags"][0]["candidates"],
            ["foo-baz", "foo-qux", "foobar"],
        )

    def test_approved_lookup_is_case_insensitive_and_preserves_target_case(self):
        text = "FOO-BAR"
        tags = [_canonical_tag(text, text, "hyphenised")]

        data, _ = self._build_task(
            text, tags, approved_forms={"foo-bar": {"Foobar"}},
        )

        self.assertEqual(data["raw_text"], "Foobar")
        self.assertTrue(data["autocorrected_by_ranker"])
        self.assertEqual(
            data["tags"][0]["type"], "dehyphenised-auto-ranker",
        )

    def test_combined_group_requires_the_combined_candidate(self):
        text = "Ședin-ța"
        tags = [
            _canonical_tag(text, text, "hyphenised"),
            _canonical_tag(text, text, "romanism"),
        ]

        data, _ = self._build_task(
            text, tags, {"şedin-ţa", "ședința"},
        )

        self.assertEqual(data["raw_text"], text)
        self.assertNotIn("autocorrected_by_ranker", data)
        self.assertIn("Şedinţa", data["tags"][0]["candidates"])

    def test_validated_proper_name_is_suppressed_and_cleared(self):
        text = "Gagauz-Eli"
        tags = [_canonical_tag(text, text, "proper-name", ["existing"])]

        data, _ = self._build_task(
            text, tags, validated_names={"Gagauz-Eli"},
        )

        self.assertEqual(data["raw_text"], text)
        self.assertEqual(data["tags"][0]["type"], "proper-name-validated")
        self.assertEqual(data["tags"][0]["candidates"], [])
        self.assertEqual(data["tags"][0]["source_word"], text)

    def test_proper_name_validation_is_exact_case(self):
        text = "Gagauz-Eli"
        tags = [_canonical_tag(text, text, "proper-name")]

        data, _ = self._build_task(
            text, tags, validated_names={"Gagauz-ELI"},
        )

        self.assertEqual(data["tags"][0]["type"], "proper-name")
        self.assertEqual(data["tags"][0]["candidates"], ["GagauzEli"])

    def test_validated_proper_term_is_suppressed_and_cleared(self):
        text = "Ana-Sözü"
        tags = [_canonical_tag(text, text, "proper-term", ["existing"])]

        data, _ = self._build_task(
            text, tags, validated_names={"Ana-Sözü"},
        )

        self.assertEqual(data["raw_text"], text)
        self.assertEqual(data["tags"][0]["type"], "proper-term-validated")
        self.assertEqual(data["tags"][0]["candidates"], [])
        self.assertEqual(data["tags"][0]["source_word"], text)

    def test_dispatch_rejects_malformed_tags_and_logs(self):
        text = "bad"
        sentences = [{
            "index": 0,
            "text": text,
            "file_name": "book.pdf",
            "relative_path": "",
            "page_nr": 0,
            "sentence_index": 1,
            "total": 1,
            "data": {
                "raw_text": text,
                "tags": [{"word": "bad", "type": "romanism"}],
            },
        }]
        fake_project = types.SimpleNamespace(_sentences=sentences)

        with self.assertLogs(
            "ranker_server_files.tag_candidates", level="ERROR",
        ):
            with self.assertRaises(tag_candidates.MalformedTagError):
                dispatch.build_ls_tasks(
                    fake_project, [{"idx": 0, "score": 1.0}],
                )


class NewWordTagTests(unittest.TestCase):
    def _project(self, text, known_words=(), tags=None):
        sentence = {
            "index": 0,
            "text": text,
            "file_name": "book.pdf",
            "relative_path": "",
            "page_nr": 0,
            "sentence_index": 1,
            "total": 1,
            "data": {"raw_text": text, "tags": list(tags or [])},
        }
        return types.SimpleNamespace(
            name="Demo",
            known_words=set(known_words),
            approved_forms={},
            validated_proper_names=set(),
            _sentences=[sentence],
        )

    @staticmethod
    def _build(project):
        return dispatch.build_ls_tasks(
            project, [{"idx": 0, "score": 1.0}],
        )[0]["data"]

    def _tags(self, project):
        return [
            tag for tag in self._build(project)["tags"]
            if tag["type"] == "new-word"
        ]

    def test_empty_dictionary_emits_no_new_word_tags(self):
        project = self._project("alpha beta", known_words=())

        self.assertEqual(self._tags(project), [])

    def test_known_words_are_skipped_case_insensitively(self):
        project = self._project(
            "Known known Başka unknown",
            known_words={"known", "başka"},
        )

        tags = self._tags(project)

        self.assertEqual(
            [(tag["source_word"], tag["left_pos"], tag["right_pos"])
             for tag in tags],
            [("unknown", 18, 25)],
        )

    def test_offsets_follow_punctuation_and_known_word_rewrites(self):
        text = "Ședin-ța, unknown."
        source_tags = [
            _canonical_tag(text, "Ședin-ța", "hyphenised"),
            _canonical_tag(text, "Ședin-ța", "romanism"),
        ]
        project = self._project(
            text,
            known_words={"şedinţa"},
            tags=source_tags,
        )

        data = self._build(project)

        self.assertEqual(data["raw_text"], "Şedinţa, unknown.")
        self.assertEqual(
            [(tag["left_pos"], tag["right_pos"], tag["source_word"])
             for tag in data["tags"] if tag["type"] == "new-word"],
            [(9, 16, "unknown")],
        )
        self.assertEqual(
            {tag["type"] for tag in data["tags"]},
            {
                "deromanised-auto-ranker",
                "dehyphenised-auto-ranker",
                "new-word",
            },
        )
        self.assertNotIn("new-word", {tag["type"] for tag in source_tags})

    def test_any_overlapping_existing_tag_suppresses_new_word(self):
        text = "one two three"
        two_left = text.index("two")
        cases = (
            ("exact", [
                _canonical_tag(text, "one", "spelling"),
            ], [("two", 4, 7), ("three", 8, 13)]),
            ("partial", [{
                "left_pos": two_left + 1,
                "right_pos": two_left + 4,
                "type": "spelling",
                "candidates": [],
            }], [("one", 0, 3), ("three", 8, 13)]),
            ("multiword", [{
                "left_pos": 0,
                "right_pos": text.index("three") - 1,
                "type": "proper-term",
                "candidates": [],
            }], [("three", 8, 13)]),
        )
        for name, tags, expected in cases:
            with self.subTest(name=name):
                project = self._project(
                    text,
                    known_words={"known"},
                    tags=tags,
                )
                actual = [
                    (tag["source_word"], tag["left_pos"], tag["right_pos"])
                    for tag in self._tags(project)
                ]
                self.assertEqual(actual, expected)

    def test_every_eligible_occurrence_is_tagged(self):
        project = self._project(
            "new new known new",
            known_words={"known"},
        )

        tags = self._tags(project)

        self.assertEqual(
            [(tag["source_word"], tag["left_pos"], tag["right_pos"])
             for tag in tags],
            [("new", 0, 3), ("new", 4, 7), ("new", 14, 17)],
        )

    def test_skips_numbers_urls_punctuation_and_placeholders(self):
        project = self._project(
            "1615 http://a.b ... 数 missing",
            known_words={"known"},
        )

        tags = self._tags(project)

        self.assertEqual(
            [tag["source_word"] for tag in tags], ["missing"],
        )

    def test_does_not_require_ranker_or_training(self):
        project = self._project(
            "known new",
            known_words={"known"},
        )
        self.assertFalse(hasattr(project, "ranker"))

        tags = self._tags(project)

        self.assertEqual([tag["source_word"] for tag in tags], ["new"])


def _sentence(file_name, relative_path, page_nr, sentence_index):
    return {
        "file_name": file_name,
        "relative_path": relative_path,
        "page_nr": page_nr,
        "sentence_index": sentence_index,
    }


def _write_manual_db(project_dir, entries):
    repository = manual_corpus.ManualCorpusRepository(
        Path(project_dir) / "manual_corpus.sqlite3"
    )
    try:
        repository.upsert_many(entries)
    finally:
        repository.close()


def _read_manual_db(path):
    repository = manual_corpus.ManualCorpusRepository(path)
    try:
        return repository.load_all()
    finally:
        repository.close()


class _FakeProject:
    def __init__(self):
        self.name = "Demo"
        self.config = {
            "ls_project_id": None,
            "batch_size": 5,
            "created_at": "",
            "model_phase": "bootstrap",
        }
        self.tagged_data = []
        self.known_words = set()
        self.validated_proper_names = set()
        self.ranker = _FakeRanker()
        self.annotated_ids = set()
        self._dataset_revision = 0
        self._trained_revision = 0
        self._tokenizer_texts = ["First sentence."]
        self._approved_texts = ["First sentence."]
        self._all_import_reviewed = False
        self._sentences = [
            _sentence("book.pdf", "nested/book.pdf", 2, 1),
            _sentence("book.pdf", "nested/book.pdf", 2, 2),
            _sentence("other.pdf", "nested/book.pdf", 2, 9),
        ]

    def tokenizer_texts(self):
        return list(self._tokenizer_texts)

    def approved_texts(self):
        return list(self._approved_texts)

    def all_import_reviewed(self):
        return self._all_import_reviewed

    def validate_approved_entries(self, entries=None):
        pass

    @property
    def model_phase(self):
        return self.config.get("model_phase", "bootstrap")

    def set_model_phase(self, phase):
        self.config["model_phase"] = phase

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


class WebhookTagTests(unittest.TestCase):
    def setUp(self):
        self.project = _FakeProject()
        self.registry = _FakeRegistry(self.project)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.manual_path = Path(self.tmp.name) / "manual_tagged_corpus.jsonl"
        self.manual_db_path = Path(self.tmp.name) / "manual_corpus.sqlite3"
        self.project.manual_corpus = manual_corpus.ManualCorpusStore(
            self.project, self.manual_db_path, self.manual_path,
            self.project.tagged_data,
        )
        self.addCleanup(self.project.manual_corpus.close)
        self.project.base = self.tmp.name
        self.project.validated_proper_names_bank = (
            proper_name_bank.ValidatedProperNameBank(
                Path(self.tmp.name) / "validated_proper_names.sqlite3",
            )
        )
        self.project.validated_proper_names_bank.initialize()
        self.app = flask.Flask(__name__)

        patches = [
            mock.patch.object(handlers, "project_registry", self.registry),
            mock.patch.object(handlers, "schedule_async_dispatch"),
            mock.patch.object(handlers, "dispatch_batch"),
            mock.patch.object(handlers, "start_background_rebuild"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _post(self, payload, author=True):
        payload = copy.deepcopy(payload)
        if author:
            payload.setdefault("annotation", {}).setdefault(
                "author", dict(_AUTHOR),
            )
        with self.app.test_request_context(json=payload):
            return handlers.handle_webhook("Demo")

    def _stored_entries(self):
        return _read_manual_db(self.manual_db_path)

    def _approval_payload(self, tags, corrected, raw_text="Ședin-ța"):
        return {
            "action": "ANNOTATION_CREATED",
            "annotation": {
                "result": [{
                    "from_name": "curated",
                    "value": {"text": [corrected]},
                }],
            },
            "task": {
                "id": 7,
                "data": {
                    "raw_text": raw_text,
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                    "total_sentences": 4,
                    "tags": tags,
                },
            },
        }

    def _proper_name_tag(self, name, tag_type="proper-name"):
        return {
            "left_pos": 0,
            "right_pos": len(name),
            "type": tag_type,
            "candidates": [],
            "source_word": name,
        }

    def _turkism_payload(self, raw_text="Türkçe cümle.",
                         data_tags=None, annotation_tags=None):
        task_data = {
            "raw_text": raw_text,
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 2,
            "total_sentences": 4,
        }
        if data_tags is not None:
            task_data["tags"] = data_tags
        annotation = {
            "result": [{
                "from_name": "status",
                "value": {"choices": ["Turkism"]},
            }],
        }
        if annotation_tags is not None:
            annotation["tags"] = annotation_tags
        return {
            "action": "ANNOTATION_CREATED",
            "annotation": annotation,
            "task": {"id": 8, "data": task_data},
        }

    def test_approval_converts_edited_auto_tag_before_storage(self):
        corrected = "premyer-ministr"
        tags = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "dehyphenised-auto-ranker",
            "candidates": [],
            "source_word": "premyer-ministru",
            "original": "premyerministru",
        }]

        self._post(self._approval_payload(
            tags, corrected, raw_text="premyer-ministru",
        ))

        stored = self._stored_entries()[-1]["tags"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["type"], "hyphenised")
        self.assertNotIn("original", stored[0])
        self.assertEqual(
            self.project.approved_forms,
            {"premyer-ministru": {corrected}},
        )

    def test_approval_learns_hyphenated_proper_name_and_reapproval_removes_it(self):
        name = "Gagauz-Eli"
        tags = [self._proper_name_tag(name)]

        self._post(self._approval_payload(tags, name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, {name})
        self.assertEqual(
            self.project.validated_proper_names_bank.names_for_identity(
                _sentence("book.pdf", "nested/book.pdf", 2, 1),
            ),
            [name],
        )

        self._post(self._approval_payload([], name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, set())
        self.assertEqual(
            self.project.validated_proper_names_bank.names_for_identity(
                _sentence("book.pdf", "nested/book.pdf", 2, 1),
            ),
            [],
        )

    def test_approval_learns_romanism_proper_name(self):
        name = "Ștefan"
        tags = [self._proper_name_tag(name)]

        self._post(self._approval_payload(tags, name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, {name})

    def test_approval_learns_hyphenated_proper_term(self):
        name = "Ana-Sözü"
        tags = [self._proper_name_tag(name, tag_type="proper-term")]

        self._post(self._approval_payload(tags, name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, {name})

    def test_approval_learns_validated_proper_term(self):
        name = "Ana-Sözü"
        tags = [self._proper_name_tag(
            name, tag_type="proper-term-validated",
        )]

        self._post(self._approval_payload(tags, name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, {name})

    def test_plain_proper_name_is_not_validated(self):
        name = "Ana"
        tags = [self._proper_name_tag(name)]

        self._post(self._approval_payload(tags, name, raw_text=name))

        self.assertEqual(self.project.validated_proper_names, set())

    def test_rejection_and_annotation_delete_remove_validated_names(self):
        identity = _sentence("book.pdf", "nested/book.pdf", 2, 1)
        self.project.validated_proper_names_bank.replace_for_identity(
            identity, {"Gagauz-Eli"}, _AUTHOR,
        )

        rejection = {
            "action": "ANNOTATION_CREATED",
            "annotation": {
                "result": [{
                    "from_name": "status",
                    "value": {"choices": ["Rejected"]},
                }],
            },
            "task": {
                "data": {
                    "raw_text": "Gagauz-Eli",
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                    "total_sentences": 4,
                },
            },
        }
        self._post(rejection)
        self.assertEqual(
            self.project.validated_proper_names_bank.names_for_identity(
                identity,
            ),
            [],
        )

        self.project.validated_proper_names_bank.replace_for_identity(
            identity, {"Gagauz-Eli"}, _AUTHOR,
        )
        self._post({
            "action": "ANNOTATION_DELETED",
            "task": {"data": {
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 1,
                "total_sentences": 4,
            }},
        })
        self.assertEqual(
            self.project.validated_proper_names_bank.names_for_identity(
                identity,
            ),
            [],
        )
        self.assertEqual(self.project.validated_proper_names, set())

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
        self.assertEqual(self._stored_entries(), [])
        self.assertFalse(self.manual_path.exists())

    def test_approval_without_curated_text_returns_400_without_mutation(self):
        task_data = {
            "raw_text": "Ana Sözü bir.",
            "file_name": "book.pdf",
            "relative_path": "nested/book.pdf",
            "page_nr": 2,
            "sentence_index": 1,
            "total_sentences": 4,
        }
        result_lists = [
            [],
            [{
                "from_name": "curated",
                "value": {"text": [""]},
            }],
        ]

        for result in result_lists:
            with self.subTest(result=result):
                response = self._post({
                    "action": "ANNOTATION_CREATED",
                    "annotation": {"result": result},
                    "task": {"id": 7, "data": task_data},
                })

                self.assertEqual(response[1], 400)
                self.assertEqual(self.project.tagged_data, [])
                self.assertEqual(self.project.known_words, set())
                self.assertEqual(self.project.annotated_ids, set())
                self.assertEqual(self._stored_entries(), [])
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
        self.assertEqual(entry["author"], _AUTHOR)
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
        self.assertEqual(self._stored_entries(), self.project.tagged_data)
        self.assertFalse(self.manual_path.exists())

    def test_annotation_author_is_required_and_persisted(self):
        payload = self._approval_payload([], "Ana Sözü bir.")

        response = self._post(payload, author=False)
        self.assertEqual(response[1], 400)
        self.assertEqual(self._stored_entries(), [])

        self._post(payload)
        entry = self._stored_entries()[0]
        self.assertEqual(entry["author"], _AUTHOR)

    def test_annotation_author_requires_both_fields(self):
        for author in (
            {"author_id": "user-annotator"},
            {"author_username": "annotator"},
            "annotator",
        ):
            with self.subTest(author=author):
                payload = self._approval_payload([], "Ana Sözü bir.")
                payload["annotation"]["author"] = author
                response = self._post(payload, author=False)
                self.assertEqual(response[1], 400)
                self.assertEqual(self._stored_entries(), [])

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

    def test_turkism_webhook_adds_full_span_tag_when_payload_lacks_one(self):
        raw_text = "Türkçe cümle."

        self._post(self._turkism_payload(raw_text=raw_text))

        self.assertEqual(len(self.project.tagged_data), 1)
        entry = self.project.tagged_data[0]
        self.assertEqual(entry["original"], raw_text)
        self.assertIsNone(entry["corrected"])
        self.assertTrue(entry["rejected"])
        self.assertEqual(entry["tags"], [{
            "left_pos": 0,
            "right_pos": len(raw_text),
            "type": "turkism",
            "source_word": raw_text,
        }])
        self.assertEqual(self._stored_entries()[-1]["tags"], entry["tags"])
        self.assertEqual(self.project.ranker._tagged_texts, [])
        self.assertEqual(self.project.known_words, set())

    def test_turkism_webhook_prefers_payload_tags(self):
        raw_text = "Türkçe cümle."
        annotation_tag = {
            "left_pos": 0,
            "right_pos": len(raw_text),
            "type": "turkism",
            "source_word": raw_text,
        }

        self._post(self._turkism_payload(
            raw_text=raw_text,
            data_tags=[],
            annotation_tags=[annotation_tag],
        ))

        self.assertEqual(self.project.tagged_data[0]["tags"], [annotation_tag])

    def test_turkism_texts_are_deduplicated(self):
        state = project.ProjectState("Demo")
        state._sentences = [
            {
                "text": "Gagauz sentence.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 1,
            },
            {
                "text": "Türkçe cümle.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 2,
            },
            {
                "text": "Another import.",
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 2,
                "sentence_index": 3,
            },
        ]
        turkism_tag = {
            "left_pos": 0,
            "right_pos": 12,
            "type": "turkism",
            "source_word": "Türkçe cümle.",
        }
        state.tagged_data = [
            {
                "original": "Gagauz sentence.",
                "corrected": "Gagauz sentence.",
                "rejected": False,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 1,
                },
            },
            {
                "original": "Türkçe cümle.",
                "corrected": None,
                "rejected": True,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 2,
                },
                "tags": [turkism_tag],
            },
            {
                "original": "Türkçe cümle.",
                "corrected": None,
                "rejected": True,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 2,
                },
                "tags": [turkism_tag],
            },
            {
                "original": "Ordinary reject.",
                "corrected": None,
                "rejected": True,
                "source": {
                    "file_name": "book.pdf",
                    "relative_path": "nested/book.pdf",
                    "page_nr": 2,
                    "sentence_index": 3,
                },
            },
        ]

        self.assertEqual(state.turkism_texts(), ["Türkçe cümle."])
        self.assertEqual(state.approved_texts(), ["Gagauz sentence."])
        self.assertEqual(state.tokenizer_texts(), ["Gagauz sentence."])

    def test_start_training_uses_phase_corpora_and_marks_dataset_trained(self):
        self.project._tokenizer_texts = ["Import one."]
        self.project._approved_texts = ["Corrected two."]
        self.project.mark_dataset_changed()
        self.project.mark_dataset_changed()

        response = self._post({"action": "START_TRAINING"})

        self.assertEqual(response[1], 201)
        self.assertEqual(self.project.ranker.train_count, 1)
        self.assertEqual(self.project.ranker.trained_texts, ["Import one."])
        self.assertEqual(self.project.ranker.trained_approved, ["Corrected two."])
        self.assertEqual(self.project.ranker.trained_phase, "bootstrap")
        self.assertEqual(self.project.trained_revision, 2)
        self.assertFalse(self.project.needs_retrain)


class ManualChangeRetrainTriggerTests(unittest.TestCase):
    def test_all_import_reviewed_triggers_retrain_below_batch_size(self):
        project = _FakeProject()
        project.config["batch_size"] = 100
        project._all_import_reviewed = True
        project.tagged_data = [_manual_entry()]

        with mock.patch.object(handlers, "dispatch_batch"), \
             mock.patch.object(handlers, "start_background_rebuild") as start:
            handlers._maybe_retrain_after_manual_change(project)

        start.assert_called_once_with(project)

    def test_approved_only_phase_uses_only_batch_size_trigger(self):
        project = _FakeProject()
        project.config["batch_size"] = 100
        project.config["model_phase"] = "approved_only"
        project._all_import_reviewed = True
        project.tagged_data = [_manual_entry()]

        with mock.patch.object(handlers, "dispatch_batch"), \
             mock.patch.object(handlers, "start_background_rebuild") as start:
            handlers._maybe_retrain_after_manual_change(project)

        start.assert_not_called()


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


class _FakeSp:
    def encode_as_pieces(self, text):
        return [text]


class ScoreDetailsTests(unittest.TestCase):
    def test_fallback_details_include_novelty_ratio_and_no_perplexity(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp)
            details = ranker.score_sentence_details(
                "Ana Sözü bir.", {"ana"},
            )

        self.assertEqual(details["mode"], "novelty_fallback")
        self.assertEqual(details["unique_words"], 3)
        self.assertEqual(details["novelty"], 2)
        self.assertAlmostEqual(details["novelty_ratio"], 2 / 3)
        self.assertIsNone(details["sentence_perplexity"])
        self.assertAlmostEqual(details["score"], 2 / 3)

    def test_kenlm_details_include_sentence_perplexity_and_match_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp)
            ranker._use_perplexity = True
            ranker._morfessor = _FakeMorfessor()
            ranker._klm_morph = _FakeKlm(
                {"Ana <w> Sözü <w> bir <w>": 10.0},
            )

            details = ranker.score_sentence_details("Ana Sözü bir.", set())
            score = ranker.score_sentence("Ana Sözü bir.", set())

        self.assertEqual(details["mode"], "morfessor+kenlm")
        self.assertEqual(details["sentence_perplexity"], 10.0)
        self.assertAlmostEqual(details["score"], score)
        self.assertAlmostEqual(
            details["score"],
            (0.7 * math.log(10.0) + 0.3 * 3) / 100.0,
        )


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

    def test_word_perplexities_normalizes_morph_numbers_but_logs_original(self):
        ranker = types.SimpleNamespace(
            _tokenizer="morph",
            _morfessor=_FakeMorfessor(),
            _klm_morph=_FakeKlm({"数 gr <w>": 4.0}),
        )

        entries = handlers._word_perplexities("1615gr", ranker)

        self.assertEqual(entries[0]["word"], "1615gr")
        self.assertEqual(entries[0]["tokenized"], "数 gr <w>")
        self.assertEqual(entries[0]["perplexity"], 4.0)

    def test_word_perplexities_normalizes_spm_numbers_but_logs_original(self):
        ranker = types.SimpleNamespace(
            _tokenizer="spm",
            _sp=_FakeSp(),
            _klm=_FakeKlm({"<|number|>-da": 5.0}),
        )

        entries = handlers._word_perplexities("19-da", ranker)

        self.assertEqual(entries[0]["word"], "19-da")
        self.assertEqual(entries[0]["tokenized"], "<|number|>-da")
        self.assertEqual(entries[0]["perplexity"], 5.0)

    def test_word_perplexities_strips_outer_punctuation(self):
        ranker = types.SimpleNamespace(
            _tokenizer="morph",
            _morfessor=_FakeMorfessor(),
            _klm_morph=_FakeKlm({"word <w>": 2.5, "next <w>": 3.0}),
        )

        entries = handlers._word_perplexities('"word," (next).', ranker)

        self.assertEqual([e["word"] for e in entries], ["word", "next"])
        self.assertEqual([e["perplexity"] for e in entries], [2.5, 3.0])

    def test_word_perplexities_skips_punctuation_only_tokens(self):
        ranker = types.SimpleNamespace(
            _tokenizer="morph",
            _morfessor=_FakeMorfessor(),
            _klm_morph=_FakeKlm({"this <w>": 2.5}),
        )

        entries = handlers._word_perplexities("... this --", ranker)

        self.assertEqual([e["word"] for e in entries], ["this"])
        self.assertEqual(entries[0]["perplexity"], 2.5)

    def test_word_perplexities_uses_scoring_state_snapshot(self):
        ranker = types.SimpleNamespace(
            get_scoring_state=lambda: {
                "tokenizer": "morph",
                "morfessor": _FakeMorfessor(),
                "klm_morph": _FakeKlm({"this <w>": 2.5}),
                "sp": None,
                "klm": None,
                "use_perplexity": True,
            },
        )

        entries = handlers._word_perplexities("this", ranker)

        self.assertEqual(entries[0]["tokenized"], "this <w>")
        self.assertEqual(entries[0]["perplexity"], 2.5)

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
        raw_text = "Bundan kaarä and more text"

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "DEBUG_WORD_PERPLEXITY", True), \
             mock.patch.object(handlers, "_word_perplexities", return_value=[
                 {"word": "this", "perplexity": 2.5},
                 {"word": "is", "perplexity": None},
             ]), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value), \
             mock.patch.object(handlers.logger, "info") as log:
            with app.test_request_context(
                json={"tasks": [{"data": {"raw_text": raw_text}}]}
            ):
                response = handlers.handle_predict("Demo")

        self.assertEqual(response["results"][0]["score"], 0.5)
        logged = [call.args for call in log.call_args_list]
        self.assertTrue(any(
            args[0] == "[%s] predict sentence: %s score: %s"
            and args[2] == raw_text[:20]
            and args[3] == 0.5
            for args in logged
        ))
        self.assertFalse(any("predict score" in args[0] for args in logged))
        self.assertTrue(any("word perplexity" in args[0] for args in logged))
        self.assertTrue(any(
            args[0] == "[%s] word perplexity: %s"
            and args[2] == "this=2.50, is=?"
            for args in logged
        ))

    def test_logs_predict_diagnostics_without_word_perplexity(self):
        project = _FakeProject()
        project.known_words = {"known"}
        project.ranker = types.SimpleNamespace(
            score_sentence_details=mock.Mock(return_value={
                "score": 0.42,
                "mode": "morfessor+kenlm",
                "unique_words": 10,
                "novelty": 4,
                "novelty_ratio": 0.4,
                "sentence_perplexity": 12.3456,
            }),
        )
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "DEBUG_WORD_PERPLEXITY", False), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value), \
             mock.patch.object(handlers.logger, "info") as log:
            with app.test_request_context(
                json={"tasks": [{"data": {"raw_text": "this is"}}]}
            ):
                response = handlers.handle_predict("Demo")

        self.assertEqual(response["results"][0]["score"], 0.42)
        diagnostics = [
            call for call in log.call_args_list
            if call.args and call.args[0].startswith("[%s] predict diagnostics")
        ]
        self.assertEqual(len(diagnostics), 1)
        args = diagnostics[0].args
        self.assertEqual(args[1], "Demo")
        self.assertAlmostEqual(args[2], 0.42)
        self.assertEqual(args[3], "morfessor+kenlm")
        self.assertEqual(args[4], "bootstrap")
        self.assertEqual(args[5], 1)
        self.assertEqual(args[6], 10)
        self.assertEqual(args[7], 4)
        self.assertAlmostEqual(args[8], 0.4)
        self.assertEqual(args[9], "12.3456")

    def test_predict_does_not_train_or_change_retrain_marker(self):
        project = _FakeProject()
        project.mark_dataset_changed()
        project.ranker = types.SimpleNamespace(
            score_sentence=lambda text, known: 0.5,
            _train_models=mock.Mock(),
        )
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "DEBUG_WORD_PERPLEXITY", False), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(
                json={"tasks": [{"data": {"raw_text": "this is"}}]}
            ):
                handlers.handle_predict("Demo")

        project.ranker._train_models.assert_not_called()
        self.assertEqual(project.dataset_revision, 1)
        self.assertEqual(project.trained_revision, 0)
        self.assertTrue(project.needs_retrain)


def _manual_entry(corrected="Ana Sözü bir.", rejected=False,
                  file_name="book.pdf", relative_path="nested/book.pdf",
                  page_nr=2, sentence_index=1):
    return {
        "original": "Ana Sözü bir.",
        "corrected": corrected,
        "rejected": rejected,
        "author": _AUTHOR,
        "source": {
            "file_name": file_name,
            "relative_path": relative_path,
            "page_nr": page_nr,
            "sentence_index": sentence_index,
            "total_sentences": 4,
        },
        "tags": [],
    }


def _tagged_entry(corrected, tags, rejected=False, sentence_index=1):
    entry = _manual_entry(
        corrected=corrected,
        rejected=rejected,
        sentence_index=sentence_index,
    )
    entry["tags"] = tags
    return entry


def _span_tag(corrected, tag_type, source_word, **extra):
    tag = {
        "left_pos": 0,
        "right_pos": len(corrected),
        "type": tag_type,
        "candidates": [],
        "source_word": source_word,
    }
    tag.update(extra)
    return tag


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

    def test_identity_allows_empty_relative_path_for_flat_files(self):
        self.assertEqual(
            manual_corpus.require_identity_key({
                "file_name": "book.pdf",
                "relative_path": "",
                "page_nr": 2,
                "sentence_index": 1,
            }),
            ("book.pdf", "", "2", "1"),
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
        self.path = Path(self.tmp.name) / "manual_tagged_corpus.jsonl"
        self.db_path = Path(self.tmp.name) / "manual_corpus.sqlite3"
        self.project = _FakeProject()

    def _store(self, **kwargs):
        store = manual_corpus.ManualCorpusStore(
            self.project, self.db_path, self.path,
            self.project.tagged_data, **kwargs,
        )
        self.addCleanup(store.close)
        return store

    def _stored_entries(self):
        return _read_manual_db(self.db_path)

    def test_upsert_replaces_approve_reject_transitions_and_refreshes_caches(self):
        store = self._store()

        store.upsert(_manual_entry(corrected="First sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertEqual(self.project.ranker._tagged_texts, ["First sentence."])
        self.assertIn("first", self.project.known_words)
        self.assertEqual(self.project.dataset_revision, 1)
        self.assertTrue(self.project.needs_retrain)

        store.upsert(_manual_entry(corrected="Second sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertEqual(self.project.tagged_data[0]["corrected"], "Second sentence.")
        self.assertEqual(self.project.ranker._tagged_texts, ["Second sentence."])
        self.assertNotIn("first", self.project.known_words)
        self.assertIn("second", self.project.known_words)
        self.assertEqual(self.project.dataset_revision, 2)

        store.upsert(_manual_entry(corrected=None, rejected=True))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertTrue(self.project.tagged_data[0]["rejected"])
        self.assertEqual(self.project.ranker._tagged_texts, [])
        self.assertEqual(self.project.known_words, set())
        self.assertEqual(self.project.dataset_revision, 3)
        self.assertTrue(self.project.needs_retrain)

        store.upsert(_manual_entry(corrected="Third sentence."))
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertFalse(self.project.tagged_data[0]["rejected"])
        self.assertEqual(self.project.ranker._tagged_texts, ["Third sentence."])
        self.assertEqual(self.project.known_words, {"third", "sentence"})
        self.assertEqual(self.project.dataset_revision, 4)

        self.assertEqual(self._stored_entries(), self.project.tagged_data)
        self.assertFalse(self.path.exists())

    def test_rebuild_approved_forms_tracks_approval_reapproval_and_rejection(self):
        store = self._store()
        corrected = "Gagauz-Eli"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [
            {
                "left_pos": 0,
                "right_pos": len(corrected),
                "type": "hyphenised",
                "candidates": [],
                "source_word": "Gagauz-ELI",
            },
            {
                "left_pos": 0,
                "right_pos": len(corrected),
                "type": "proper-term-validated",
                "candidates": [],
                "source_word": "Gagauz-Eli",
            },
        ]

        store.upsert(entry)
        self.assertEqual(
            self.project.approved_forms,
            {"gagauz-eli": {"Gagauz-Eli"}},
        )

        corrected = "GagauzEli"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "hyphenised",
            "candidates": [],
            "source_word": "Gagauz-Eli",
        }]
        store.upsert(entry)
        self.assertEqual(
            self.project.approved_forms,
            {"gagauz-eli": {"GagauzEli"}},
        )

        store.upsert(_manual_entry(corrected=None, rejected=True))
        self.assertEqual(self.project.approved_forms, {})

    def test_turkism_one_identity_keeps_other_approved_words_and_forms(self):
        store = self._store()
        first = _tagged_entry(
            "Gagauz-Eli",
            [_span_tag("Gagauz-Eli", "proper-term-validated", "Gagauz-Eli")],
            sentence_index=1,
        )
        second = _tagged_entry(
            "Ana-Sözü",
            [_span_tag("Ana-Sözü", "proper-term-validated", "Ana-Sözü")],
            sentence_index=2,
        )
        turkism = _manual_entry(
            corrected=None, rejected=True, sentence_index=2,
        )
        turkism["original"] = "Ana-Sözü"
        turkism["tags"] = [{
            "left_pos": 0,
            "right_pos": len("Ana-Sözü"),
            "type": "turkism",
            "source_word": "Ana-Sözü",
        }]

        store.upsert(first)
        store.upsert(second)
        store.upsert(turkism)

        self.assertIn("gagauz-eli", self.project.known_words)
        self.assertNotIn("ana-sözü", self.project.known_words)
        self.assertEqual(
            self.project.approved_forms,
            {"gagauz-eli": {"Gagauz-Eli"}},
        )
        self.assertEqual(self.project.ranker._tagged_texts, ["Gagauz-Eli"])

    def test_rebuild_approved_forms_uses_span_when_source_word_missing(self):
        store = self._store()
        corrected = "Ana-Sözü"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "proper-term",
            "candidates": [],
        }]

        store.upsert(entry)

        self.assertEqual(
            self.project.approved_forms,
            {"ana-sözü": {"Ana-Sözü"}},
        )

    def test_rebuild_approved_forms_feeds_unedited_auto_tags(self):
        store = self._store()
        corrected = "premyerministru"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "dehyphenised-auto-ranker",
            "candidates": ["premyer-ministru"],
            "source_word": "premyer-ministru",
        }]

        store.upsert(entry)

        self.assertEqual(
            self.project.approved_forms,
            {"premyer-ministru": {"premyerministru"}},
        )

    def test_rebuild_approved_forms_ignores_plain_proper_tags(self):
        store = self._store()
        corrected = "Ana Sözü"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "proper-term",
            "candidates": [],
        }]

        store.upsert(entry)

        self.assertEqual(self.project.approved_forms, {})

    def test_upsert_converts_edited_auto_tags_to_manual_tags(self):
        store = self._store()
        corrected = "premyer-ministr"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "dehyphenised-auto-ranker",
            "candidates": ["premyerministru"],
            "source_word": "premyer-ministru",
            "original": "premyerministru",
        }]

        store.upsert(entry)

        stored = self.project.tagged_data[0]["tags"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["type"], "hyphenised")
        self.assertEqual(stored[0]["source_word"], "premyer-ministru")
        self.assertNotIn("original", stored[0])
        self.assertEqual(
            self.project.approved_forms,
            {"premyer-ministru": {corrected}},
        )

    def test_upsert_converts_combined_edited_auto_tags(self):
        store = self._store()
        corrected = "Sedinta"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [
            {
                "left_pos": 0,
                "right_pos": len(corrected),
                "type": "deromanised-auto-ranker",
                "candidates": ["Şedin-ţa"],
                "source_word": "Ședin-ța",
                "original": "Şedinţa",
            },
            {
                "left_pos": 0,
                "right_pos": len(corrected),
                "type": "dehyphenised-auto-ranker",
                "candidates": ["Şedin-ţa"],
                "source_word": "Ședin-ța",
                "original": "Şedinţa",
            },
        ]

        store.upsert(entry)

        self.assertCountEqual(
            [tag["type"] for tag in self.project.tagged_data[0]["tags"]],
            ["romanism", "hyphenised"],
        )

    def test_upsert_keeps_unedited_auto_tags_and_strips_original(self):
        store = self._store()
        corrected = "premyerministru"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "dehyphenised-auto-ranker",
            "candidates": ["premyer-ministru"],
            "source_word": "premyer-ministru",
            "original": "premyerministru",
        }]

        store.upsert(entry)

        stored = self.project.tagged_data[0]["tags"][0]
        self.assertEqual(stored["type"], "dehyphenised-auto-ranker")
        self.assertNotIn("original", stored)

    def test_upsert_leaves_auto_tag_unchanged_without_original(self):
        store = self._store()
        corrected = "premyerministru"
        entry = _manual_entry(corrected=corrected)
        entry["tags"] = [{
            "left_pos": 0,
            "right_pos": len(corrected),
            "type": "dehyphenised-auto-ranker",
            "candidates": [],
            "source_word": "premyer-ministru",
        }]

        store.upsert(entry)

        self.assertEqual(
            self.project.tagged_data[0]["tags"][0]["type"],
            "dehyphenised-auto-ranker",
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
                "author": _AUTHOR,
                "source": {"file_name": "book.pdf"},
            })

        self.assertEqual(self.project.tagged_data, before)
        self.assertEqual(self.project.known_words, set())
        self.assertFalse(self.path.exists())
        self.assertEqual(self.project.dataset_revision, 0)
        self.assertFalse(self.project.needs_retrain)

    def test_unmatched_approved_entry_does_not_mutate_memory_or_disk(self):
        store = self._store()

        with self.assertRaises(manual_corpus.UnmatchedApprovedSentence):
            store.upsert(_manual_entry(corrected="Missing import.", sentence_index=99))

        self.assertEqual(self.project.tagged_data, [])
        self.assertEqual(self.project.known_words, set())
        self.assertFalse(self.path.exists())
        self.assertEqual(self.project.dataset_revision, 0)
        self.assertFalse(self.project.needs_retrain)

    def test_failed_immediate_write_does_not_mutate_memory_or_caches(self):
        store = self._store()

        with mock.patch.object(
            store._repository, "upsert", side_effect=OSError("disk full"),
        ):
            with self.assertRaises(OSError):
                store.upsert(_manual_entry(corrected="First sentence."))

        self.assertEqual(self.project.tagged_data, [])
        self.assertEqual(self.project.known_words, set())
        self.assertEqual(self.project.ranker._tagged_texts, [])
        self.assertEqual(self.project.dataset_revision, 0)
        self.assertFalse(self.project.needs_retrain)
        self.assertEqual(self._stored_entries(), [])

    def test_buffered_mode_acks_in_memory_then_flushes_on_fixed_tick(self):
        factory = _FakeTimerFactory()
        store = self._store(
            buffered_mode=True, flush_seconds=7, timer_factory=factory,
        )

        store.upsert(_manual_entry(corrected="First sentence."))

        self.assertFalse(self.path.exists())
        self.assertEqual(self._stored_entries(), [])
        self.assertEqual(len(factory.timers), 1)
        self.assertEqual(factory.timers[0].interval, 7)
        self.assertTrue(factory.timers[0].started)
        self.assertTrue(store._flusher.hasPendingChanges)
        self.assertEqual(self.project.ranker._tagged_texts, ["First sentence."])
        self.assertEqual(self.project.dataset_revision, 1)
        self.assertTrue(self.project.needs_retrain)

        factory.timers[0].callback()

        self.assertEqual(self._stored_entries(), self.project.tagged_data)
        self.assertFalse(self.path.exists())
        self.assertFalse(store._flusher.hasPendingChanges)
        self.assertEqual(len(factory.timers), 2)
        self.assertTrue(factory.timers[1].started)

        with mock.patch.object(store._repository, "upsert_many") as write:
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

        self.assertEqual(self._stored_entries(), self.project.tagged_data)
        self.assertFalse(self.path.exists())
        self.assertTrue(factory.timers[0].cancelled)
        self.assertFalse(store._flusher.hasPendingChanges)

    def test_failed_buffered_flush_keeps_changes_pending_for_retry(self):
        factory = _FakeTimerFactory()
        store = self._store(
            buffered_mode=True, flush_seconds=7, timer_factory=factory,
        )
        store.upsert(_manual_entry(corrected="Pending sentence."))

        with mock.patch.object(
            store._repository, "upsert_many", side_effect=OSError("disk full"),
        ):
            with self.assertLogs(manual_corpus.logger, level="ERROR"):
                factory.timers[0].callback()

        self.assertTrue(store._flusher.hasPendingChanges)
        self.assertEqual(len(factory.timers), 2)
        self.assertEqual(self._stored_entries(), [])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.project.dataset_revision, 1)

        factory.timers[1].callback()
        self.assertFalse(store._flusher.hasPendingChanges)
        self.assertEqual(self._stored_entries(), self.project.tagged_data)
        self.assertFalse(self.path.exists())
        store.close()


class ManualCorpusSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "manual_corpus.sqlite3"

    def _repository(self):
        repository = manual_corpus.ManualCorpusRepository(self.db_path)
        self.addCleanup(repository.close)
        return repository

    def test_schema_flattens_source_and_preserves_tags_and_timestamps(self):
        repository = self._repository()
        first_time = "2026-01-01T00:00:00+00:00"
        second_time = "2026-01-02T00:00:00+00:00"
        replacement_time = "2026-01-03T00:00:00+00:00"

        repository.upsert(_manual_entry(corrected="First."), now=first_time)
        repository.upsert(
            _manual_entry(corrected="Other.", file_name="other.pdf"),
            now=second_time,
        )
        repository.upsert(_manual_entry(corrected="Second."), now=replacement_time)

        columns = [
            row[1] for row in repository._connection.execute(
                "PRAGMA table_info(manual_corpus)"
            ).fetchall()
        ]
        self.assertNotIn("source", columns)
        for column in (
            "file_name", "relative_path", "page_nr", "sentence_index",
            "total_sentences", "tags", "created_at", "updated_at",
            "author_id", "author_username",
        ):
            self.assertIn(column, columns)

        entries = repository.load_all()
        self.assertEqual(
            [entry["corrected"] for entry in entries],
            ["Other.", "Second."],
        )
        self.assertEqual(entries[1], _manual_entry(corrected="Second."))

        row = repository._connection.execute(
            """
            SELECT created_at, updated_at
            FROM manual_corpus
            WHERE file_name = ? AND relative_path = ?
              AND page_nr = ? AND sentence_index = ?
            """,
            ("book.pdf", "nested/book.pdf", 2, 1),
        ).fetchone()
        self.assertEqual(row["created_at"], first_time)
        self.assertEqual(row["updated_at"], replacement_time)

    def test_identity_strings_are_trimmed_like_incoming_validation(self):
        repository = self._repository()
        repository.upsert(_manual_entry(
            corrected="Trimmed.",
            file_name=" book.pdf ",
            relative_path=" nested/book.pdf ",
        ))

        source = repository.load_all()[0]["source"]

        self.assertEqual(source["file_name"], "book.pdf")
        self.assertEqual(source["relative_path"], "nested/book.pdf")

    def test_tags_round_trip_absent_empty_and_null(self):
        repository = self._repository()
        absent = _manual_entry(corrected="Absent.")
        del absent["tags"]
        empty = _manual_entry(corrected="Empty.", sentence_index=2)
        explicit_null = _manual_entry(corrected="Null.", sentence_index=3)
        explicit_null["tags"] = None

        repository.upsert_many([absent, empty, explicit_null])

        entries = repository.load_all()
        self.assertNotIn("tags", entries[0])
        self.assertEqual(entries[1]["tags"], [])
        self.assertIsNone(entries[2]["tags"])

    def test_export_writes_jsonl_only_on_demand(self):
        project = _FakeProject()
        export_path = Path(self.tmp.name) / "manual_tagged_corpus.jsonl"
        store = manual_corpus.ManualCorpusStore(
            project, self.db_path, export_path, project.tagged_data,
        )
        self.addCleanup(store.close)

        store.upsert(_manual_entry(corrected="Exported."))
        self.assertFalse(export_path.exists())

        path, count = store.export_json()

        self.assertEqual(path, str(export_path))
        self.assertEqual(count, 1)
        text = export_path.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        self.assertFalse(text.startswith("["))
        exported = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(exported, project.tagged_data)
        self.assertNotIn("created_at", exported[0])
        self.assertNotIn("updated_at", exported[0])

        path, entries = store.export_with_entries()
        self.assertEqual(path, str(export_path))
        self.assertEqual(entries, project.tagged_data)

    def test_export_preserves_rowid_order(self):
        project = _FakeProject()
        export_path = Path(self.tmp.name) / "manual_tagged_corpus.jsonl"
        store = manual_corpus.ManualCorpusStore(
            project, self.db_path, export_path, project.tagged_data,
        )
        self.addCleanup(store.close)

        store.upsert(_manual_entry(corrected="First.", sentence_index=2))
        store.upsert(_manual_entry(corrected="Second.", sentence_index=1))

        path, entries = store.export_with_entries()

        self.assertEqual([entry["corrected"] for entry in entries], [
            "First.",
            "Second.",
        ])
        text = Path(path).read_text(encoding="utf-8")
        self.assertEqual(
            [json.loads(line)["corrected"] for line in text.splitlines()],
            ["First.", "Second."],
        )

    def test_export_empty_corpus_is_empty_payload(self):
        project = _FakeProject()
        export_path = Path(self.tmp.name) / "manual_tagged_corpus.jsonl"
        store = manual_corpus.ManualCorpusStore(
            project, self.db_path, export_path, project.tagged_data,
        )
        self.addCleanup(store.close)

        path, entries = store.export_with_entries()

        self.assertEqual(entries, [])
        self.assertEqual(Path(path).read_text(encoding="utf-8"), "")


class ExportBankTests(unittest.TestCase):
    def test_false_romanianisms_use_approved_corrected_span_only(self):
        corrected = "sţenariada"
        approved = _tagged_entry(
            corrected,
            [_span_tag(corrected, "romanism", "sțenariada")],
            sentence_index=1,
        )
        rejected = _tagged_entry(
            corrected,
            [_span_tag(corrected, "romanism", "sțenariada")],
            rejected=True,
            sentence_index=2,
        )
        unchanged = _tagged_entry(
            "sțenariada",
            [_span_tag("sțenariada", "romanism", "sțenariada")],
            sentence_index=3,
        )
        missing_source = _tagged_entry(
            "altă-formă",
            [{
                "left_pos": 0,
                "right_pos": len("altă-formă"),
                "type": "romanism",
                "candidates": [],
            }],
            sentence_index=4,
        )

        self.assertEqual(
            manual_corpus.build_known_false_romanianisms([
                approved, rejected, unchanged, missing_source,
            ]),
            ["sţenariada"],
        )

    def test_hyphenated_bank_includes_only_allowlisted_types(self):
        allowed = [
            "hyphenised",
            "hyphenated-multi-variant",
            "hyphenised-reduplication",
            "hyphenised-auto-ranker",
            "proper-name",
            "proper-term",
            "proper-name-validated",
            "proper-term-validated",
        ]
        entries = []
        for index, tag_type in enumerate(allowed):
            corrected = f"term{index}-form"
            entries.append(_tagged_entry(
                corrected,
                [_span_tag(corrected, tag_type, corrected)],
                sentence_index=index + 1,
            ))

        excluded = [
            ("url-term", "url"),
            ("email-term", "email"),
            ("phone-term", "phone"),
            ("plainterm", "hyphenised"),
        ]
        for index, (corrected, tag_type) in enumerate(excluded):
            entries.append(_tagged_entry(
                corrected,
                [_span_tag(corrected, tag_type, corrected)],
                sentence_index=len(allowed) + index + 1,
            ))

        self.assertEqual(
            manual_corpus.build_known_hyphenated_words(entries),
            [f"term{index}-form" for index in range(len(allowed))],
        )

    def test_hyphenated_bank_dedupes_casefold_and_preserves_first(self):
        first = _tagged_entry(
            "Ana-Sözü",
            [_span_tag("Ana-Sözü", "proper-term", "Ana-Sözü")],
            sentence_index=1,
        )
        duplicate = _tagged_entry(
            "ana-sözü",
            [_span_tag("ana-sözü", "hyphenised", "ana-sözü")],
            sentence_index=2,
        )
        later = _tagged_entry(
            "Zeta-Form",
            [_span_tag("Zeta-Form", "hyphenised", "Zeta-Form")],
            sentence_index=3,
        )

        self.assertEqual(
            manual_corpus.build_known_hyphenated_words([
                later, first, duplicate,
            ]),
            ["Ana-Sözü", "Zeta-Form"],
        )

    def test_bank_extraction_skips_empty_and_invalid_spans(self):
        entries = [
            _tagged_entry("No tags", None, sentence_index=1),
            _tagged_entry("No tags", [], sentence_index=2),
            _tagged_entry(
                "Bad span",
                [{
                    "left_pos": -1,
                    "right_pos": 3,
                    "type": "hyphenised",
                    "source_word": "x-y",
                }],
                sentence_index=3,
            ),
            _tagged_entry(
                "Bad span",
                [{
                    "left_pos": 0,
                    "right_pos": 999,
                    "type": "romanism",
                    "source_word": "x-y",
                }],
                sentence_index=4,
            ),
            _tagged_entry(
                "Bad span",
                [{
                    "left_pos": 0,
                    "right_pos": 3,
                    "type": "romanism",
                    "source_word": "",
                }],
                sentence_index=5,
            ),
        ]

        self.assertEqual(
            manual_corpus.build_known_hyphenated_words(entries), [],
        )
        self.assertEqual(
            manual_corpus.build_known_false_romanianisms(entries), [],
        )


class _LookupRegistry:
    def __init__(self, project):
        self.project = project

    def find_by_ls_project_id(self, project_id):
        if str(project_id) == "1":
            return self.project
        return None


class ExportEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = _FakeProject()
        self.project.manual_corpus = manual_corpus.ManualCorpusStore(
            self.project,
            Path(self.tmp.name) / "manual_corpus.sqlite3",
            Path(self.tmp.name) / "manual_tagged_corpus.jsonl",
            self.project.tagged_data,
        )
        self.addCleanup(self.project.manual_corpus.close)
        self.registry = _LookupRegistry(self.project)

    def test_export_returns_zip_bundle_with_metadata_headers(self):
        corrected = "sţenariada Ana-Sözü"
        start = corrected.index("Ana-Sözü")
        approved = _tagged_entry(
            corrected,
            [
                _span_tag(
                    "sţenariada", "romanism", "sțenariada",
                ),
                {
                    "left_pos": start,
                    "right_pos": start + len("Ana-Sözü"),
                    "type": "proper-term",
                    "candidates": [],
                    "source_word": "Ana-Sözü",
                },
            ],
            sentence_index=1,
        )
        rejected = _manual_entry(
            corrected="Respins-ţ", rejected=True, sentence_index=2,
        )
        self.project.manual_corpus.upsert(approved)
        self.project.manual_corpus.upsert(rejected)

        with mock.patch.object(handlers, "project_registry", self.registry):
            response = handlers.handle_export(1)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "application/zip")
        self.assertEqual(
            response.headers["Content-Disposition"],
            'attachment; filename="manual_corpus_export.zip"',
        )
        self.assertEqual(response.headers["X-Export-Count"], "2")

        with zipfile.ZipFile(io.BytesIO(response.get_data())) as bundle:
            self.assertEqual(
                set(bundle.namelist()),
                {
                    "manual_tagged_corpus.jsonl",
                    "known_hyphenated_words.txt",
                    "known_false_romanianisms.txt",
                },
            )
            jsonl_payload = bundle.read("manual_tagged_corpus.jsonl")
            hyphenated = bundle.read("known_hyphenated_words.txt")
            false_romanianisms = bundle.read(
                "known_false_romanianisms.txt"
            )

        exported_path = self.project.manual_corpus.export_path
        self.assertEqual(jsonl_payload, exported_path.read_bytes())
        self.assertEqual(
            [json.loads(line) for line in jsonl_payload.decode().splitlines()],
            [approved, rejected],
        )
        self.assertEqual(hyphenated.decode(), "Ana-Sözü\n")
        self.assertEqual(false_romanianisms.decode(), "sţenariada\n")

    def test_unknown_project_id_returns_404(self):
        with mock.patch.object(handlers, "project_registry", self.registry):
            body, status = handlers.handle_export(99)

        self.assertEqual(status, 404)
        self.assertEqual(body["result"], "error")


class RetrainMarkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = _FakeProject()
        self.project._sentences = []
        self.project._dispatched_indices = set()
        self.project._rebuilding = False

    def test_background_training_marks_captured_revision_trained(self):
        self.project.mark_dataset_changed()
        self.project.mark_dataset_changed()
        self.project._tokenizer_texts = ["Import one."]
        self.project._approved_texts = ["Corrected two."]
        self.project.ranker._tagged_texts = ["stale corrected cache"]

        with mock.patch.object(background, "save_crashing"):
            background.background_rebuild(self.project)

        self.assertEqual(self.project.ranker.train_count, 1)
        self.assertEqual(self.project.ranker.trained_texts, ["Import one."])
        self.assertEqual(self.project.ranker.trained_approved, ["Corrected two."])
        self.assertEqual(self.project.dataset_revision, 2)
        self.assertEqual(self.project.trained_revision, 2)
        self.assertFalse(self.project.needs_retrain)

    def test_change_during_background_training_remains_stale(self):
        self.project.mark_dataset_changed()
        self.project._tokenizer_texts = ["First sentence."]
        self.project._approved_texts = ["First approved."]
        train_models = self.project.ranker._train_bootstrap

        def train_and_change(tokenizer_texts, approved_texts):
            train_models(tokenizer_texts, approved_texts)
            self.project.mark_dataset_changed()

        self.project.ranker._train_bootstrap = train_and_change

        with mock.patch.object(background, "save_crashing"), \
             mock.patch.object(background, "start_background_rebuild") as restart:
            background.background_rebuild(self.project)

        restart.assert_called_once_with(self.project)
        self.assertEqual(self.project.dataset_revision, 2)
        self.assertEqual(self.project.trained_revision, 1)
        self.assertTrue(self.project.needs_retrain)

    def test_failed_background_training_leaves_marker_stale(self):
        self.project.mark_dataset_changed()
        self.project._tokenizer_texts = ["First sentence."]
        self.project._approved_texts = ["First approved."]

        with mock.patch.object(
            self.project.ranker, "_train_bootstrap", side_effect=RuntimeError("boom"),
        ), mock.patch.object(background, "save_crashing") as save_crashing:
            background.background_rebuild(self.project)

        save_crashing.assert_not_called()
        self.assertEqual(self.project.dataset_revision, 1)
        self.assertEqual(self.project.trained_revision, 0)
        self.assertTrue(self.project.needs_retrain)


class _PersistedModelTrainer:
    def __init__(self, morfessor=None, klm=None, sp=None, error=None):
        self.morfessor = morfessor
        self.klm = klm
        self.sp = sp
        self.error = error

    def load_morfessor(self, path):
        if self.error:
            raise self.error
        return self.morfessor

    def load_klm(self, path):
        if self.error:
            raise self.error
        return self.klm

    def load_spm(self, path):
        if self.error:
            raise self.error
        return self.sp


class PersistedModelLoadTests(unittest.TestCase):
    def _make_model_files(self, tmp):
        models_dir = os.path.join(tmp, "models")
        os.makedirs(models_dir)
        for name in ("morfessor.pickle", "klm_morph.bin"):
            with open(os.path.join(models_dir, name), "wb") as handle:
                handle.write(b"model")
        with open(
            os.path.join(models_dir, TOKENIZATION_VERSION_FILE),
            "w", encoding="utf-8",
        ) as handle:
            handle.write(TOKENIZATION_VERSION + "\n")
        return models_dir

    def _make_spm_model_files(self, tmp):
        models_dir = os.path.join(tmp, "models")
        os.makedirs(models_dir)
        for name in ("sp.model", "klm.bin"):
            with open(os.path.join(models_dir, name), "wb") as handle:
                handle.write(b"model")
        with open(
            os.path.join(models_dir, TOKENIZATION_VERSION_FILE),
            "w", encoding="utf-8",
        ) as handle:
            handle.write(TOKENIZATION_VERSION + "\n")
        return models_dir

    def test_loads_persisted_pair_and_scores_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = self._make_model_files(tmp)
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            trainer = _PersistedModelTrainer(
                morfessor=_FakeMorfessor(),
                klm=_FakeKlm({"Approved <w>": 10.0}),
            )
            ranker._trainer = trainer

            loaded = ranker.load_persisted_models()
            details = ranker.score_sentence_details("Approved.", set())

        self.assertTrue(loaded)
        self.assertEqual(details["mode"], "morfessor+kenlm")
        self.assertEqual(details["sentence_perplexity"], 10.0)

    def test_loads_persisted_spm_pair_and_scores_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = self._make_spm_model_files(tmp)
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="spm")
            trainer = _PersistedModelTrainer(
                sp=_FakeSp(),
                klm=_FakeKlm({"Approved": 10.0}),
            )
            ranker._trainer = trainer

            loaded = ranker.load_persisted_models()
            details = ranker.score_sentence_details("Approved.", set())

        self.assertTrue(loaded)
        self.assertEqual(details["mode"], "spm+kenlm")
        self.assertEqual(details["sentence_perplexity"], 10.0)

    def test_spm_missing_kenlm_keeps_novelty_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = self._make_spm_model_files(tmp)
            os.remove(os.path.join(models_dir, "klm.bin"))
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="spm")

            self.assertFalse(ranker.load_persisted_models())
            details = ranker.score_sentence_details("Approved.", set())

        self.assertEqual(details["mode"], "novelty_fallback")

    def test_rejects_persisted_pair_without_matching_tokenization_version(self):
        for marker in (None, "1"):
            with self.subTest(marker=marker):
                with tempfile.TemporaryDirectory() as tmp:
                    models_dir = self._make_model_files(tmp)
                    marker_path = os.path.join(
                        models_dir, TOKENIZATION_VERSION_FILE,
                    )
                    if marker is None:
                        os.remove(marker_path)
                    else:
                        with open(marker_path, "w", encoding="utf-8") as handle:
                            handle.write(marker + "\n")
                    ranker = SentenceRanker(
                        models_dir=models_dir, tokenizer="morph",
                    )

                    self.assertFalse(ranker.load_persisted_models())

    def test_load_recovers_interrupted_directory_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            backup_dir = os.path.join(tmp, ".models-backup-crashed")
            staging_dir = os.path.join(tmp, ".models-staging-crashed")
            for directory, payload in (
                (backup_dir, "old"),
                (staging_dir, "new"),
            ):
                os.makedirs(directory)
                for name in ("morfessor.pickle", "klm_morph.bin"):
                    with open(os.path.join(directory, name), "w") as handle:
                        handle.write(payload)
                with open(
                    os.path.join(directory, TOKENIZATION_VERSION_FILE),
                    "w", encoding="utf-8",
                ) as handle:
                    handle.write(TOKENIZATION_VERSION + "\n")

            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            ranker._trainer = _PersistedModelTrainer(
                morfessor=_FakeMorfessor(),
                klm=_FakeKlm({"Approved <w>": 10.0}),
            )

            loaded = ranker.load_persisted_models()
            with open(os.path.join(models_dir, "morfessor.pickle")) as handle:
                packed = handle.read()
            leftovers = [
                name for name in os.listdir(tmp) if name.startswith(".models-")
            ]

        self.assertTrue(loaded)
        self.assertEqual(packed, "new")
        self.assertEqual(leftovers, [])

    def test_missing_or_failed_load_keeps_fallback_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=os.path.join(tmp, "models"))
            self.assertFalse(ranker.load_persisted_models())

            models_dir = self._make_model_files(tmp)
            old_morfessor = object()
            old_klm = object()
            ranker._morfessor = old_morfessor
            ranker._klm_morph = old_klm
            ranker._use_perplexity = True
            ranker._trainer = _PersistedModelTrainer(error=RuntimeError("bad model"))

            self.assertFalse(ranker.load_persisted_models())
            state = ranker.get_scoring_state()

        self.assertIs(state["morfessor"], old_morfessor)
        self.assertIs(state["klm_morph"], old_klm)
        self.assertTrue(state["use_perplexity"])


class _StagingTrainer:
    def __init__(self, models_dir, fail_lm=False):
        self.models_dir = models_dir
        self.fail_lm = fail_lm

    def train_morfessor_from_texts(self, texts):
        with open(os.path.join(self.models_dir, "morfessor.pickle"), "w") as handle:
            handle.write("new-morfessor")
        return _FakeMorfessor()

    def train_morfessor_lm(self, texts):
        if self.fail_lm:
            raise RuntimeError("lm failed")
        with open(os.path.join(self.models_dir, "klm_morph.bin"), "w") as handle:
            handle.write("new-klm")
        return object()


class StagedTrainingTests(unittest.TestCase):
    def test_successful_training_publishes_files_and_swaps_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            os.makedirs(models_dir)
            with open(os.path.join(models_dir, "old-only.txt"), "w") as handle:
                handle.write("old")
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            old_morfessor = object()
            old_klm = object()
            ranker._morfessor = old_morfessor
            ranker._klm_morph = old_klm
            ranker._use_perplexity = True
            ranker._trainer_factory = lambda staging: _StagingTrainer(staging)

            ranker._train_bootstrap(["Import."], ["Approved."])
            state = ranker.get_scoring_state()
            with open(os.path.join(models_dir, "morfessor.pickle")) as handle:
                packed = handle.read()
            with open(os.path.join(models_dir, "klm_morph.bin")) as handle:
                lm = handle.read()
            marker_exists = os.path.exists(
                os.path.join(models_dir, TOKENIZATION_VERSION_FILE)
            )
            old_only_exists = os.path.exists(
                os.path.join(models_dir, "old-only.txt")
            )
            leftovers = [
                name for name in os.listdir(tmp) if name.startswith(".models-")
            ]

        self.assertEqual(packed, "new-morfessor")
        self.assertEqual(lm, "new-klm")
        self.assertTrue(marker_exists)
        self.assertFalse(old_only_exists)
        self.assertEqual(leftovers, [])
        self.assertIsNot(state["morfessor"], old_morfessor)
        self.assertIsNot(state["klm_morph"], old_klm)
        self.assertTrue(state["use_perplexity"])

    def test_bootstrap_without_approved_removes_stale_kenlm(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            os.makedirs(models_dir)
            for name in ("klm_morph.bin", "klm_morph.arpa"):
                with open(os.path.join(models_dir, name), "w") as handle:
                    handle.write("stale")
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            ranker._trainer_factory = lambda staging: _StagingTrainer(staging)

            ranker._train_bootstrap(["Import only."], [])
            state = ranker.get_scoring_state()
            klm_exists = os.path.exists(os.path.join(models_dir, "klm_morph.bin"))
            arpa_exists = os.path.exists(os.path.join(models_dir, "klm_morph.arpa"))
            morfessor_exists = os.path.exists(
                os.path.join(models_dir, "morfessor.pickle")
            )

        self.assertIsNone(state["klm_morph"])
        self.assertFalse(state["use_perplexity"])
        self.assertFalse(klm_exists)
        self.assertFalse(arpa_exists)
        self.assertTrue(morfessor_exists)

    def test_failed_training_keeps_old_state_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            os.makedirs(models_dir)
            for name, payload in (
                ("morfessor.pickle", "old-morfessor"),
                ("klm_morph.bin", "old-klm"),
            ):
                with open(os.path.join(models_dir, name), "w") as handle:
                    handle.write(payload)
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            old_morfessor = object()
            old_klm = object()
            ranker._morfessor = old_morfessor
            ranker._klm_morph = old_klm
            ranker._use_perplexity = True
            ranker._trainer_factory = lambda staging: _StagingTrainer(
                staging, fail_lm=True,
            )

            with self.assertRaises(RuntimeError):
                ranker._train_bootstrap(["Import."], ["Approved."])
            state = ranker.get_scoring_state()
            with open(os.path.join(models_dir, "morfessor.pickle")) as handle:
                packed = handle.read()
            with open(os.path.join(models_dir, "klm_morph.bin")) as handle:
                lm = handle.read()

        self.assertIs(state["morfessor"], old_morfessor)
        self.assertIs(state["klm_morph"], old_klm)
        self.assertTrue(state["use_perplexity"])
        self.assertEqual(packed, "old-morfessor")
        self.assertEqual(lm, "old-klm")

    def test_failed_directory_publish_restores_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            os.makedirs(models_dir)
            for name, payload in (
                ("morfessor.pickle", "old-morfessor"),
                ("klm_morph.bin", "old-klm"),
            ):
                with open(os.path.join(models_dir, name), "w") as handle:
                    handle.write(payload)
            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            old_morfessor = object()
            old_klm = object()
            ranker._morfessor = old_morfessor
            ranker._klm_morph = old_klm
            ranker._use_perplexity = True
            ranker._trainer_factory = lambda staging: _StagingTrainer(staging)

            original_replace = os.replace

            def fail_staging_replace(source, destination):
                if (
                    os.path.basename(source).startswith(".models-staging-")
                    and os.path.abspath(destination) == os.path.abspath(models_dir)
                ):
                    raise OSError("publish failed")
                return original_replace(source, destination)

            with mock.patch.object(
                sentence_ranker_module.os,
                "replace",
                side_effect=fail_staging_replace,
            ):
                with self.assertRaises(OSError):
                    ranker._train_bootstrap(["Import."], ["Approved."])

            state = ranker.get_scoring_state()
            with open(os.path.join(models_dir, "morfessor.pickle")) as handle:
                packed = handle.read()
            with open(os.path.join(models_dir, "klm_morph.bin")) as handle:
                lm = handle.read()
            leftovers = [
                name for name in os.listdir(tmp) if name.startswith(".models-")
            ]

        self.assertIs(state["morfessor"], old_morfessor)
        self.assertIs(state["klm_morph"], old_klm)
        self.assertTrue(state["use_perplexity"])
        self.assertEqual(packed, "old-morfessor")
        self.assertEqual(lm, "old-klm")
        self.assertEqual(leftovers, [])


class PhaseAwareTrainingTests(unittest.TestCase):
    def setUp(self):
        self.project = _FakeProject()
        self.project._dispatched_indices = set()
        self.project._rebuilding = False

    def test_bootstrap_trains_morfessor_on_import_and_kenlm_on_approved_only(self):
        self.project._tokenizer_texts = ["Import one.", "Corrected import."]
        self.project._approved_texts = ["Corrected import."]
        self.project._all_import_reviewed = False

        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 1)
        self.assertEqual(
            self.project.ranker.trained_texts,
            ["Import one.", "Corrected import."],
        )
        self.assertEqual(
            self.project.ranker.trained_approved,
            ["Corrected import."],
        )
        self.assertEqual(self.project.ranker.trained_phase, "bootstrap")
        self.assertEqual(self.project.model_phase, "bootstrap")

    def test_bootstrap_logs_start_counts_before_training(self):
        self.project._tokenizer_texts = ["Import one.", "Import two."]
        self.project._approved_texts = ["Import two."]

        with self.assertLogs(background.logger, level="INFO") as logs:
            background.train_project_models(self.project)

        messages = "\n".join(logs.output)
        self.assertIn("Training decision: phase=bootstrap", messages)
        self.assertIn("Bootstrap training starting: 2 tokenizer sentences", messages)

    def test_final_retrain_runs_only_after_every_import_is_reviewed(self):
        self.project._tokenizer_texts = ["Import one."]
        self.project._approved_texts = ["Approved one."]
        self.project._all_import_reviewed = False

        background.train_project_models(self.project)
        self.assertEqual(self.project.ranker.trained_phase, "bootstrap")
        self.assertEqual(self.project.model_phase, "bootstrap")

        self.project._tokenizer_texts = ["Approved one."]
        self.project._all_import_reviewed = True
        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 2)
        self.assertEqual(
            self.project.ranker.trained_texts, ["Approved one."],
        )
        self.assertEqual(self.project.ranker.trained_phase, "approved_only")
        self.assertEqual(self.project.model_phase, "approved_only")

    def test_approved_only_uses_tokenizer_corpus_and_approved_lm(self):
        self.project.config["model_phase"] = "approved_only"
        self.project._tokenizer_texts = ["Full tokenizer corpus."]
        self.project._approved_texts = ["Approved corrected."]

        background.train_project_models(self.project)

        self.assertEqual(
            self.project.ranker.trained_texts, ["Full tokenizer corpus."],
        )
        self.assertEqual(
            self.project.ranker.trained_approved, ["Approved corrected."],
        )
        self.assertEqual(self.project.ranker.trained_phase, "approved_only")
        self.assertEqual(self.project.model_phase, "approved_only")

    def test_empty_approved_retrains_tokenizer_without_lm(self):
        self.project.config["model_phase"] = "approved_only"
        self.project._tokenizer_texts = ["Remaining import."]
        self.project._approved_texts = []
        self.project.ranker._has_trained_pair = True

        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 1)
        self.assertEqual(
            self.project.ranker.trained_texts, ["Remaining import."],
        )
        self.assertEqual(self.project.ranker.trained_approved, [])
        self.assertEqual(self.project.ranker.trained_phase, "approved_only")
        self.assertEqual(self.project.model_phase, "approved_only")

    def test_empty_approved_without_pair_builds_import_only_morfessor(self):
        self.project._tokenizer_texts = ["Import only."]
        self.project._approved_texts = []
        self.project.ranker._has_trained_pair = False

        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 1)
        self.assertEqual(self.project.ranker.trained_texts, ["Import only."])
        self.assertEqual(self.project.ranker.trained_approved, [])
        self.assertEqual(self.project.ranker.trained_phase, "bootstrap")

    def test_empty_approved_and_tokenizer_clears_models(self):
        self.project._tokenizer_texts = []
        self.project._approved_texts = []

        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 0)
        self.assertEqual(self.project.ranker.clear_count, 1)

    def test_approved_only_empty_corpora_clears_models(self):
        self.project.config["model_phase"] = "approved_only"
        self.project._tokenizer_texts = []
        self.project._approved_texts = []

        background.train_project_models(self.project)

        self.assertEqual(self.project.ranker.train_count, 0)
        self.assertEqual(self.project.ranker.clear_count, 1)
        self.assertEqual(self.project.model_phase, "approved_only")

    def test_unmatched_approved_aborts_rebuild_before_training(self):
        state = project.ProjectState("Demo")
        state._sentences = [_sentence("book.pdf", "nested/book.pdf", 2, 1)]
        state.tagged_data = [{
            "corrected": "Unmatched.",
            "rejected": False,
            "source": {
                "file_name": "book.pdf",
                "relative_path": "nested/book.pdf",
                "page_nr": 9,
                "sentence_index": 1,
            },
        }]
        state.ranker = _FakeRanker()
        state._dispatched_indices = set()
        state._rebuilding = False

        with mock.patch.object(background, "save_crashing") as save_crashing:
            background.background_rebuild(state)

        save_crashing.assert_not_called()
        self.assertEqual(state.ranker.train_count, 0)


class _RecordingTrainer:
    def __init__(self):
        self.calls = []
        self.morfessor = _FakeMorfessor()
        self.sp = _FakeSp()
        self.klm_morph = _FakeKlm({"Approved <w>": 10.0})
        self.klm_sp = _FakeKlm({"Approved": 100.0})

    def train_morfessor_from_texts(self, texts):
        self.calls.append(("morfessor", list(texts)))
        return self.morfessor

    def train_spm_from_texts(self, texts):
        self.calls.append(("spm", list(texts)))
        return self.sp

    def train_morfessor_lm(self, texts):
        self.calls.append(("morfessor_lm", list(texts)))
        return self.klm_morph

    def train_spm_lm(self, texts):
        self.calls.append(("spm_lm", list(texts)))
        return self.klm_sp


class SentenceRankerPhaseTrainingTests(unittest.TestCase):
    def test_bootstrap_trains_only_morfessor_and_approved_morph_lm(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="morph")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer

            ranker._train_bootstrap(
                ["Import one.", "Approved one."], ["Approved one."],
            )

        self.assertEqual(
            trainer.calls,
            [
                ("morfessor", ["Import one.", "Approved one."]),
                ("morfessor_lm", ["Approved one."]),
            ],
        )
        self.assertIs(ranker._morfessor, trainer.morfessor)
        self.assertIs(ranker._klm_morph, trainer.klm_morph)
        self.assertTrue(ranker._use_perplexity)

    def test_final_morph_training_builds_only_morfessor_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="morph")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer

            ranker._train_approved_only(
                ["Import plus approved.", "Approved."], ["Approved."],
            )

        self.assertEqual(
            trainer.calls,
            [
                ("morfessor", ["Import plus approved.", "Approved."]),
                ("morfessor_lm", ["Approved."]),
            ],
        )
        self.assertEqual(ranker._tokenizer, "morph")
        self.assertIs(ranker._morfessor, trainer.morfessor)
        self.assertIs(ranker._klm_morph, trainer.klm_morph)
        self.assertIsNone(ranker._sp)
        self.assertIsNone(ranker._klm)
        expected = (0.7 * math.log(10.0) + 0.3 * 1) / 100.0
        self.assertAlmostEqual(ranker.score_sentence("Approved.", set()), expected)

    def test_bootstrap_spm_trains_only_spm_and_approved_spm_lm(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="spm")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer

            ranker._train_bootstrap(
                ["Import one.", "Approved one."], ["Approved."],
            )

        self.assertEqual(
            trainer.calls,
            [
                ("spm", ["Import one.", "Approved one."]),
                ("spm_lm", ["Approved."]),
            ],
        )
        self.assertIs(ranker._sp, trainer.sp)
        self.assertIs(ranker._klm, trainer.klm_sp)
        self.assertIsNone(ranker._morfessor)
        self.assertIsNone(ranker._klm_morph)
        self.assertTrue(ranker._use_perplexity)
        expected = (0.7 * math.log(100.0) + 0.3 * 1) / 100.0
        self.assertAlmostEqual(ranker.score_sentence("Approved.", set()), expected)

    def test_final_spm_training_builds_only_spm_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="spm")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer

            ranker._train_approved_only(
                ["Import plus approved.", "Approved."], ["Approved."],
            )

        self.assertEqual(
            trainer.calls,
            [
                ("spm", ["Import plus approved.", "Approved."]),
                ("spm_lm", ["Approved."]),
            ],
        )
        self.assertIs(ranker._sp, trainer.sp)
        self.assertIs(ranker._klm, trainer.klm_sp)
        self.assertIsNone(ranker._morfessor)
        self.assertIsNone(ranker._klm_morph)
        expected = (0.7 * math.log(100.0) + 0.3 * 1) / 100.0
        self.assertAlmostEqual(ranker.score_sentence("Approved.", set()), expected)

    def test_empty_tokenizer_clears_models_without_training(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "models")
            os.makedirs(models_dir)
            with open(os.path.join(models_dir, "morfessor.pickle"), "w") as handle:
                handle.write("old-tokenizer")
            with open(os.path.join(models_dir, "klm_morph.bin"), "w") as handle:
                handle.write("old-lm")

            ranker = SentenceRanker(models_dir=models_dir, tokenizer="morph")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer
            ranker._morfessor = trainer.morfessor
            ranker._klm_morph = trainer.klm_morph
            ranker._use_perplexity = True

            ranker._train_approved_only([], [])

            self.assertEqual(trainer.calls, [])
            self.assertIsNone(ranker._morfessor)
            self.assertIsNone(ranker._klm_morph)
            self.assertFalse(ranker._use_perplexity)
            self.assertFalse(os.path.exists(
                os.path.join(models_dir, "morfessor.pickle")
            ))
            self.assertFalse(os.path.exists(
                os.path.join(models_dir, "klm_morph.bin")
            ))

    def test_empty_approved_bootstrap_uses_novelty_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            ranker = SentenceRanker(models_dir=tmp, tokenizer="morph")
            trainer = _RecordingTrainer()
            ranker._trainer_factory = lambda _models_dir: trainer

            ranker._train_bootstrap(["Import only."], [])

        self.assertEqual(trainer.calls, [("morfessor", ["Import only."])])
        self.assertIsNone(ranker._klm_morph)
        self.assertFalse(ranker._use_perplexity)
        self.assertEqual(ranker.score_sentence("Import only.", set()), 2 / 3)


class ModelPhasePersistenceTests(unittest.TestCase):
    def test_model_phase_defaults_to_bootstrap_and_persists_approved_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = project.ProjectState("Demo")
            state.config_path = os.path.join(tmp, "config.json")
            state.config = {
                "ls_project_id": None,
                "batch_size": 5,
                "created_at": "",
                "model_phase": "bootstrap",
            }

            self.assertEqual(state.model_phase, "bootstrap")
            state.set_model_phase("approved_only")

            with open(state.config_path, encoding="utf-8") as handle:
                saved = json.load(handle)
        self.assertEqual(saved["model_phase"], "approved_only")
        self.assertEqual(state.model_phase, "approved_only")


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

    def test_choice_env_parser_accepts_default_and_case_insensitive_values(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                ranker_config._parse_choice_env(
                    "TOKENIZER", "morph", {"morph", "spm"},
                ),
                "morph",
            )
        with mock.patch.dict(os.environ, {"TOKENIZER": " SPM "}, clear=True):
            self.assertEqual(
                ranker_config._parse_choice_env(
                    "TOKENIZER", "morph", {"morph", "spm"},
                ),
                "spm",
            )

    def test_choice_env_parser_rejects_invalid_values(self):
        for raw in ("", "bert", "morph spm"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"TOKENIZER": raw}, clear=True):
                    with self.assertRaises(ValueError):
                        ranker_config._parse_choice_env(
                            "TOKENIZER", "morph", {"morph", "spm"},
                        )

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




class SetupDispatchTests(unittest.TestCase):
    def _project(self, dispatched):
        project = _FakeProject()
        project._dispatched_indices = set(dispatched)
        return project

    def test_setup_always_dispatches_even_with_dispatched_indices(self):
        project = self._project({0, 1})
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "dispatch_batch") as dispatch, \
             mock.patch.object(handlers.request, "args", {}, create=True), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_setup("Demo")

        dispatch.assert_called_once_with(project)
        self.assertEqual(response, {"model_version": "ranker_v1"})

    def test_setup_dispatches_when_no_indices_are_dispatched(self):
        project = self._project(set())
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "dispatch_batch") as dispatch, \
             mock.patch.object(handlers.request, "args", {}, create=True), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                handlers.handle_setup("Demo")

        dispatch.assert_called_once_with(project)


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

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "dispatch_batch") as dispatch,              mock.patch.object(handlers, "get_next_batch", return_value=[
                 {"idx": 0, "score": 1.0},
             ]) as next_batch,              mock.patch.object(handlers, "build_ls_tasks", return_value=[
                 {"data": {"raw_text": "Ana Sözü bir."}},
             ]),              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response["result"], "ok")
        self.assertEqual(project.config["ls_project_id"], "1")
        self.assertTrue(project.config["created_at"])
        dispatch.assert_not_called()
        next_batch.assert_called_once_with(project, 5)
        import_tasks.assert_called_once_with(
            id=1, request=[{"data": {"raw_text": "Ana Sözü bir."}}],
        )
        self.assertEqual(project._dispatched_indices, {0})

    def test_push_dispatches_configured_batch_size(self):
        project = self._project(ls_project_id="7")
        project.config["batch_size"] = 2
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )
        entries = [
            {"idx": 0, "score": 1.0, "tx_id": "tx"},
            {"idx": 1, "score": 0.5, "tx_id": "tx"},
        ]
        tasks = [
            {"data": {"raw_text": "First."}},
            {"data": {"raw_text": "Second."}},
        ]

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "get_next_batch", return_value=entries) as next_batch, \
             mock.patch.object(handlers, "build_ls_tasks", return_value=tasks), \
             mock.patch.object(handlers, "mark_batch_success") as success, \
             mock.patch.object(handlers, "mark_batch_fail") as failure, \
             mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        next_batch.assert_called_once_with(project, 2)
        import_tasks.assert_called_once_with(id=7, request=tasks)
        success.assert_called_once_with(project, "tx")
        failure.assert_not_called()
        self.assertEqual(project._dispatched_indices, {0, 1})
        self.assertEqual(response["count"], 2)
        self.assertEqual(response["indices"], [0, 1])
        self.assertEqual(response["index"], 0)
        self.assertEqual(response["message"], "Pushed 2 sentences")

    def test_push_with_empty_queue_returns_message_without_import(self):
        project = self._project(ls_project_id="7")
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )

        with mock.patch.object(handlers, "project_registry", registry), \
             mock.patch.object(handlers, "get_next_batch", return_value=[]), \
             mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls), \
             mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response["result"], "ok")
        self.assertEqual(
            response["message"], "No undispatched sentences remaining",
        )
        import_tasks.assert_not_called()

    def test_push_without_setup_returns_push_error_when_project_id_missing(self):
        project = self._project()
        registry = _FakeRegistry(project)
        app = flask.Flask(__name__)
        import_tasks = mock.Mock()
        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "dispatch_batch") as dispatch,              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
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

        with mock.patch.object(handlers, "project_registry", registry),              mock.patch.object(handlers, "_configure_project") as configure,              mock.patch.object(handlers, "get_next_batch", return_value=[
                 {"idx": 0, "score": 1.0},
             ]),              mock.patch.object(handlers, "build_ls_tasks", return_value=[
                 {"data": {"raw_text": "Ana Sözü bir."}},
             ]),              mock.patch.object(handlers.label_studio, "instance", return_value=fake_ls),              mock.patch.object(handlers, "jsonify", side_effect=lambda value: value):
            with app.test_request_context(json={"project": "1"}):
                response = handlers.handle_push("Demo")

        self.assertEqual(response["result"], "ok")
        configure.assert_not_called()
        import_tasks.assert_called_once()
        self.assertEqual(import_tasks.call_args.kwargs["id"], 7)




class DispatchTransactionRepositoryTests(unittest.TestCase):
    def test_status_transitions_retry_claim_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dispatch.sqlite3"
            repo = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(path)
            identity = dispatch_tx.SourceIdentity("book.pdf", "nested/book.pdf", 2, 1)
            transaction = repo.create_transaction([identity])

            self.assertEqual(transaction.status, dispatch_tx.IN_PROGRESS)
            self.assertEqual(repo.load_active(), [transaction])
            self.assertFalse(repo.claim_fail(transaction.tx_id))

            repo.mark_fail(transaction.tx_id, "boom")
            failed = repo.get_transaction(transaction.tx_id)
            self.assertEqual(failed.status, dispatch_tx.FAIL)
            self.assertEqual(failed.error, "boom")

            self.assertTrue(repo.claim_fail(transaction.tx_id))
            self.assertFalse(repo.claim_fail(transaction.tx_id))
            self.assertTrue(repo.mark_success(transaction.tx_id))
            self.assertEqual(repo.load_successful()[0].status, dispatch_tx.SUCCESS)
            self.assertEqual(repo.all_item_identities(), {identity})
            repo.close()

            reopened = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(path)
            successful = reopened.load_successful()
            self.assertEqual(len(successful), 1)
            self.assertEqual(successful[0].items, (identity,))
            reopened.close()

    def test_duplicate_source_identity_is_rejected(self):
        repo = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(":memory:")
        identity = dispatch_tx.SourceIdentity("book.pdf", "nested/book.pdf", 2, 1)
        repo.create_transaction([identity])
        with self.assertRaises(sqlite3.IntegrityError):
            repo.create_transaction([identity])
        self.assertEqual(len(repo.load_by_status(dispatch_tx.IN_PROGRESS)), 1)
        repo.close()


class DispatchTransactionManagerTests(unittest.TestCase):
    def test_manager_claims_and_marks_the_same_transaction(self):
        repo = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(":memory:")
        manager = dispatch_tx_manager.DispatchTxManager(repo)
        identity = dispatch_tx.SourceIdentity("book.pdf", "book.pdf", 1, 1)

        transaction = manager.claim([identity])
        self.assertEqual(manager.load_active()[0].tx_id, transaction.tx_id)
        manager.fail(transaction.tx_id, "failed")
        self.assertEqual(manager.load_by_status(dispatch_tx.FAIL)[0].tx_id, transaction.tx_id)
        self.assertTrue(manager.claim_retry(transaction.tx_id))
        manager.success(transaction.tx_id)
        self.assertEqual(manager.load_successful()[0].tx_id, transaction.tx_id)
        repo.close()


def _dispatch_sentence(index, file_name="book.pdf", relative_path="book.pdf",
                       page_nr=1, sentence_index=None):
    if sentence_index is None:
        sentence_index = index + 1
    return {
        "index": index,
        "text": f"Sentence {index}.",
        "file_name": file_name,
        "relative_path": relative_path,
        "page_nr": page_nr,
        "sentence_index": sentence_index,
        "total": 10,
        "data": {},
        "tags": [],
    }


class DispatchTransactionIntegrationTests(unittest.TestCase):
    def _project(self, sentences):
        return types.SimpleNamespace(
            name="Demo",
            config={"ls_project_id": 1, "batch_size": 2},
            _sentences=sentences,
            _dispatched_indices=set(),
            _cached_scores=[],
            known_words=set(),
            _dispatch_lock=threading.RLock(),
            _dispatch_worker_lock=threading.Lock(),
        )

    def test_get_next_batch_claims_disjoint_transactions_and_never_trains(self):
        project = self._project([
            _dispatch_sentence(0),
            _dispatch_sentence(1, sentence_index=2),
            _dispatch_sentence(2, sentence_index=3),
        ])
        repo = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(":memory:")
        project.dispatch_tx_manager = dispatch_tx_manager.DispatchTxManager(repo)

        with mock.patch.object(background, "start_background_rebuild") as train:
            first = dispatch.get_next_batch(project, 1)
            second = dispatch.get_next_batch(project, 1)

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first[0]["tx_id"], second[0]["tx_id"])
        self.assertNotEqual(first[0]["idx"], second[0]["idx"])
        train.assert_not_called()
        repo.close()

    def test_failed_dispatch_retries_the_same_transaction(self):
        project = self._project([_dispatch_sentence(0)])
        repo = dispatch_tx_sqlite.SQLiteDispatchTransactionRepository(":memory:")
        project.dispatch_tx_manager = dispatch_tx_manager.DispatchTxManager(repo)
        calls = []

        def import_tasks(*args, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("LS unavailable")

        fake_ls = types.SimpleNamespace(
            projects=types.SimpleNamespace(import_tasks=import_tasks),
        )
        with mock.patch.object(dispatch.label_studio, "instance", return_value=fake_ls):
            self.assertFalse(dispatch.dispatch_batch(project))
            failed = repo.load_by_status(dispatch_tx.FAIL)
            self.assertEqual(len(failed), 1)
            tx_id = failed[0].tx_id

            self.assertEqual(dispatch.retry_active_transactions(project), 1)

        successful = repo.load_successful()
        self.assertEqual(len(successful), 1)
        self.assertEqual(successful[0].tx_id, tx_id)
        repo.close()

    def test_dispatch_worker_drops_duplicate_trigger_while_active(self):
        project = self._project([_dispatch_sentence(0)])
        entered = threading.Event()
        release = threading.Event()

        def blocking_next_batch(project, batch_size):
            entered.set()
            release.wait(2)
            return []

        with mock.patch.object(
            dispatch, "get_next_batch", side_effect=blocking_next_batch,
        ):
            thread = threading.Thread(
                target=dispatch.dispatch_batch, args=(project,), daemon=True,
            )
            thread.start()
            self.assertTrue(entered.wait(2))
            self.assertFalse(dispatch.dispatch_batch(project))
            release.set()
            thread.join(2)

        self.assertFalse(thread.is_alive())


class AsyncWebhookTests(unittest.TestCase):
    def setUp(self):
        self.project = _FakeProject()
        self.project._rebuilding = True
        self.registry = _FakeRegistry(self.project)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project.manual_corpus = manual_corpus.ManualCorpusStore(
            self.project,
            Path(self.tmp.name) / "manual_corpus.sqlite3",
            Path(self.tmp.name) / "manual.json",
            self.project.tagged_data,
        )
        self.addCleanup(self.project.manual_corpus.close)
        self.app = flask.Flask(__name__)

    def _payload(self):
        return {
            "action": "ANNOTATION_CREATED",
            "annotation": {
                "author": dict(_AUTHOR),
                "result": [
                    {
                        "from_name": "curated",
                        "value": {"text": ["İkinci cümle."]},
                    }
                ]
            },
            "task": {
                "id": 7,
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

    def test_webhook_returns_201_during_training_and_when_scheduling_raises(self):
        with mock.patch.object(handlers, "project_registry", self.registry), \
                mock.patch.object(
                    handlers.label_studio, "resolve_user", return_value="annotator",
                ), \
                mock.patch.object(
                    handlers, "schedule_async_dispatch",
                    side_effect=RuntimeError("cannot schedule"),
                ):
            with self.app.test_request_context(json=self._payload()):
                response = handlers.handle_webhook("Demo")

        self.assertEqual(response[1], 201)
        self.assertEqual(len(self.project.tagged_data), 1)
        self.assertTrue(self.project._rebuilding)


class DispatchStatePersistenceTests(unittest.TestCase):
    def test_claimed_identity_survives_reload_and_stays_out_of_pending(self):
        tasks = [
            {"data": {
                "raw_text": f"Sentence {index}.",
                "file_name": "book.pdf",
                "relative_path": "book.pdf",
                "page_nr": 1,
                "sentence_index": index + 1,
                "total_sentences": 3,
            }}
            for index in range(3)
        ]

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "Demo"
            project_dir.mkdir()
            (project_dir / "import.json").write_text(
                json.dumps(tasks), encoding="utf-8",
            )

            with mock.patch.object(project, "RANKER_PROJECTS_DIR", tmp), \
                    mock.patch.object(project, "SentenceRanker", _FakeRanker), \
                    mock.patch.object(background, "start_background_rebuild"), \
                    mock.patch.object(dispatch, "start_retry_loop"):
                registry = project.ProjectRegistry()
                loaded = registry.load_or_create("Demo")
                identity = dispatch_tx.SourceIdentity.from_sentence(
                    loaded._sentences[0],
                )
                transaction = loaded.dispatch_tx_manager.claim([identity])
                loaded.mark_dispatched([0])

                self.assertEqual(loaded.pending_indices, {1, 2})
                loaded.dispatch_tx_manager.close()

                reloaded = project.ProjectRegistry().load_or_create("Demo")

        self.assertEqual(reloaded._dispatched_indices, {0})
        self.assertEqual(reloaded.pending_indices, {1, 2})
        active = reloaded.dispatch_tx_manager.load_active()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].tx_id, transaction.tx_id)
        reloaded.dispatch_tx_manager.close()


if __name__ == "__main__":
    unittest.main()
