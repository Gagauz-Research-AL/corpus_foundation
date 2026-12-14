import logging
import os
import re
import subprocess
import time

import kenlm
import morfessor
import sentencepiece as spm

from ranker_server_files.nlp.scorer import tokenize, tokenize_morph
from ranker_server_files.nlp.utils import (
    MORFESSOR_NUMBER_PLACEHOLDER,
    SPM_NUMBER_PLACEHOLDER,
    normalize_lm_text,
)

_KENLM_BIN = "lm_validator/kenlm/build/bin"

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


class SentenceTrainer:
    def __init__(self, models_dir, tokenizer="morph"):
        self._models_dir = models_dir
        self._tokenizer = tokenizer
        self._vocab_size = 10
        self._sp = None
        self._morfessor = None

    def train(self, tagged_texts):
        os.makedirs(self._models_dir, exist_ok=True)
        models = {}

        if self._tokenizer == "spm":
            models["sp"] = self.train_spm_from_texts(tagged_texts)
            models["klm"] = self.train_spm_lm(tagged_texts)
        elif self._tokenizer == "morph":
            models["morfessor"] = self.train_morfessor_from_texts(tagged_texts)
            models["klm_morph"] = self.train_morfessor_lm(tagged_texts)

        return models

    def load_morfessor(self, path):
        return morfessor.MorfessorIO().read_binary_model_file(path)

    def load_klm(self, path):
        return kenlm.Model(path)

    def load_spm(self, path):
        return spm.SentencePieceProcessor(model_file=path)

    def train_morfessor_from_texts(self, texts):
        logger.info("Starting Morfessor tokenizer training on %s sentences", len(texts))
        started = time.time()
        normalized = [
            normalize_lm_text(text, MORFESSOR_NUMBER_PLACEHOLDER)
            for text in texts
        ]
        train_file = self.write_train_file(normalized)
        self._morfessor = self.train_morfessor(train_file)
        logger.info(
            "Trained Morfessor on %s sentences in %.2fs",
            len(normalized), time.time() - started,
        )
        return self._morfessor

    def train_spm_from_texts(self, texts):
        logger.info("Starting SPM tokenizer training on %s sentences", len(texts))
        started = time.time()
        normalized = [
            normalize_lm_text(text, SPM_NUMBER_PLACEHOLDER)
            for text in texts
        ]
        train_file = self.write_train_file(normalized, "train_spm.txt")
        self._sp = self.train_sp(train_file)
        logger.info(
            "Trained SPM on %s sentences in %.2fs",
            len(normalized), time.time() - started,
        )
        return self._sp

    def train_morfessor_lm(self, texts):
        logger.info("Starting Morfessor KenLM training on %s sentences", len(texts))
        started = time.time()
        normalized = [
            normalize_lm_text(text, MORFESSOR_NUMBER_PLACEHOLDER)
            for text in texts
        ]
        model = self.train_klm_morph(normalized)
        logger.info(
            "Trained Morfessor KenLM on %s sentences in %.2fs",
            len(normalized), time.time() - started,
        )
        return model

    def train_spm_lm(self, texts):
        logger.info("Starting SPM KenLM training on %s sentences", len(texts))
        started = time.time()
        normalized = [
            normalize_lm_text(text, SPM_NUMBER_PLACEHOLDER)
            for text in texts
        ]
        model = self.train_klm(normalized)
        logger.info(
            "Trained SPM KenLM on %s sentences in %.2fs",
            len(normalized), time.time() - started,
        )
        return model

    def train_morfessor(self, train_file):
        words = []
        with open(train_file, "r", encoding="utf-8") as f:
            for line in f:
                words.extend(line.strip().split())

        train_data = [(1, w) for w in words]
        model = morfessor.BaselineModel()
        model.load_data(train_data)
        model.train_batch()
        os.makedirs(self._models_dir, exist_ok=True)
        model_path = os.path.join(self._models_dir, "morfessor.pickle")
        morfessor.MorfessorIO().write_binary_model_file(model_path, model)
        return model

    @staticmethod
    def _run_lmplz(tokenized_file, arpa_path):
        lmplz_bin = os.path.join(_KENLM_BIN, "lmplz")
        with open(tokenized_file, "r", encoding="utf-8") as stdin, open(
            arpa_path, "w", encoding="utf-8",
        ) as stdout:
            subprocess.run(
                [lmplz_bin, "-o", "3", "--discount_fallback"],
                stdin=stdin,
                stdout=stdout,
                check=True,
            )

    def train_klm_morph(self, tagged_texts):
        tokenized_file = self.write_tokenized_file_morph(tagged_texts, self._morfessor)
        arpa_path = os.path.join(self._models_dir, "klm_morph.arpa")
        bin_path = os.path.join(self._models_dir, "klm_morph.bin")

        build_bin = os.path.join(_KENLM_BIN, "build_binary")

        self._run_lmplz(tokenized_file, arpa_path)
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)

        return kenlm.Model(bin_path)

    def train_sp(self, train_file):
        prefix = os.path.join(self._models_dir, "sp")
        try:
            spm.SentencePieceTrainer.train(
                input=train_file,
                model_prefix=prefix,
                vocab_size=self._vocab_size,
                model_type="unigram",
                user_defined_symbols=[SPM_NUMBER_PLACEHOLDER],
            )
        except RuntimeError as e:
            if "Vocabulary size is smaller than required_chars" in str(e):
                match = re.search(r"vs (\d+)", str(e))
                if match:
                    self._vocab_size = int(match.group(1)) * 2
                    spm.SentencePieceTrainer.train(
                        input=train_file,
                        model_prefix=prefix,
                        vocab_size=self._vocab_size,
                        model_type="unigram",
                        user_defined_symbols=[SPM_NUMBER_PLACEHOLDER],
                    )
                else:
                    raise e
            else:
                raise e
        return spm.SentencePieceProcessor(model_file=f"{prefix}.model")

    def train_klm(self, tagged_texts):
        tokenized_file = self.write_tokenized_file(tagged_texts, self._sp)
        arpa_path = os.path.join(self._models_dir, "klm.arpa")
        bin_path = os.path.join(self._models_dir, "klm.bin")

        build_bin = os.path.join(_KENLM_BIN, "build_binary")

        self._run_lmplz(tokenized_file, arpa_path)
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)

        return kenlm.Model(bin_path)

    def write_train_file(self, tagged_texts, file_name="train.txt"):
        os.makedirs(self._models_dir, exist_ok=True)
        path = os.path.join(self._models_dir, file_name)
        with open(path, "w", encoding="utf-8") as f:
            for text in tagged_texts:
                f.write(text + "\n")
        return path

    def write_tokenized_file_morph(self, tagged_texts, morfessor_model):
        path = os.path.join(self._models_dir, "tokenized_morph.txt")
        lines = [tokenize_morph(text, morfessor_model) for text in tagged_texts]
        if not any(MORFESSOR_NUMBER_PLACEHOLDER in line.split() for line in lines):
            lines.append(f"{MORFESSOR_NUMBER_PLACEHOLDER} <w>")
        with open(path, "w", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
        return path

    def write_tokenized_file(self, tagged_texts, sp_model):
        path = os.path.join(self._models_dir, "tokenized.txt")
        lines = [tokenize(text, sp_model) for text in tagged_texts]
        if not any(SPM_NUMBER_PLACEHOLDER in line.split() for line in lines):
            lines.append(SPM_NUMBER_PLACEHOLDER)
        with open(path, "w", encoding="utf-8") as f:
            for line in lines:
                f.write(line + "\n")
        return path
