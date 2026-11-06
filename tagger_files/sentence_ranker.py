import json
import math
import os

from tagger_files.scorer import SentenceScorer, tokenize
from tagger_files.sentence_splitter import _split_sentences
from tagger_files.trainer import SentenceTrainer
from tagger_files.utils import extract_words, strip_tags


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
        self._tokenizer = tokenizer
        self._models_dir = models_dir
        self._use_perplexity = False

        self._scorer = SentenceScorer()
        self._trainer = SentenceTrainer(models_dir=models_dir, tokenizer=tokenizer)

        self._sp = None
        self._klm = None
        self._klm_morph = None
        self._morfessor = None

    def add_tagged(self, text):
        self._tagged_texts.append(strip_tags(text))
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
        clean = [strip_tags(t) for t in tagged_texts if t]
        self._tagged_texts.extend(clean)
        if self._should_train():
            self._train_models()

    def _train_models(self):
        models = self._trainer.train(self._tagged_texts)
        if self._tokenizer == "spm":
            self._sp = models.get("sp")
            self._klm = models.get("klm")
        elif self._tokenizer == "morph":
            self._morfessor = models.get("morfessor")
            self._klm_morph = models.get("klm_morph")
            self._scorer.update_morph_stats(self._tagged_texts, self._morfessor, self._models_dir)
        self._use_perplexity = True

    def score_sentence(self, text, known_words_set):
        return self._scorer.score_sentence(
            text, known_words_set, self._use_perplexity, self._klm_morph, self._morfessor,
        )

    def _perplexity(self, text):
        return self._klm.perplexity(tokenize(strip_tags(text), self._sp))

    def get_next(self, known_words_set):
        candidates = self._collect_candidates(known_words_set)
        if not candidates:
            return None

        if self._tokenizer == "morph" and self._morfessor:
            self._scorer.compute_morph_scores(
                candidates, self._sentences, self._klm_morph, self._morfessor,
            )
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
            words = extract_words(s["text"])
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