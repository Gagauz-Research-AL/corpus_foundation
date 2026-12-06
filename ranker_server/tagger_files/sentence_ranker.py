import json
import logging
import math
import os
import shutil
import tempfile
import threading

from tagger_files.scorer import SentenceScorer, tokenize
from tagger_files.sentence_splitter import _split_sentences
from tagger_files.trainer import SentenceTrainer
from tagger_files.utils import (
    SPM_NUMBER_PLACEHOLDER,
    TOKENIZATION_VERSION,
    TOKENIZATION_VERSION_FILE,
    extract_words,
    normalize_lm_text,
    strip_tags,
)


logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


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
        self._trainer_factory = None
        self._trainer = SentenceTrainer(models_dir=models_dir, tokenizer=tokenizer)
        self._model_lock = threading.RLock()

        self._sp = None
        self._klm = None
        self._klm_morph = None
        self._morfessor = None

    def _new_trainer(self, models_dir):
        if models_dir == self._models_dir:
            return self._trainer
        if self._trainer_factory is not None:
            return self._trainer_factory(models_dir)
        return SentenceTrainer(models_dir=models_dir, tokenizer=self._tokenizer)

    def _new_staging_dir(self):
        parent = os.path.dirname(os.path.abspath(self._models_dir))
        os.makedirs(parent, exist_ok=True)
        return tempfile.mkdtemp(prefix=".models-staging-", dir=parent)

    def _write_tokenization_marker(self, models_dir=None):
        models_dir = self._models_dir if models_dir is None else models_dir
        os.makedirs(models_dir, exist_ok=True)
        path = os.path.join(models_dir, TOKENIZATION_VERSION_FILE)
        with open(path, "w", encoding="utf-8") as f:
            f.write(TOKENIZATION_VERSION + "\n")

    def _has_current_tokenization_marker(self):
        path = os.path.join(self._models_dir, TOKENIZATION_VERSION_FILE)
        try:
            with open(path, "r", encoding="utf-8") as f:
                version = f.read().strip()
        except OSError:
            logger.info(
                "Persisted models in %s have no tokenization version; retraining",
                self._models_dir,
            )
            return False
        if version != TOKENIZATION_VERSION:
            logger.info(
                "Persisted models use tokenization version %r; expected %r; retraining",
                version, TOKENIZATION_VERSION,
            )
            return False
        return True

    def _publish_staging(self, staging_dir, remove_names=()):
        for name in remove_names:
            try:
                os.remove(os.path.join(staging_dir, name))
            except FileNotFoundError:
                pass
        self._write_tokenization_marker(staging_dir)
        self._swap_models_dir(staging_dir)

    def _swap_models_dir(self, staging_dir):
        models_dir = os.path.abspath(self._models_dir)
        parent = os.path.dirname(models_dir)
        backup_dir = tempfile.mkdtemp(prefix=".models-backup-", dir=parent)
        os.rmdir(backup_dir)
        moved_old = False
        try:
            if os.path.lexists(models_dir):
                os.replace(models_dir, backup_dir)
                moved_old = True
            os.replace(staging_dir, models_dir)
        except Exception:
            if moved_old and not os.path.lexists(models_dir):
                os.replace(backup_dir, models_dir)
            raise
        finally:
            if os.path.lexists(staging_dir):
                shutil.rmtree(staging_dir, ignore_errors=True)
        if os.path.lexists(backup_dir):
            shutil.rmtree(backup_dir, ignore_errors=True)

    def _recover_models_dir_publish(self):
        models_dir = os.path.abspath(self._models_dir)
        parent = os.path.dirname(models_dir)
        try:
            names = os.listdir(parent)
        except OSError:
            return

        backups = sorted(
            os.path.join(parent, name) for name in names
            if name.startswith(".models-backup-")
        )
        stagings = sorted(
            os.path.join(parent, name) for name in names
            if name.startswith(".models-staging-")
        )

        if not os.path.lexists(models_dir):
            complete_stagings = [
                path for path in stagings
                if os.path.exists(
                    os.path.join(path, TOKENIZATION_VERSION_FILE)
                )
            ]
            if complete_stagings:
                os.replace(complete_stagings[-1], models_dir)
            elif backups:
                os.replace(backups[-1], models_dir)

        leftovers = backups + stagings
        for path in leftovers:
            if os.path.lexists(path):
                shutil.rmtree(path, ignore_errors=True)

    def get_scoring_state(self):
        with self._model_lock:
            return {
                "morfessor": self._morfessor,
                "klm_morph": self._klm_morph,
                "sp": self._sp,
                "klm": self._klm,
                "use_perplexity": self._use_perplexity,
                "tokenizer": self._tokenizer,
            }

    def load_persisted_models(self):
        self._recover_models_dir_publish()
        if not self._has_current_tokenization_marker():
            return False
        if self._tokenizer == "spm":
            tokenizer_path = os.path.join(self._models_dir, "sp.model")
            klm_path = os.path.join(self._models_dir, "klm.bin")
        else:
            tokenizer_path = os.path.join(self._models_dir, "morfessor.pickle")
            klm_path = os.path.join(self._models_dir, "klm_morph.bin")
        if not (os.path.exists(tokenizer_path) and os.path.exists(klm_path)):
            return False
        try:
            if self._tokenizer == "spm":
                sp = self._trainer.load_spm(tokenizer_path)
                klm = self._trainer.load_klm(klm_path)
            else:
                morfessor = self._trainer.load_morfessor(tokenizer_path)
                klm_morph = self._trainer.load_klm(klm_path)
        except Exception:
            logger.exception(
                "Could not load persisted models from %s; retraining",
                self._models_dir,
            )
            return False
        with self._model_lock:
            if self._tokenizer == "spm":
                self._sp = sp
                self._klm = klm
            else:
                self._morfessor = morfessor
                self._klm_morph = klm_morph
            self._use_perplexity = True
        logger.info(
            "Loaded persisted %s tokenizer and KenLM from %s",
            "SPM" if self._tokenizer == "spm" else "Morfessor",
            self._models_dir,
        )
        return True

    def _swap_morph_models(self, morfessor, klm_morph):
        with self._model_lock:
            self._morfessor = morfessor
            self._klm_morph = klm_morph
            self._use_perplexity = klm_morph is not None

    def _swap_spm_models(self, sp, klm):
        with self._model_lock:
            self._sp = sp
            self._klm = klm
            self._use_perplexity = klm is not None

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

    def _train_models(self, texts=None):
        texts = self._tagged_texts if texts is None else texts
        models = self._trainer.train(texts)
        self._write_tokenization_marker()
        with self._model_lock:
            if self._tokenizer == "spm":
                self._sp = models.get("sp")
                self._klm = models.get("klm")
            elif self._tokenizer == "morph":
                self._morfessor = models.get("morfessor")
                self._klm_morph = models.get("klm_morph")
            self._use_perplexity = True
        if self._tokenizer == "morph":
            self._scorer.update_morph_stats(texts, self._morfessor, self._models_dir)

    def has_trained_pair(self):
        with self._model_lock:
            if self._tokenizer == "spm":
                return self._sp is not None and self._klm is not None
            return self._morfessor is not None and self._klm_morph is not None

    def _train_selected_bundle(self, tokenizer_texts, approved_texts):
        if not tokenizer_texts:
            self._clear_selected_models()
            return

        staging_dir = self._new_staging_dir()
        try:
            trainer = self._new_trainer(staging_dir)
            if self._tokenizer == "spm":
                sp = trainer.train_spm_from_texts(tokenizer_texts)
                klm = (
                    trainer.train_spm_lm(approved_texts)
                    if approved_texts else None
                )
                remove_names = (
                    () if klm is not None else ("klm.bin", "klm.arpa")
                )
                self._publish_staging(staging_dir, remove_names=remove_names)
            else:
                morfessor = trainer.train_morfessor_from_texts(tokenizer_texts)
                klm_morph = (
                    trainer.train_morfessor_lm(approved_texts)
                    if approved_texts else None
                )
                remove_names = (
                    () if klm_morph is not None
                    else ("klm_morph.bin", "klm_morph.arpa")
                )
                self._publish_staging(staging_dir, remove_names=remove_names)
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)
        if self._tokenizer == "spm":
            self._swap_spm_models(sp, klm)
        else:
            self._swap_morph_models(morfessor, klm_morph)
            self._scorer.update_morph_stats(
                tokenizer_texts, morfessor, self._models_dir,
            )

    def _clear_selected_models(self):
        staging_dir = self._new_staging_dir()
        try:
            self._publish_staging(staging_dir)
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)
        with self._model_lock:
            if self._tokenizer == "spm":
                self._sp = None
                self._klm = None
            else:
                self._morfessor = None
                self._klm_morph = None
            self._use_perplexity = False

    def _train_bootstrap(self, tokenizer_texts, approved_texts):
        self._train_selected_bundle(tokenizer_texts, approved_texts)

    def _train_approved_only(self, tokenizer_texts, approved_texts):
        self._train_selected_bundle(tokenizer_texts, approved_texts)

    def score_sentence_details(self, text, known_words_set):
        state = self.get_scoring_state()
        return self._scorer.score_sentence_details(
            text, known_words_set, state["use_perplexity"],
            state["klm_morph"], state["morfessor"],
            tokenizer=state["tokenizer"], sp=state["sp"], klm=state["klm"],
        )

    def score_sentence(self, text, known_words_set):
        return self.score_sentence_details(text, known_words_set)["score"]

    def _perplexity(self, text):
        normalized = normalize_lm_text(strip_tags(text), SPM_NUMBER_PLACEHOLDER)
        return self._klm.perplexity(tokenize(normalized, self._sp))

    def get_next(self, known_words_set):
        candidates = self._collect_candidates(known_words_set)
        if not candidates:
            return None

        if self._tokenizer == "morph" and self._morfessor and self._klm_morph:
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
