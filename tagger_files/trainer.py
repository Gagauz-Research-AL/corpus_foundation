import os
import re
import subprocess

import kenlm
import morfessor
import sentencepiece as spm

from tagger_files.scorer import tokenize, tokenize_morph

_KENLM_BIN = "lm_validator/kenlm/build/bin"


class SentenceTrainer:
    def __init__(self, models_dir, tokenizer="morph"):
        self._models_dir = models_dir
        self._tokenizer = tokenizer
        self._vocab_size = 10
        self._sp = None
        self._morfessor = None

    def train(self, tagged_texts):
        os.makedirs(self._models_dir, exist_ok=True)
        train_file = self.write_train_file(tagged_texts)
        models = {}

        if self._tokenizer == "spm":
            self._sp = self.train_sp(train_file)
            models["sp"] = self._sp
            models["klm"] = self.train_klm(tagged_texts)
        elif self._tokenizer == "morph":
            self._morfessor = self.train_morfessor(train_file)
            models["morfessor"] = self._morfessor
            models["klm_morph"] = self.train_klm_morph(tagged_texts)

        return models

    def train_morfessor(self, train_file):
        words = []
        with open(train_file, "r", encoding="utf-8") as f:
            for line in f:
                words.extend(line.strip().split())

        train_data = [(1, w) for w in words]
        model = morfessor.BaselineModel()
        model.load_data(train_data)
        model.train_batch()
        return model

    def train_klm_morph(self, tagged_texts):
        tokenized_file = self.write_tokenized_file_morph(tagged_texts, self._morfessor)
        arpa_path = os.path.join(self._models_dir, "klm_morph.arpa")
        bin_path = os.path.join(self._models_dir, "klm_morph.bin")

        lmplz_bin = os.path.join(_KENLM_BIN, "lmplz")
        build_bin = os.path.join(_KENLM_BIN, "build_binary")

        subprocess.run(f"{lmplz_bin} -o 3 < {tokenized_file} > {arpa_path} --discount_fallback",
                       shell=True, check=True)
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)

        return kenlm.Model(bin_path)

    def train_sp(self, train_file):
        prefix = os.path.join(self._models_dir, "sp")
        try:
            spm.SentencePieceTrainer.train(
                input=train_file,
                model_prefix=prefix,
                vocab_size=self._vocab_size,
                model_type="unigram"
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
                        model_type="unigram"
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

        lmplz_bin = os.path.join(_KENLM_BIN, "lmplz")
        build_bin = os.path.join(_KENLM_BIN, "build_binary")

        subprocess.run(f"{lmplz_bin} -o 3 < {tokenized_file} > {arpa_path} --discount_fallback",
                       shell=True, check=True)
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)

        return kenlm.Model(bin_path)

    def write_train_file(self, tagged_texts):
        path = os.path.join(self._models_dir, "train.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in tagged_texts:
                f.write(text + "\n")
        return path

    def write_tokenized_file_morph(self, tagged_texts, morfessor_model):
        path = os.path.join(self._models_dir, "tokenized_morph.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in tagged_texts:
                f.write(tokenize_morph(text, morfessor_model) + "\n")
        return path

    def write_tokenized_file(self, tagged_texts, sp_model):
        path = os.path.join(self._models_dir, "tokenized.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in tagged_texts:
                f.write(tokenize(text, sp_model) + "\n")
        return path