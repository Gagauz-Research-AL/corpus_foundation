import json
import re
import os
import string
import subprocess
import math
import kenlm
import sentencepiece as spm
import morfessor
from collections import defaultdict, Counter

_SENTENCE_SPLIT_RE = re.compile(r"(?<!(?<![A-ZÄÜÖÇŢŞ])[A-ZÄÜÖÇŢŞ]\.)(?<=\.|!|\?|;)\s*(?=[A-ZÄÜÖÇŢŞ][^.!?;]{4})")
_TAG_RE = re.compile(r'<[^>]+>')
_PUNCTUATION = set(string.punctuation)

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


def _tokenize_morph(text, morfessor_model):
    result = []
    for word in text.strip().split():
        segs, _ = morfessor_model.viterbi_segment(word)
        result.extend(segs + ["<w>"])
    return " ".join(result)


class SentenceRanker:
    def __init__(self, corpus_path=None, limit_first_file=True, perplexity_threshold=2, retrain_every=20, models_dir="tagger_files", tokenizer="morph"):
        self._corpus = {"files": []}
        self._sentences = []

        if corpus_path:
            with open(corpus_path, 'r', encoding='utf-8') as f:
                self._corpus = json.load(f)
            files = self._corpus.get("files", [])

            if limit_first_file and files:
                files = [files[0]]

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
        self._klm_morph = None
        self._morfessor = None
        self._morph_freq = Counter()
        self._root_freq = Counter()
        self._paradigm_size = defaultdict(set)
        self._known_roots = set()
        self._known_morphs = set()
        self._use_perplexity = False
        self._vocab_size = 10
        self._models_dir = models_dir
        self._tokenizer = tokenizer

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
        os.makedirs(self._models_dir, exist_ok=True)
        train_file = self._write_train_file()

        if self._tokenizer == "spm":
            self._sp = self._train_sp(train_file)
            self._klm = self._train_klm()
            self._use_perplexity = True
        elif self._tokenizer == "morph":
            self._morfessor = self._train_morfessor(train_file)
            self._update_morph_stats()
            self._klm_morph = self._train_klm_morph()
            self._use_perplexity = True

    def score_sentence(self, text, known_words_set):
        clean = _strip_tags(text)
        words = _extract_words(clean)
        novelty = len(words - known_words_set)
        if self._use_perplexity and self._klm_morph:
            tokenized = _tokenize_morph(clean, self._morfessor)
            perp = self._klm_morph.perplexity(tokenized)
            combined = 0.7 * math.log(max(perp, 1.0)) + 0.3 * novelty
            return 1.0 - 1.0 / (1.0 + combined)
        return 1.0 - 1.0 / (1.0 + novelty)

    def get_word_scores(self, text):
        clean = _strip_tags(text)
        words = clean.split()
        if not self._use_perplexity or not self._klm_morph or not self._morfessor:
            return [(w, 0.0, False) for w in words]

        word_probs = []
        for word in words:
            segs, _ = self._morfessor.viterbi_segment(word)
            tokenized = " ".join(segs + ["<w>"])
            perp = self._klm_morph.perplexity(tokenized)
            word_probs.append((word, perp))

        if not word_probs:
            return [(w, 0.0, False) for w in words]

        sorted_perps = sorted(p for _, p in word_probs)
        threshold = sorted_perps[max(0, len(sorted_perps) * 9 // 10)]
        return [(word, perp, perp >= threshold) for word, perp in word_probs]

    def _train_morfessor(self, train_file):
        words = []
        with open(train_file, "r", encoding="utf-8") as f:
            for line in f:
                words.extend(line.strip().split())

        train_data = [(1, w) for w in words]
        model = morfessor.BaselineModel()
        model.load_data(train_data)
        model.train_batch()
        return model

    def _update_morph_stats(self):
        self._morph_freq = Counter()
        self._root_freq = Counter()
        self._paradigm_size = defaultdict(set)

        for text in self._tagged_texts:
            for word in text.split():
                segs, _ = self._morfessor.viterbi_segment(word)
                if not segs:
                    continue
                root = segs[0]
                self._root_freq[root] += 1
                for s in segs:
                    self._morph_freq[s] += 1
                self._paradigm_size[root].add(tuple(segs))

        self._known_roots = set(self._root_freq.keys())
        self._known_morphs = set(self._morph_freq.keys())
        self._dump_morph_stats()

    def _dump_morph_stats(self):
        path = os.path.join(self._models_dir, "morph_stats.json")
        data = {
            "root_freq": dict(self._root_freq.most_common()),
            "morph_freq": dict(self._morph_freq.most_common()),
            "paradigm_size": {
                root: sorted([" + ".join(s) for s in segs])
                for root, segs in self._paradigm_size.items()
            },
            "known_roots": sorted(self._known_roots),
            "known_morphs": sorted(self._known_morphs),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def _write_tokenized_file_morph(self):
        path = os.path.join(self._models_dir, "tokenized_morph.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in self._tagged_texts:
                f.write(_tokenize_morph(text, self._morfessor) + "\n")
        return path

    def _train_klm_morph(self):
        tokenized_file = self._write_tokenized_file_morph()
        arpa_path = os.path.join(self._models_dir, "klm_morph.arpa")
        bin_path = os.path.join(self._models_dir, "klm_morph.bin")

        lmplz_bin = os.path.join(_KENLM_BIN, "lmplz")
        build_bin = os.path.join(_KENLM_BIN, "build_binary")

        subprocess.run(f"{lmplz_bin} -o 3 < {tokenized_file} > {arpa_path} --discount_fallback",
                       shell=True, check=True)
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)

        return kenlm.Model(bin_path)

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
        subprocess.run([build_bin, "-s", arpa_path, bin_path], check=True)
        
        return kenlm.Model(bin_path)

    def _write_tokenized_file(self):
        path = os.path.join(self._models_dir, "tokenized.txt")
        with open(path, "w", encoding="utf-8") as f:
            for text in self._tagged_texts:
                f.write(_tokenize(text, self._sp) + "\n")
        return path

    def _score_word_morph(self, word):
        segs, _ = self._morfessor.viterbi_segment(word)
        if not segs:
            return 0, set(), None, False, []

        root = segs[0]
        score = 0
        new_morphs = set()
        is_new_root = root not in self._known_roots

        if is_new_root:
            score += 15
        else:
            score -= min(math.log(len(self._paradigm_size.get(root, [])) + 1), 5)

        for s in segs[1:]:
            if s not in self._known_morphs:
                score += 5
                new_morphs.add(s)

        score -= len(segs) * 0.3

        return score, new_morphs, root, is_new_root, segs

    def _score_sentence_morph(self, clean_text):
        total_score = 0.0
        all_new_morphs = set()
        new_roots = set()
        tokenized_parts = []

        for word in clean_text.split():
            word = word.strip(''.join(_PUNCTUATION))
            if not word or word.isdigit():
                continue
            word_score, new_morphs, root, is_new_root, segs = self._score_word_morph(word)
            total_score += word_score
            all_new_morphs.update(new_morphs)
            if is_new_root:
                new_roots.add(root)
            tokenized_parts.extend(segs + ["<w>"])

        return total_score, new_roots, all_new_morphs, " ".join(tokenized_parts)

    def _compute_morph_scores(self, candidates):
        for c in candidates:
            text = _strip_tags(self._sentences[c["idx"]]["text"])
            score, new_roots, new_morphs, tokenized = self._score_sentence_morph(text)
            morph_perp = self._klm_morph.perplexity(tokenized)
            c["morph_novelty"] = score
            c["morph_new_roots"] = len(new_roots)
            c["morph_new_morphs"] = len(new_morphs)
            c["morph_new_roots_list"] = sorted(new_roots)
            c["morph_new_morphs_list"] = sorted(new_morphs)
            c["morph_perp"] = round(morph_perp, 2)
            c["morph_score"] = 0.7 * math.log(max(morph_perp, 1.0)) + 0.3 * score

    def _perplexity(self, text):
        return self._klm.perplexity(_tokenize(_strip_tags(text), self._sp))

    def get_next(self, known_words_set):
        candidates = self._collect_candidates(known_words_set)
        if not candidates:
            return None

        if self._tokenizer == "morph" and self._morfessor:
            self._compute_morph_scores(candidates)
            for c in candidates:
                c["score"] = c["morph_score"]
        elif self._use_perplexity and self._klm:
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
            c["score"] = 0.7 * math.log(max(c["perp"], 1.0)) + 0.3 * c["novelty"]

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

        if self._tokenizer == "morph":
            result["morph_new_roots"] = candidate.get("morph_new_roots")
            result["morph_new_morphs"] = candidate.get("morph_new_morphs")
            result["morph_new_roots_list"] = candidate.get("morph_new_roots_list", [])
            result["morph_new_morphs_list"] = candidate.get("morph_new_morphs_list", [])
            result["morph_perp"] = candidate.get("morph_perp")
            result["morph_rank_score"] = round(candidate.get("morph_score", 0), 2)

        if self._use_perplexity and self._klm:
            result["perplexity"] = round(candidate["perp"], 2)
        else:
            result["perplexity"] = None
        result["rank_score"] = round(candidate["score"], 2)
        return result
