import unittest

from ranker_server_files.nlp.scorer import SentenceScorer, tokenize_morph
from ranker_server_files.nlp.utils import (
    MORFESSOR_NUMBER_PLACEHOLDER,
    SPM_NUMBER_PLACEHOLDER,
    extract_words,
    is_numeric_token,
    normalize_lm_text,
    normalize_numbers_for_lm,
    replace_numeric_token,
    strip_outer_punctuation,
)


class _PassthroughMorfessor:
    def viterbi_segment(self, word):
        return [word], None


class _AtomicMorfessor:
    def viterbi_segment(self, word):
        if MORFESSOR_NUMBER_PLACEHOLDER in word:
            raise AssertionError("placeholder must not be segmented")
        return [word], None


class _RecordingKlm:
    def __init__(self, perplexity=10.0):
        self._perplexity = perplexity
        self.seen = []

    def perplexity(self, text):
        self.seen.append(text)
        return self._perplexity


class NumberNormalizationTests(unittest.TestCase):
    def test_replaces_numeric_stems_and_preserves_affixes_and_units(self):
        cases = {
            "19-da": "数-da",
            "1-ci": "数-ci",
            "2016-cı": "数-cı",
            "2017'den": "数'den",
            "21:00-dä": "数-dä",
            "13%-ti": "数%-ti",
            "1615gr": "数gr",
            "39°C": "数°C",
            "1A": "数A",
            "15th": "数th",
            "50-ci-60-cı": "数-ci-数-cı",
            "1946-1947": "数",
            "27.11.2026": "数",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertTrue(is_numeric_token(original))
                self.assertEqual(
                    replace_numeric_token(original, MORFESSOR_NUMBER_PLACEHOLDER),
                    expected,
                )

    def test_spm_placeholder_uses_same_rules(self):
        self.assertEqual(
            replace_numeric_token("19-da,", SPM_NUMBER_PLACEHOLDER),
            "<|number|>-da,",
        )
        self.assertEqual(
            normalize_numbers_for_lm("Paası 1615gr, 2024.", SPM_NUMBER_PLACEHOLDER),
            "Paası <|number|>gr, <|number|>.",
        )

    def test_keeps_names_codes_and_urls(self):
        unchanged = [
            "COVID-19",
            "COVİD-19",
            "U-20",
            "L57",
            "G20",
            "M3",
            "H2O",
            "89/686/CEE",
            "2015-09-15.html",
            "2016-ci-yilda-olacek/",
        ]
        for token in unchanged:
            with self.subTest(token=token):
                self.assertFalse(is_numeric_token(token))
                self.assertEqual(
                    replace_numeric_token(token, MORFESSOR_NUMBER_PLACEHOLDER),
                    token,
                )

    def test_preserves_outer_punctuation(self):
        self.assertEqual(
            replace_numeric_token('"2024"', MORFESSOR_NUMBER_PLACEHOLDER),
            '"数"',
        )
        self.assertEqual(
            replace_numeric_token("19-da,", MORFESSOR_NUMBER_PLACEHOLDER),
            "数-da,",
        )
        self.assertEqual(
            replace_numeric_token("64s.", MORFESSOR_NUMBER_PLACEHOLDER),
            "数s.",
        )

    def test_strip_outer_punctuation_keeps_internal_marks(self):
        cases = {
            "word,": "word",
            '"word"': "word",
            "(word).": "word",
            "19-da": "19-da",
            "2024-cı": "2024-cı",
            "...": "",
        }
        for token, expected in cases.items():
            with self.subTest(token=token):
                self.assertEqual(strip_outer_punctuation(token), expected)

    def test_normalize_lm_text_strips_outer_punctuation_and_numbers(self):
        self.assertEqual(
            normalize_lm_text(
                '"Paası" 1615gr, 2024. (19-da) ...',
                SPM_NUMBER_PLACEHOLDER,
            ),
            "Paası <|number|>gr <|number|> <|number|>-da",
        )

    def test_extract_words_skips_numbers_and_placeholders(self):
        words = extract_words(
            "Ana 19-da, 1615gr COVID-19 2024. 3D 15th "
            "数-da <|number|>-da söz"
        )
        self.assertEqual(words, {"ana", "covid-19", "söz"})

    def test_tokenize_morph_keeps_placeholder_atomic(self):
        self.assertEqual(
            tokenize_morph(MORFESSOR_NUMBER_PLACEHOLDER, _AtomicMorfessor()),
            "数 <w>",
        )

    def test_tokenize_morph_keeps_placeholder_atomic_in_affixed_token(self):
        self.assertEqual(
            tokenize_morph("数-da", _AtomicMorfessor()),
            "数 -da <w>",
        )

    def test_score_sentence_normalizes_different_numbers_identically(self):
        scorer = SentenceScorer()
        klm = _RecordingKlm()
        morfessor = _PassthroughMorfessor()

        first = scorer.score_sentence(
            "Paası 2024 ley.", set(), True, klm, morfessor,
        )
        second = scorer.score_sentence(
            "Paası 2025 ley.", set(), True, klm, morfessor,
        )

        self.assertEqual(first, second)
        self.assertEqual(klm.seen[0], "Paası <w> 数 <w> ley <w>")
        self.assertEqual(klm.seen[1], "Paası <w> 数 <w> ley <w>")

    def test_legacy_morph_score_keeps_affixes_in_lm_text(self):
        scorer = SentenceScorer()
        _, _, _, tokenized = scorer.score_sentence_morph(
            "Paası 19-da 1615gr COVID-19 2024.",
            _PassthroughMorfessor(),
        )
        self.assertEqual(
            tokenized,
            "Paası <w> 数 -da <w> 数 gr <w> COVID-19 <w> 数 <w>",
        )


if __name__ == "__main__":
    unittest.main()


class TrainerNumberNormalizationTests(unittest.TestCase):
    @staticmethod
    def _load_trainer_module():
        import importlib.util
        import sys
        import types
        from pathlib import Path
        from unittest import mock

        fake_kenlm = types.ModuleType("kenlm")
        fake_kenlm.Model = object

        fake_morfessor = types.ModuleType("morfessor")
        fake_morfessor.io_calls = []

        class _FakeBaselineModel:
            def load_data(self, data):
                self.data = data

            def train_batch(self):
                pass

        class _FakeMorfessorIO:
            def write_binary_model_file(self, path, model):
                fake_morfessor.io_calls.append((path, model))

        fake_morfessor.BaselineModel = _FakeBaselineModel
        fake_morfessor.MorfessorIO = _FakeMorfessorIO

        fake_spm = types.ModuleType("sentencepiece")
        fake_spm.calls = []

        class _FakeSpTrainer:
            @staticmethod
            def train(**kwargs):
                fake_spm.calls.append(kwargs)

        class _FakeSpProcessor:
            def __init__(self, model_file):
                self.model_file = model_file

        fake_spm.SentencePieceTrainer = _FakeSpTrainer
        fake_spm.SentencePieceProcessor = _FakeSpProcessor

        path = (
            Path(__file__).resolve().parent.parent
            / "ranker_server_files" / "nlp" / "trainer.py"
        )
        spec = importlib.util.spec_from_file_location(
            "trainer_number_normalization_test", path,
        )
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {
            "kenlm": fake_kenlm,
            "morfessor": fake_morfessor,
            "sentencepiece": fake_spm,
        }):
            spec.loader.exec_module(module)
        return module

    def test_morph_training_uses_morph_placeholder(self):
        import os
        import tempfile
        from unittest import mock

        module = self._load_trainer_module()
        with tempfile.TemporaryDirectory() as tmp:
            trainer = module.SentenceTrainer(tmp, tokenizer="morph")
            trainer.train_morfessor = mock.Mock(return_value="morfessor")
            trainer.train_klm_morph = mock.Mock(return_value="klm")

            models = trainer.train(["Paası 2024 ley.", "19-da 1615gr"])

            trainer.train_klm_morph.assert_called_once_with(
                ["Paası 数 ley", "数-da 数gr"],
            )
            self.assertEqual(models, {"morfessor": "morfessor", "klm_morph": "klm"})
            with open(os.path.join(tmp, "train.txt"), encoding="utf-8") as f:
                self.assertEqual(
                    f.read().splitlines(),
                    ["Paası 数 ley", "数-da 数gr"],
                )

            trainer.train_klm_morph.reset_mock()
            trainer.train(["Paası 2025 ley.", "20-da"])
            trainer.train_klm_morph.assert_called_once_with(
                ["Paası 数 ley", "数-da"],
            )

    def test_morph_training_saves_morfessor_model(self):
        import os
        import tempfile

        module = self._load_trainer_module()
        module.morfessor.io_calls.clear()
        with tempfile.TemporaryDirectory() as tmp:
            train_file = os.path.join(tmp, "train.txt")
            with open(train_file, "w", encoding="utf-8") as f:
                f.write("Ana söz.\n")

            trainer = module.SentenceTrainer(tmp, tokenizer="morph")
            model = trainer.train_morfessor(train_file)

        self.assertEqual(
            module.morfessor.io_calls,
            [(os.path.join(tmp, "morfessor.pickle"), model)],
        )

    def test_spm_training_uses_spm_placeholder(self):
        import tempfile
        from unittest import mock

        module = self._load_trainer_module()
        with tempfile.TemporaryDirectory() as tmp:
            trainer = module.SentenceTrainer(tmp, tokenizer="spm")
            trainer.train_sp = mock.Mock(return_value="sp")
            trainer.train_klm = mock.Mock(return_value="klm")

            models = trainer.train(["Paası 2024 ley.", "19-da 1615gr"])

            trainer.train_klm.assert_called_once_with(
                ["Paası <|number|> ley", "<|number|>-da <|number|>gr"],
            )
            self.assertEqual(models, {"sp": "sp", "klm": "klm"})

    def test_tokenized_files_inject_placeholder_when_absent(self):
        import os
        import tempfile

        module = self._load_trainer_module()

        class _Morfessor:
            def viterbi_segment(self, word):
                return [word], None

        class _Sp:
            def encode_as_pieces(self, text):
                return [text]

        with tempfile.TemporaryDirectory() as tmp:
            trainer = module.SentenceTrainer(tmp, tokenizer="morph")
            morph_path = trainer.write_tokenized_file_morph(["Ana söz."], _Morfessor())
            with open(morph_path, encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["Ana <w> söz. <w>", "数 <w>"])

            sp_path = trainer.write_tokenized_file(["Ana söz."], _Sp())
            with open(sp_path, encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["Ana söz.", "<|number|>"])

    def test_write_train_file_creates_missing_models_directory(self):
        import os
        import tempfile

        module = self._load_trainer_module()
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = os.path.join(tmp, "nested", "models")
            trainer = module.SentenceTrainer(models_dir, tokenizer="morph")

            train_file = trainer.write_train_file(["Ana söz."])

            self.assertTrue(os.path.isdir(models_dir))
            with open(train_file, encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["Ana söz."])

    def test_train_sp_registers_custom_number_symbol(self):
        import os
        import tempfile

        module = self._load_trainer_module()
        with tempfile.TemporaryDirectory() as tmp:
            train_file = os.path.join(tmp, "train.txt")
            with open(train_file, "w", encoding="utf-8") as f:
                f.write("Ana söz.\n")

            trainer = module.SentenceTrainer(tmp, tokenizer="spm")
            trainer.train_sp(train_file)

            self.assertEqual(
                module.spm.calls[0]["user_defined_symbols"],
                ["<|number|>"],
            )
