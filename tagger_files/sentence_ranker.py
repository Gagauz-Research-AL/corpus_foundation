import json
import re
import os
import string
import subprocess
import math
import kenlm
import sentencepiece as spm

_SENTENCE_SPLIT_RE = re.compile(r"(?<=\.|!|\?)\s*(?=[A-ZÄÜÖÇŢŞ][^.!?]{4})")
_TAG_RE = re.compile(r'<[^>]+>')
_PUNCTUATION = set(string.punctuation)

_SP_MODEL_PATH = "gagauz_slm_root.model"
_KENLM_BIN = "lm_validator/kenlm/build/bin"

def _strip_tags(text):
    return _TAG_RE.sub('', text)

def _extract_words(text):
    clean = _strip_tags(text).lower()
    words = clean.split()
    result = set()
    for w in words:
        w = w.strip(''.join(_PUNCTUATION))
        if w and not w.isdigit():
            result.add(w)
    return result

def _split_sentences(text):
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]

def _tokenize(text, sp_model):
    return " ".join(sp_model.encode_as_pieces(text))


class SentenceRanker:
    def __init__(self, corpus_path, limit_first_file=True, perplexity_threshold=2, retrain_every=20, models_dir="tagger_files"):
        with open(corpus_path, 'r', encoding='utf-8') as f:
            self._corpus = json.load(f)

        self._sentences = []

        files = self._corpus.get("files", [])
        if not files:
            return

        # if limit_first_file:
        #     files = [files[0]]

        for file_entry in files:
            filename = file_entry.get("file_name", "unknown")
            pages = file_entry.get("pages", [])

            for page in pages:
                page_nr = page.get("page_nr", 0) + 1
                text = page.get("text", "")
                parts = _split_sentences(text)
                total = len(parts)

                for i, sent in enumerate(parts):
                    self._sentences.append({
                        "index": len(self._sentences),
                        "file": filename,
                        "page_number": page_nr,
                        "sentence_index": i + 1,
                        "page_total": total,
                        "text": sent,
                    })

        self._processed = [False] * len(self._sentences)
        self._perplexity_threshold = perplexity_threshold
        self._retrain_every = retrain_every
        self._tagged_texts = []
        self._sp = None
        self._klm = None
        self._use_perplexity = False
        self._last_retrain = 0
        self._vocab_size = 10
        self._models_dir = models_dir

    def add_tagged(self, text):
        self._tagged_texts.append(_strip_tags(text))
        if self._should_train():
            self._train_models()

    def _should_train(self):
        count = len(self._tagged_texts)
        if not self._use_perplexity and count >= self._perplexity_threshold:
            return True
        if self._use_perplexity and (count - self._perplexity_threshold) % self._retrain_every == 0:
            return True
        return False

    def restore(self, tagged_texts):
        clean = [_strip_tags(t) for t in tagged_texts if t]
        self._tagged_texts.extend(clean)
        if self._should_train():
            self._train_models()

    def _train_models(self):
        self._last_retrain += 1
        os.makedirs(self._models_dir, exist_ok=True)
        train_file = self._write_train_file()
        self._sp = self._train_sp(train_file)
        self._klm = self._train_klm()
        self._use_perplexity = True

    def _write_train_file(self):
        path = os.path.join(self._models_dir, "train.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in self._tagged_texts:
                f.write(text + "\n")
        return path

    def _train_sp(self, train_file):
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

    def _train_klm(self):
        tokenized_file = self._write_tokenized_file()
        arpa_path = os.path.join(self._models_dir, "klm.arpa")
        bin_path = os.path.join(self._models_dir, "klm.bin")
        
        lmplz_bin = os.path.join(_KENLM_BIN, "lmplz")
        build_bin = os.path.join(_KENLM_BIN, "build_binary")
        
        subprocess.run(f"{lmplz_bin} -o 3 < {tokenized_file} > {arpa_path} --discount_fallback", 
                       shell=True, check=True)
        subprocess.run([build_bin, arpa_path, bin_path], check=True)
        
        return kenlm.Model(bin_path)

    def _write_tokenized_file(self):
        path = os.path.join(self._models_dir, "tokenized.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in self._tagged_texts:
                f.write(_tokenize(text, self._sp) + "\n")
        return path

    def _perplexity(self, text):
        return self._klm.perplexity(_tokenize(text, self._sp))

    def get_next(self, known_words_set):
        candidates = self._collect_candidates(known_words_set)
        if not candidates:
            return None
        if self._use_perplexity and self._klm:
            self._score_absolute(candidates)
        else:
            for c in candidates:
                c["score"] = c["novelty"]
        best = max(candidates, key=lambda c: c["score"])
        self._processed[best["idx"]] = True
        return self._build_result(best, known_words_set)

    def _collect_candidates(self, known_words_set):
        candidates = []
        for idx, s in enumerate(self._sentences):
            if self._processed[idx]:
                continue
            words = _extract_words(s["text"])
            novelty = len(words - known_words_set)
            if self._use_perplexity and self._klm:
                perp = self._perplexity(s["text"])
            else:
                perp = None
            candidates.append({"idx": idx, "words": words, "novelty": novelty, "perp": perp})
        return candidates

    def _score_absolute(self, candidates):
        for c in candidates:
            c["score"] = 0.5 * math.log(max(c["perp"], 1.0)) + 0.5 * c["novelty"]

    def _build_result(self, candidate, known_words_set):
        item = self._sentences[candidate["idx"]]
        words = candidate["words"]
        novelty = candidate["novelty"]
        overlap = len(words & known_words_set)

        processed_on_page = sum(
            1 for i, s in enumerate(self._sentences)
            if self._processed[i] and s["page_number"] == item["page_number"]
        )
        page_process_percentage = (
            processed_on_page / item["page_total"] * 100
            if item["page_total"] > 0 else 0
        )

        result = dict(item)
        result["novelty"] = novelty
        result["overlap"] = overlap
        result["page_process_percentage"] = round(page_process_percentage, 1)
        result["total_sentences"] = len(self._sentences)
        if self._use_perplexity and self._klm:
            result["perplexity"] = round(candidate["perp"], 2)
        else:
            result["perplexity"] = None
        result["rank_score"] = round(candidate["score"], 2)
        return result
