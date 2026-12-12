import json
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ranker_server_files import background
from ranker_server_files.nlp.scorer import SentenceScorer, tokenize_morph
from ranker_server_files.nlp.sentence_splitter import _split_sentences
from ranker_server_files.nlp.utils import extract_words, normalize_lm_text

try:
    import morfessor as _morfessor
except Exception:
    _morfessor = None


FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "gagauz_200.json"
LOREM_PATH = (
    REPO_ROOT
    / "ranker_server_files"
    / "LM number fitler test"
    / "texts"
    / "lorem_ipsum.txt"
)
KENLM_CANDIDATES = (
    REPO_ROOT / "lm_validator" / "kenlm" / "build" / "bin",
    Path("/workspace/corpus_foundation/lm_validator/vcpkg/installed/x64-linux/tools/kenlm"),
)
KENLM_BIN = next(
    (
        candidate
        for candidate in KENLM_CANDIDATES
        if all((candidate / name).exists() for name in ("lmplz", "build_binary", "query"))
    ),
    None,
)
MORFESSOR_PLACEHOLDER = "\u6570"
STRICT_TOP_N = 10


def load_fixture_texts():
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return payload["texts"]


class _SortRanker:
    def __init__(self):
        self.train_count = 0

    def has_trained_pair(self):
        return False

    def _train_bootstrap(self, tokenizer_texts, approved_texts):
        self.train_count += 1

    def score_sentence(self, text, known_words):
        return (len(text) * 37 % 101) / 101.0


class _SortProject:
    name = "SortDemo"

    def __init__(self, texts):
        self.config = {"model_phase": "bootstrap"}
        self.ranker = _SortRanker()
        self.known_words = set()
        self._sentences = [
            {
                "index": index,
                "text": text,
                "file_name": "fixture.pdf",
                "relative_path": "fixture.pdf",
                "page_nr": 0,
                "sentence_index": index + 1,
                "total": len(texts),
            }
            for index, text in enumerate(texts)
        ]
        self._dispatched_indices = set()
        self._cached_scores = []
        self._tokenizer_texts = ["Import sentence."]
        self._approved_texts = ["Approved sentence."]
        self._all_import_reviewed = False
        self._dataset_revision = 0
        self._trained_revision = 0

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

    @property
    def dataset_revision(self):
        return self._dataset_revision

    @property
    def trained_revision(self):
        return self._trained_revision

    def mark_dataset_trained(self, revision=None):
        self._trained_revision = self._dataset_revision if revision is None else revision


class _KenLMCLI:
    def __init__(self, binary_path):
        self.binary_path = Path(binary_path)

    def perplexity(self, tokenized_text):
        result = subprocess.run(
            [
                str(KENLM_BIN / "query"),
                "-v",
                "summary",
                "-v",
                "sentence",
                str(self.binary_path),
            ],
            input=tokenized_text + "\n",
            text=True,
            capture_output=True,
            check=True,
        )
        match = re.search(
            r"Perplexity including OOVs:\s*([0-9.eE+-]+)",
            result.stdout + result.stderr,
        )
        if not match:
            raise RuntimeError("Could not parse KenLM query output")
        return float(match.group(1))


def train_morfessor(train_texts):
    random.seed(20261127)
    words = []
    for text in train_texts:
        words.extend(normalize_lm_text(text, MORFESSOR_PLACEHOLDER).split())
    model = _morfessor.BaselineModel()
    model.load_data([(1, word) for word in words])
    model.train_batch()
    return model


def train_kenlm(tokenized_texts, directory):
    train_path = Path(directory) / "train.txt"
    arpa_path = Path(directory) / "klm.arpa"
    binary_path = Path(directory) / "klm.bin"
    train_path.write_text("\n".join(tokenized_texts) + "\n", encoding="utf-8")
    with open(train_path, "r", encoding="utf-8") as source, open(
        arpa_path, "w", encoding="utf-8"
    ) as target:
        subprocess.run(
            [str(KENLM_BIN / "lmplz"), "-o", "3", "--discount_fallback"],
            stdin=source,
            stdout=target,
            check=True,
        )
    subprocess.run(
        [str(KENLM_BIN / "build_binary"), str(arpa_path), str(binary_path)],
        check=True,
    )
    return binary_path


class BackgroundRankingTests(unittest.TestCase):
    def test_background_rebuild_caches_all_fixture_sentences_in_score_order(self):
        texts = load_fixture_texts()
        project = _SortProject(texts)

        with mock.patch.object(background, "save_crashing"):
            background.background_rebuild(project)

        scores = [entry["score"] for entry in project._cached_scores]
        self.assertEqual(len(project._cached_scores), len(texts))
        self.assertEqual(
            {entry["idx"] for entry in project._cached_scores},
            set(range(len(texts))),
        )
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(project.ranker.train_count, 1)


@unittest.skipUnless(
    _morfessor is not None and KENLM_BIN is not None,
    "requires morfessor and KenLM binaries",
)
class StrictLoremRankingTests(unittest.TestCase):
    def test_top_ten_are_all_lorem_ipsum(self):
        texts = load_fixture_texts()
        train_texts = texts[:150]
        gagauz_texts = texts[150:]
        lorem_texts = _split_sentences(
            LOREM_PATH.read_text(encoding="utf-8")
        )[:50]

        known_words = set()
        for text in train_texts:
            known_words.update(extract_words(text))

        with tempfile.TemporaryDirectory() as tmp:
            morfessor = train_morfessor(train_texts)
            tokenized_train = [
                tokenize_morph(
                    normalize_lm_text(text, MORFESSOR_PLACEHOLDER),
                    morfessor,
                )
                for text in train_texts
            ]
            binary_path = train_kenlm(tokenized_train, tmp)
            scorer = SentenceScorer()
            klm = _KenLMCLI(binary_path)

            rows = []
            for label, texts_for_label in (
                ("gagauz", gagauz_texts),
                ("lorem", lorem_texts),
            ):
                for text in texts_for_label:
                    details = scorer.score_sentence_details(
                        text, known_words, True, klm, morfessor,
                    )
                    rows.append((details["score"], label, text))

        rows.sort(key=lambda row: row[0], reverse=True)
        top = rows[:STRICT_TOP_N]
        lorem_count = sum(1 for _, label, _ in top if label == "lorem")
        self.assertEqual(
            lorem_count,
            STRICT_TOP_N,
            msg=(
                f"Only {lorem_count}/{STRICT_TOP_N} top-ranked sentences are "
                f"lorem ipsum; top rows: {top}"
            ),
        )


if __name__ == "__main__":
    unittest.main()
