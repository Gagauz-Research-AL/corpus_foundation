import json
import math
import os
from collections import Counter, defaultdict

from tagger_files.utils import PUNCTUATION, extract_words, strip_tags


def tokenize(text, sp_model):
    return " ".join(sp_model.encode_as_pieces(text))


def tokenize_morph(text, morfessor_model):
    result = []
    for word in text.strip().split():
        segs, _ = morfessor_model.viterbi_segment(word)
        result.extend(segs + ["<w>"])
    return " ".join(result)


class SentenceScorer:
    def __init__(self):
        self.morph_freq = Counter()
        self.root_freq = Counter()
        self.paradigm_size = defaultdict(set)
        self.known_roots = set()
        self.known_morphs = set()

    def score_sentence(self, text, known_words_set, use_perplexity, klm_morph, morfessor):
        clean = strip_tags(text)
        words = extract_words(clean)
        novelty = len(words - known_words_set)
        if use_perplexity and klm_morph:
            tokenized = tokenize_morph(clean, morfessor)
            perp = klm_morph.perplexity(tokenized)
            return (0.7 * math.log(max(perp, 1.0)) + 0.3 * novelty) / 100.0
        return 1.0 / (1.0 + novelty)

    def score_word_morph(self, word, morfessor):
        segs, _ = morfessor.viterbi_segment(word)
        if not segs:
            return 0, set(), None, False, []

        root = segs[0]
        score = 0
        new_morphs = set()
        is_new_root = root not in self.known_roots

        if is_new_root:
            score += 15
        else:
            score -= min(math.log(len(self.paradigm_size.get(root, [])) + 1), 5)

        for s in segs[1:]:
            if s not in self.known_morphs:
                score += 5
                new_morphs.add(s)

        score -= len(segs) * 0.3

        return score, new_morphs, root, is_new_root, segs

    def score_sentence_morph(self, clean_text, morfessor):
        total_score = 0.0
        all_new_morphs = set()
        new_roots = set()
        tokenized_parts = []

        for word in clean_text.split():
            word = word.strip(''.join(PUNCTUATION))
            if not word or word.isdigit():
                continue
            word_score, new_morphs, root, is_new_root, segs = self.score_word_morph(word, morfessor)
            total_score += word_score
            all_new_morphs.update(new_morphs)
            if is_new_root:
                new_roots.add(root)
            tokenized_parts.extend(segs + ["<w>"])

        return total_score, new_roots, all_new_morphs, " ".join(tokenized_parts)

    def compute_morph_scores(self, candidates, sentences, klm_morph, morfessor):
        for c in candidates:
            text = strip_tags(sentences[c["idx"]]["text"])
            score, new_roots, new_morphs, tokenized = self.score_sentence_morph(text, morfessor)
            morph_perp = klm_morph.perplexity(tokenized)
            c["morph_novelty"] = score
            c["morph_new_roots"] = len(new_roots)
            c["morph_new_morphs"] = len(new_morphs)
            c["morph_new_roots_list"] = sorted(new_roots)
            c["morph_new_morphs_list"] = sorted(new_morphs)
            c["morph_perp"] = round(morph_perp, 2)
            c["morph_score"] = 0.7 * math.log(max(morph_perp, 1.0)) + 0.3 * score

    def update_morph_stats(self, tagged_texts, morfessor, models_dir):
        self.morph_freq = Counter()
        self.root_freq = Counter()
        self.paradigm_size = defaultdict(set)

        for text in tagged_texts:
            for word in text.split():
                segs, _ = morfessor.viterbi_segment(word)
                if not segs:
                    continue
                root = segs[0]
                self.root_freq[root] += 1
                for s in segs:
                    self.morph_freq[s] += 1
                self.paradigm_size[root].add(tuple(segs))

        self.known_roots = set(self.root_freq.keys())
        self.known_morphs = set(self.morph_freq.keys())
        self.dump_morph_stats(models_dir)

    def dump_morph_stats(self, models_dir):
        path = os.path.join(models_dir, "morph_stats.json")
        data = {
            "root_freq": dict(self.root_freq.most_common()),
            "morph_freq": dict(self.morph_freq.most_common()),
            "paradigm_size": {
                root: sorted([" + ".join(s) for s in segs])
                for root, segs in self.paradigm_size.items()
            },
            "known_roots": sorted(self.known_roots),
            "known_morphs": sorted(self.known_morphs),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)