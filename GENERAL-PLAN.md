# Corpus v2 Pipeline — Implementation Handoff

## 0. Read this first

This file is a self-contained handoff for an LLM or developer continuing the work
without the original conversation. Read it fully before touching code.

Status: core Stages 1-5 are implemented and the corpus artifacts have been
regenerated (155 files, 44,348 exported tasks, 0 inline XML tags). The full test
suite passes (118 tests). `relative_path` is implemented in Stages 1-2 and flows
through Stage 5 into ranker task data. Stage 2 is byte-for-byte idempotent across
reruns. The manual review schema (§22.2) is implemented: `original` /
`corrected`, `source`, one file for approved and rejected records, no legacy
support. §21 text-tagger UI fixes are implemented and confirmed by the user.
§23 fetch-next-batch reload glyph is implemented in text-tagger commit `8675ef1`
and confirmed by the user. §22.1 review logging is committed in text-tagger
`9b4da3c`, including explicit Reject vs Skip labels and failure logging. §25
tag-click replacement prefill is committed in text-tagger `10f0c89` and confirmed
by the user on 2026-11-26. §36 manual-corpus singleton/durable writes and §38
`/push` setup recovery are committed in parent `7dec9f0`; their text-tagger-side
counterparts, plus §37 reject-approved/strict-NACK behavior, are committed in
text-tagger `ffebaa1`. Automated checks pass (118 parent tests, 64 text-tagger
tests) and the user confirmed the behavior on 2026-11-27. Next feature is not
selected. Remaining work is the rest of the downstream backlog (Sections 20-35).
Section 15 records the resolved OPEN decisions.

`HANDOFF.md` is a single living per-feature brief, rewritten for each feature.
This file is the permanent progress ledger.

Mission:
- Refactor the corpus pipeline in this repository into new `_v2` scripts.
- Keep each stage self-contained (no shared code module).
- Replace inline XML tags with plain text + explicit `tags` metadata.
- Preserve current behavior except where this document explicitly says otherwise.
- Regenerate all corpus artifacts from the source PDFs.

Hard constraints:
- Target repo: `/workspace/corpus_foundation_2/corpus_foundation`.
- Do not modify `/workspace/text-tagger`.
- Do not modify `tagger.py`, `tagger_files/*`, or `ranker_server*`.
- Do not modify Docker files (`Dockerfile`, `text_ingest_pipeline/Docker.ingest`,
  `ranker_server_files/Dockerfile.ranker`, `Docker-compose.ranker`) unless the
  human explicitly asks.
- Do not commit to git unless the human explicitly asks.
- Do not reformat or modernize unrelated code.
- Implement one stage at a time and verify before moving on (Section 14).
- If something is marked OPEN, ask the human; do not guess.
- If this document conflicts with current behavior, the document wins only where
  it explicitly says "change"; otherwise preserve behavior.

Repository paths:
- Source PDFs: `raw_pdfs/`.
- Config: `extract_text_files/`, `dehyphenise_files/`.
- Artifacts are regenerated from the source PDFs; use the commands in Section 13.

## 1. Current state and context

Current pipeline (v2):

```
raw_pdfs
  -> mark_files_v2.py       (scan PDFs, write registry.json)
  -> extract_text_v2.py     (extract + clean text, write raw_corpus_v2.json)
  -> dehyphenise_v2.py      (resolve hyphenated words, write dehyphenised_corpus_v2.json)
  -> deromanise_v2.py       (Romanian -> Gagauz diacritics, write deromanised_corpus_v2.json)
  -> labelstudio_export_v2.py (split sentences + export tasks)
```

Legacy v1 facts and bugs (historical context for the refactor):
- `mark_files.py` and `process_pdfs.py` were byte-identical duplicates.
  `mark_files.py` is the intentional rename; README uses it.
  `process_pdfs.py` has since been deleted.
- The v1 artifacts were stale/inconsistent with the code:
  soft hyphens remained, legacy `<candidate>/<left>/<right>` tags appeared in
  `deromanised_corpus.json`, and current dehyphenise tags did not.
- `extract_text.py` loaded `allowed_patterns.txt` but never used it.
- `not_allowed_patterns.txt` contained `//` comment lines compiled as regexes.
- `transformations.txt` contained no-ops/duplicates and was parsed per page.
- Lower-case hyphenation stats were broken (everything classified `exact_case`).
- `metadata.hyphenated_candidates_count` was always `0` (wrong tag name).
- `deromanise.py` deep-copied the whole corpus and only recognized legacy XML tags.
- Proper-term handling existed in `dehyphenise_util.py` (two regexes) and preserved
  matches silently; `result_obj["propper_terms"]` was never consumed.
- Sentence splitting originally lived in `tagger_files/sentence_splitter.py`.
- `/workspace/text-tagger` is the intended future review UI, out of scope now.

Historical repo comparison (already decided):
- Keep `/workspace/corpus_foundation_2/corpus_foundation`.
- From `/workspace/corpus_foundation` (repo1), salvage:
  - `PLAN.md` (architecture doc).
  - Optional only: empty `__init__.py` files; `lm_validator/ken_lm_test.py` variant.
- Docker changes (including the repo1 `Dockerfile.ranker` COPY fix) are
  off-limits unless explicitly requested.
- Do not migrate repo1 data/generated artifacts; regenerate from PDFs.

## 2. Repository action map

| Path | Action |
|---|---|
| `mark_files.py` | Keep as the surviving original scanner. |
| `process_pdfs.py` | **Delete** (byte-identical duplicate). Update docs. |
| `mark_files_v2.py` | **Create** (Stage 1); emits required `relative_path`. |
| `extract_text.py` | Keep original; do not modify. |
| `extract_text_v2.py` | **Create** (Stage 2); requires `relative_path`. |
| `dehyphenise.py` | Keep original; do not modify. |
| `dehyphenise_util.py` | Keep original; do not modify. |
| `dehyphenise_v2.py` | **Create** (Stage 3). |
| `deromanise.py` | Keep original; do not modify. |
| `deromanise_v2.py` | **Create** (Stage 4). |
| `labelstudio_export.py` | Keep original; do not modify. |
| `labelstudio_export_v2.py` | **Create** (Stage 5). |
| `utils.py` | Keep original; do not modify. |
| `README.md` | Updated with the v2 pipeline description (done). |
| `tests/test_*_v2.py` | **Create/update** unit tests for the v2 stages (done). |
| `USAGE.md` | Updated for `mark_files_v2.py` (done). |
| `Dockerfile` | Already updated to `mark_files.py` (done; Docker off-limits now). |
| `tagger.py`, `tagger_files/*`, `ranker_server*` | Out of scope; do not touch. |
| `/workspace/text-tagger` | Out of scope; do not touch. |

Docker files are off-limits unless explicitly requested. The root `Dockerfile`
reference was already updated to `mark_files.py`; do not make further Docker
edits.

Do not create `utils_v2.py`, `corpus_meta_v2.py`, or `dehyphenise_util_v2.py`.
Small helpers are duplicated inside each stage on purpose.

## 3. Code style (must match current code)

The repository is plain, imperative Python 3.11 with small scripts.

- Standard library + existing third-party deps only (`fitz`, etc.). No new deps.
- `snake_case` functions/variables, `UPPER_CASE` constants, `_private_helpers`.
- Flat functions; no frameworks, no new class hierarchies. The existing `Enum` is
  fine where already used.
- Imports: standard library first, third-party after, one blank line between groups.
- `argparse` for CLI scripts; `if __name__ == '__main__': main()`.
- Short docstrings where useful; sparse English comments; do not restate code.
- `print()` for progress/reports. Add `--quiet` where specified.
- JSON:
  - corpora/export: `json.dump(..., ensure_ascii=False, indent=2)`
  - registry: `json.dump(..., indent=4)` (current `mark_files` behavior)
  - always `encoding='utf-8'`
- Fail fast with explicit exceptions on missing/unreadable input.
- Preserve output shapes unless a change is listed.
- Type hints optional; match surrounding code.
- Long regex constants are acceptable.

## 4. Data contracts

### 4.1 Stage 2 output: plain text plus informational tags

`raw_corpus_v2.json`:

```json
{
  "metadata": {
    "unique_words_count": 12345,
    "stats": { "extract": { "...": "..." } }
  },
  "files": [
    {
      "file_name": "example.pdf",
      "pages": [
        {
          "page_nr": 0,
          "text": "cleaned text",
          "tags": [
            { "word": "http://example.com", "type": "url" }
          ]
        }
      ]
    }
  ]
}
```

- Stage 2 is a sink: PDFs -> text. It may only add the informational
  `url`, `email`, and `phone` tags, and only when non-empty.
- URL/email/phone text is kept in the corpus instead of being blacklisted.
- Rejected pages are disregarded in v2; do not add `status` fields.

**Rejection semantics:** legacy `rejected_pages.json` / page `status: "Rejected"`
is page-level PDF rejection (a whole page excluded or marked), not sentence
rejection. Text-tagger sentence rejection (`skipped`) is separate and remains
supported by the text-tagger.

### 4.2 Stage 3+ pages: text + tags

`tags` is added only to pages that have entries:

```json
{
  "page_nr": 7,
  "text": "premyer-minis-tru, continuă.",
  "tags": [
    { "word": "premyer-minis-tru", "type": "hyphenised" }
  ]
}
```

Tag shape:

```json
{ "word": "...", "type": "...", "candidate": "..." }
```

Rules:
- `candidate` exists only on `hyphenated-multi-variant`.
- `word` is the word with surrounding punctuation removed.
- `word` must always exist in `text`.
- Tags are per distinct word per page.
- Committing a transformation replaces all occurrences of `word` on that page,
  preserving surrounding punctuation.
- Every commit retargets any other tag whose `word` was the old word.

Tag types:

| Type | Meaning | Candidate |
|---|---|---|
| `hyphenised` | pending; hyphenation not fully resolved | no |
| `dehyphenised-auto` | informational; automatically dehyphenised | no |
| `hyphenated-multi-variant` | informational; known term kept, whole-word join also matched | yes |
| `hyphenised-reduplication` | informational; repeated hyphenated word preserved | no |
| `proper-term` | informational; capitalised hyphenated sequence preserved | no |
| `proper-name` | informational; all-caps people/org name preserved | no |
| `romanism` | pending; Romanian diacritics not confirmed | no |
| `url` | informational; URL preserved from Stage 2 | no |
| `email` | informational; email address preserved from Stage 2 | no |
| `phone` | informational; phone number preserved from Stage 2 | no |

### 4.3 `dehyphenised_auto`

Per page, only fully resolved words:

```json
"dehyphenised_auto": [
  { "word": "ședința", "case_type": "lower_case", "pass": 1 }
]
```

### 4.4 `dehyphenised_failed_v2.json`

```json
{
  "terms": [
    { "candidate": "premyer-minis-tru", "file_name": "x.pdf", "page": 7, "pass": 1 }
  ]
}
```

- `candidate` is the current hyphenated word (no XML).
- `pass` is `1` or `2`.

### 4.5 Stats layout

Nested per stage; each stage preserves earlier stats:

```json
"metadata": {
  "unique_words_count": 0,
  "stats": {
    "extract": {},
    "dehyphenise": {},
    "deromanise": {}
  }
}
```

### 4.6 Glossary

- **Token:** whitespace-separated chunk, e.g. `ședința,`.
- **Word:** token without surrounding punctuation, e.g. `ședința`.
- **Punctuation:** stripped characters, e.g. `,`.
- **Known words:** words already seen in the corpus, lowercased.
- **Skip/postpone:** do not change now; leave a tag for later/human.
- **Retarget:** update a tag's `word` when the text surface changes.

## 5. Stage 1 — `mark_files_v2.py`

Purpose: scan PDFs, mark low-text pages, write `registry.json`.

`mark_files.py` is kept as the original scanner; `process_pdfs.py` has been
deleted; `mark_files_v2.py` is the current Stage 1. `USAGE.md` now documents
`mark_files_v2.py`; Docker files are off-limits.

### CLI

```
python mark_files_v2.py \
  [--directory/-d ./raw_pdfs] \
  [--registry/-r ./registry.json] \
  [--threshold/-t 300] \
  [--skip/-s ./skip.json]
```

### Skeleton

```python
def find_all_pdfs(directory):
    ...

def load_skip_registry(skip_file_path):
    # return {relative_path: set(page_numbers)}
    ...

def get_unprocessed_pages(file_path, text_threshold=300, skip_pages=None):
    # open PyMuPDF document, iterate pages, len(page.get_text()), skip set,
    # append page index when len <= threshold
    ...

def main():
    # argparse; scan; build registry; write indent=4
    ...
```

### Behavior

- Recursively find `*.pdf` under `--directory`.
- `skip.json` is optional; missing file means no skipped pages.
- For each file, write registry entry:
  `{file_name, relative_path, directory, unprocessed_pages}`.
  - `file_name` stays the basename (used for display in Stage 5).
  - `relative_path` is the POSIX-style path relative to `--directory`
    (e.g. `2014/foo.pdf`); for flat layouts it equals `file_name`.
- `skip.json` is keyed by `relative_path` only. Flat layouts still work because
  their `relative_path` equals the basename; there is no basename fallback.
- Fail fast on PDF read errors.
- Nested subdirectories now round-trip: Stage 2 rebuilds the path from
  `directory` + `relative_path`.

### Verification

- Run on `raw_pdfs/`; inspect `registry.json`.
- Expect one entry per PDF (155 for the current corpus), each with
  `file_name`, `relative_path`, `directory`, and `unprocessed_pages`; no
  exceptions.
- `python -c "import json; d=json.load(open('registry.json')); print(len(d['files']))"`.
- For a nested fixture, confirm `relative_path` is set and Stage 2 resolves the
  file.

## 6. Stage 2 — `extract_text_v2.py`

Purpose: read the registry, extract and clean text, write `raw_corpus_v2.json`.
Self-contained; no `utils.py` import.

### CLI

```
python extract_text_v2.py \
  [--registry registry.json] \
  [--corpus-location raw_corpus_v2.json] \
  [--quiet]
```

Do not add `--rejected-pages`; rejected pages are disregarded in v2.

Input handling: rebuild each PDF path from `directory` + `relative_path`.
`relative_path` is required; registries without it are rejected.

### Config loaders (inside this file)

```python
def load_chars_whitelist(path):
    # read lines, join, return set of chars
    ...

def load_patterns(path, multiline=False, skip_comments=True):
    # skip empty lines and lines starting with "//" or "#"
    # compile with re.MULTILINE when requested
    ...

def load_transformations(path):
    # split each line on "->"; strip both sides; "\s" target -> " "
    # return ordered list of (from_str, to_str)
    ...
```

### Word helpers (inside this file)

```python
def strip_surrounding_punctuation(word):
    # return (clean_word, leading_punct, trailing_punct)
    # keep hyphens; use [^\w\s-]* for leading/trailing
    ...

def passes_filter(word):
    # stage 1: all chars in allowed_chars
    # stage 2 fallback: any allowed pattern fullmatches
    ...
```

### Per-page pipeline (exact order)

1. `text = re.sub(r"\u00ad\s*", "", text)` (soft-hyphen join).
2. Blacklist removal:
   - for each compiled pattern: `text = pattern.sub(" ", text)`
   - then `text = re.sub(r"[ \t]+", " ", text)`
   - preserve newlines until after blacklist so `^`/`$` anchors work.
3. Transformations: `text = text.replace(from_str, to_str)` in file order.
4. Tag detection (after transformations, before token filtering):
   - URL: `(?:https?://|ftp://|file://|www\.)[^\s<>"]+`
   - EMAIL: `[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}`
   - PHONE: `(?<![\w+\-])(?!0\d-\d{2}(?:\s|$))(?:\+373|0)(?:[\s\-]*\d){7,11}(?!\w)`,
     post-filtered to `8 <= digit_count <= 12`. The extra guards reject a leading
     hyphen and date-like `0XX-XX` sequences.
   - Trim trailing `.,;:!?)]}'"` from URL/email matches; normalize phone
     internal whitespace to single spaces.
   - Tags are `{word, type}` with `type` in `url`, `email`, `phone`; dedupe by
     `(word, type)` preserving insertion order.
   - After detection, apply same-type absorption: drop a tag whose word is a
     strict substring of a longer tag of the same type on the same page, keeping
     the longer absorber. Different-type tags on identical spans are untouched.
     Spans from absorbed tags still bypass the word filter; stats count
     surviving tags only.
5. `words = text.split()`.
6. For each token:
   - `token = token.strip()`
   - `word, _, _ = strip_surrounding_punctuation(token)`
   - if the token overlaps a URL/email/phone tag span: keep it regardless of
     the word filter (emails with `@`, URLs with `#`/`=` are preserved)
   - elif `passes_filter(word)`: keep `token` (surface form with punctuation)
   - else: drop it and record illegal chars.
7. `text = " ".join(kept_tokens)`.

Do not add NFC, invisible/control removal, dash/quote/ligature normalization,
or `№` handling.

### Illegal-character report

- `illegal_chars` is `{char: set(words)}`.
- For each dropped word, add it to every offending char's set.
- After processing, print exactly in the current grouped style:

```
----------
illegal group:'X':
  'word'
  ...
```

- Console only.

### Output and stats

```json
{
  "metadata": {
    "unique_words_count": 0,
    "stats": {
      "extract": {
        "files": 0,
        "pages": 0,
        "skipped_pages": 0,
        "tokens_kept": 0,
        "tokens_dropped": 0,
        "unique_words": 0,
        "blacklist_removals": {},
        "transformations_applied": {},
        "soft_hyphen_joins": 0,
        "illegal_chars": {},
        "url_tags": 0,
        "email_tags": 0,
        "phone_tags": 0
      }
    }
  },
  "files": [
    { "file_name": "...", "pages": [ { "page_nr": 0, "text": "..." } ] }
  ]
}
```

- `tags` is added only to pages that have URL/email/phone tags.
- `--quiet` suppresses progress/report only.
- Fail fast on missing registry entries or unreadable PDFs.

### Config changes required for this stage

- `allowed_chars.txt`: add uppercase `Q` only. Keep `q`, `w`, `x`.
- `allowed_patterns.txt`: keep contents; implement as fallback.
- `not_allowed_patterns.txt`: remove URL/email/phone deletion patterns; keep
  boilerplate regexes (Section 12).
- `transformations.txt`: no changes.

### Verification

- Only `url`, `email`, and `phone` tags may appear (and only when non-empty).
- `metadata.stats.extract` exists, including `url_tags`, `email_tags`, and
  `phone_tags`.
- Illegal-char report prints unless `--quiet`.
- `python -c "import json; d=json.load(open('raw_corpus_v2.json')); print(sum(len(f['pages']) for f in d['files']))"`.

## 7. Stage 3 — `dehyphenise_v2.py`

Purpose: resolve hyphenated words, add tags, write
`dehyphenised_corpus_v2.json` and `dehyphenised_failed_v2.json`.
Self-contained.

### CLI

```
python dehyphenise_v2.py \
  [--input raw_corpus_v2.json] \
  [--output dehyphenised_corpus_v2.json] \
  [--failed dehyphenised_failed_v2.json] \
  [--quiet]
```

### Constants (copy proper-term regexes exactly)

```python
_PROPER_TERM_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]*\s*(\-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]+)+')
_PEOPLE_ORG_NAMES_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+(\s*-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+)+')
_HYPHEN_CANDIDATE_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+\s*(-\s*[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+)+')
MAX_HYPHENS = 6
```

### Skeleton

```python
def load_known_words(path):
    # returns exact set and lowercase set; missing file -> empty sets
    ...

def load_known_hyphenated(path):
    # one term per line; returns exact and lowercase sets
    ...

def load_patterns(path, multiline=False, skip_comments=True):
    ...

def build_vocabulary(corpus):
    # words from text, punctuation stripped, lowercased
    # exclude hyphenated candidates
    # include numbers
    # add known_word_bank.txt
    # returns exact set, lowercase set
    ...

def split_word_and_punct(token):
    # returns (word, prefix, suffix)
    ...

def generate_variants(word):
    # all keep/remove hyphen combinations, excluding identity; cap MAX_HYPHENS
    ...

def is_known_hyphenated(word, known_hyph, known_hyph_lower, patterns):
    ...

def greedy_partial(word, known_words, known_words_lower):
    # current greedy longest concatenation, output chunks joined by "-"
    ...

def resolve_word(word, pass_no, vocab, known_hyph, patterns, page):
    # Phase P -> R -> B -> A -> C; returns a result object/dict or None
    ...

def commit_word(page, old, new, tag_type, case_type=None, pass_no=None):
    # replace all word occurrences in text, retarget tags, update tags
    ...

def process_page(page, pass_no, ...):
    ...

def main():
    ...
```

### Vocabulary

Build at the start of pass 1 and again at the start of pass 2.

- Corpus vocabulary: word cores from page text, surrounding punctuation stripped,
  lowercased. Exclude hyphenated candidates. Include numbers.
- Add `dehyphenise_files/known_word_bank.txt`.
- Exact set + lowercase set.

Known-hyphenated sources:
- `dehyphenise_files/known_hyphenated_words.txt` (dedicated external DB, one term/line).
- `dehyphenise_files/known_hyphenated_word_patterns.txt` (regex, comment-aware).
- Match exact first, then lowercase.

### Candidate detection

- Normalize spaces around hyphens first (current behavior):
  `word - word` -> `word-word`.
- Split text into tokens; separate surrounding punctuation; keep hyphens in the word.
- Candidate if `_HYPHEN_CANDIDATE_RE` matches the word.
- Include existing `hyphenised` tags on rerun.
- Never reprocess informational tags.
- `url`, `email`, and `phone` are informational tag types; words carrying them
  are skipped as candidates and are never hyphenated or retargeted.

### Resolution phases — precedence P -> R -> B -> A -> C

#### Phase P — proper terms/names (legacy preservation, now tagged)

- If `_PEOPLE_ORG_NAMES_RE.search(word)`: keep word, add `proper-name`,
  stat `people_org_preserved`, return.
- Else if `_PROPER_TERM_RE.search(word)`: keep word, add `proper-term`,
  stat `proper_term_preserved`, return.
- No `dehyphenised_auto` entry.
- Limitation: only all-parts-capitalised / all-caps match; `Premyer-ministru` does not.

#### Phase R — hyphenated reduplication

- Qualifies when splitting the word on `-` yields at least two non-empty parts,
  all parts are equal case-insensitively, the repeated part contains at least one
  letter, and the repeated part is a known word (exact or lowercase).
- Keep word unchanged (no dehyphenisation), remove pending `hyphenised`, add
  `hyphenised-reduplication`, stat `reduplication`, return.
- No `dehyphenised_auto` entry. Informational; never reprocessed on reruns.

#### Phase B — known hyphenated

- If `is_known_hyphenated(word, ...)`:
  - `joined = "".join(word.split("-"))`
  - If `joined` is a known word (exact or lower):
    - keep word; add `hyphenated-multi-variant` `{candidate: joined}`.
  - Else:
    - keep word; remove pending `hyphenised` tag for it.
  - Stat `known_hyphenated`, return.

#### Phase A — whole word

- `joined = "".join(parts)`
- If `joined` is a known word (exact first, then lower):
  - commit `old -> joined`
  - remove `hyphenised`
  - add `dehyphenised-auto`
  - add `dehyphenised_auto` entry `{word: joined, case_type, pass}`
  - stat, return.

#### Phase C — variants + greedy fallback

1. If number of hyphens > `MAX_HYPHENS`: skip variant generation, go to greedy,
   stat `capped`.
2. Else generate all non-identity keep/remove variants.
3. `term_variants = [v for v in variants if is_known_hyphenated(v, ...)]`.
4. If `term_variants`: choose the variant with the most kept hyphens, then
   lexicographic; commit it as confirmed:
   - remove `hyphenised`
   - add `dehyphenised-auto`
   - add `dehyphenised_auto` entry
   - stat, return.
5. Else greedy partial:
   - `parts = word.split("-")`
   - from left to right, find the longest `j` such that
     `"".join(parts[i:j])` is a known word; emit that chunk and advance.
   - if no match, emit `parts[i]` and advance one.
   - `partial = "-".join(chunks)` (unresolved hyphens kept).
   - if `partial != word`: commit partial, keep `hyphenised` tag on the new word,
     stat partial, return.
   - else: keep word and tag, stat unresolved.

### Two passes

Pass 1:
- Build vocabulary.
- Process all pages/candidates.
- Record `stats.pass1`.

Pass 2:
- Rebuild vocabulary from updated text (joined words now known).
- Process existing `hyphenised` tags + re-detect untagged candidates.
- Record `stats.pass2`.

### Tag lifecycle and retargeting

When committing `old -> new` on a page:
- replace all occurrences of `old` as a word in text (preserve punctuation);
- for every tag on the page with `word == old`, set `word = new`;
- merge/dedupe tags with the same `(word, type)`;
- drop stale tags whose word no longer exists; count `stale_tags_dropped`.

Informational tags are never reprocessed. `url`, `email`, and `phone` tags are
additionally exempt from stale checks so Stage 2 metadata survives Stage 3.
Rerun-safe: dedupe `(page, word, type)`.

### Output data

- Add `tags` only to pages with entries.
- `dehyphenised_auto` per page: `{word, case_type, pass}` for fully resolved words.
- `dehyphenised_failed_v2.json`: `{terms:[{candidate, file_name, page, pass}]}`.

### Stats

```json
"dehyphenise": {
  "pass1": { "detected": 0, "resolved": 0, "unresolved": 0, "phases": {} },
  "pass2": { "detected": 0, "resolved": 0, "unresolved": 0, "phases": {} },
  "totals": { "detected": 0, "resolved": 0, "unresolved": 0 },
  "case": { "exact": 0, "lower": 0, "upper": 0, "title": 0, "mixed": 0 },
  "preserved": { "known_hyphenated": 0, "proper_term": 0, "proper_name": 0,
                 "reduplication": 0 },
  "multi_variant": { "count": 0, "samples": [] },
  "multi_hyphen": { "candidates": 0, "hyphens_seen": 0, "capped": 0, "kept": 0, "removed": 0 },
  "failures": { "unique": 0, "total": 0, "samples": [] },
  "stale_tags_dropped": 0
}
```

- Recompute `metadata.unique_words_count` after Stage 3.
- `metadata.hyphenated_candidates_count` becomes the real total detected.
- Console report preserves the current style (total, success, exact/lower,
  failures, unique/total table, sample lists max 40) plus pass 1/2 breakdown.
- `--quiet` suppresses progress/report.

### Verification examples

- Whole-word join: known word exists -> text updated, `dehyphenised-auto`,
  `dehyphenised_auto` entry with pass.
- Known term: `premyer-ministru` in DB -> kept; if `premyerministru` known,
  `hyphenated-multi-variant` with candidate.
- Partial: `premyer-minis-tru` with `premyer` and `ministru` known and no term ->
  text `premyer-ministru`, keep `hyphenised`.
- Proper: `Ana-Sözü` -> `proper-term`; `PREMYER-MINISTRU` -> `proper-name`.
- No XML tags anywhere.

## 8. Stage 4 — `deromanise_v2.py`

Purpose: replace Romanian diacritics with Gagauz equivalents where verified.
Self-contained. Deromanise does only its own job.

### CLI

```
python deromanise_v2.py \
  [--input dehyphenised_corpus_v2.json] \
  [--output deromanised_corpus_v2.json] \
  [--quiet]
```

### Skeleton

```python
ROMANIAN_TO_GAGAUZ = {"ș": "ş", "ț": "ţ", "Ș": "Ş", "Ț": "Ţ"}

def build_known_words(corpus):
    # words from text, punctuation stripped, lowercased
    ...

def iter_words_with_diacritics(text):
    # yields (word, prefix, suffix)
    ...

def map_romanisms(word):
    ...

def process_page(page, known_words, known_sets):
    ...

def main():
    ...
```

### Logic (Option B)

Mapping: `ș -> ş`, `ț -> ţ`, `Ș -> Ş`, `Ț -> Ţ`.

Known words:
- corpus words with surrounding punctuation stripped, lowercased.
- numbers and hyphenated words included as they appear.
- do not use `known_word_bank.txt` here.

One pass:

```python
for page in pages:
    for word in words_with_diacritics(page.text) + existing_romanism_tags(page):
        corrected = map_romanisms(word)
        if corrected.lower() in known_words:
            replace_word(page, word, corrected)   # preserve punctuation
            retarget_tags(page, word, corrected)  # keep tag.word valid
            remove_tag(page, word, "romanism")
            stats.found += 1
        else:
            add_tag(page, word, "romanism")       # {word, type}
            stats.not_found += 1
```

Rules:
- No hyphenation logic. Hyphenated words are processed like any word; if the
  whole corrected form is not known, they get a `romanism` tag.
- Skip words carrying `url`, `email`, or `phone` tags in `gather_candidates`;
  never add `romanism` tags to them. Preserve those tags through stale checks.
- No candidate on `romanism`.
- Do not update `dehyphenised_auto` (accepted tradeoff: it may keep old spellings).
- Tag retargeting applies to keep `tag.word` valid.
- No `deepcopy`; mutate in place and write.
- Precompiled mapping.
- Rerun: process existing `romanism` tags + newly detected words; dedupe.

### Stats

```json
"deromanise": {
  "checked": 0,
  "found": 0,
  "not_found": 0,
  "romanism_tags": 0,
  "case_stats": {},
  "found_examples": [],
  "not_found_examples": []
}
```

- Console report: total checked, found, not found, romanism tags, up to 10 examples.
- `--quiet` suppresses report.

### Verification

- Corrected words in text; no `romanism` tag when confirmed.
- Unconfirmed words remain in text with `romanism` tags.
- `dehyphenised_auto` unchanged.

## 9. Stage 5 — `labelstudio_export_v2.py`

Purpose: read Stage 4 output and emit a plain JSON list of tasks compatible with
`/workspace/text-tagger` import. Self-contained. Do not modify text-tagger.

### CLI

```
python labelstudio_export_v2.py \
  [--input deromanised_corpus_v2.json] \
  [--output labelstudio_import_v2.json] \
  [--quiet]
```

### Inline sentence splitter (copy exactly)

```python
_SENTENCE_SPLIT_RE = re.compile(
    r"(?<!(?<![A-ZÄÜÖÇŢŞ])[A-ZÄÜÖÇŢŞ]\.)"
    r"(?<=\.|!|\?|;)\s*"
    r"(?=[\"']{0,1}[A-ZÄÜÖÇŢŞ][^.!?]{4})"
)

def split_sentences(text):
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]
```

- Split each page independently; no sentences span pages.
- Drop empty sentences; 1-based `sentence_index` per page.
- Before splitting, URL/email/phone tag words are temporarily swapped for
  private-use placeholders (U+E000/U+E001) and restored afterwards, so the
  splitter cannot break inside them; offsets are computed on the restored text.

### Tag matching

For each sentence:
- Tokenize on whitespace with offsets.
- Strip surrounding punctuation:
  `lead = re.match(r'[^\w\s-]*', token)`, `trail = re.search(r'[^\w\s-]*$', token)`.
- Match tag words by whole-word equality only.
- Exact case first; if no exact matches, case-insensitive matches.
- Exception: `url`, `email`, and `phone` tags use exact substring matching in
  the sentence (phones may contain spaces); emit all substring occurrences.
- Emit all occurrences in the chosen set.
- Punctuation excluded from match, included in offsets.
- Sort tags by `left_pos` (ties: `right_pos`, then `type`).
- Tags not found: count `tag_not_found`, no tag emitted.
- Overlaps are all emitted; current text-tagger drops them until refactored.

### Task shape

```json
{
  "data": {
    "raw_text": "...",
    "file_name": "...",
    "page_nr": 0,
    "sentence_index": 1,
    "total_sentences": 3,
    "file_line": "x.pdf | page 1",
    "page_line": "sentence 1/3 (33%)",
    "tags": [
      {"left_pos": 0, "right_pos": 5, "type": "romanism", "candidates": []}
    ]
  }
}
```

- `left_pos` inclusive, `right_pos` exclusive, relative to `raw_text`.
- `candidates` = `[candidate]` for `hyphenated-multi-variant`, else `[]`.
- Emit all tag types: `hyphenised`, `romanism`, `hyphenated-multi-variant`,
  `hyphenised-reduplication`, `proper-term`, `proper-name`, `dehyphenised-auto`,
  `url`, `email`, `phone`.
- No `predictions`; no `status`.
- Output: plain JSON list, `ensure_ascii=False`, `indent=2`, UTF-8.

### Stats (console only)

- files, pages, sentences, tasks
- tags per type
- `tag_not_found` count + capped samples
- total tags

`--quiet` suppresses the report.

### Verification

- `python -c "import json; d=json.load(open('labelstudio_import_v2.json')); print(type(d).__name__, len(d))"` -> `list N`.
- Every task has `data.raw_text`, `file_name`, `page_nr`, `sentence_index`, `tags`.
- Offsets satisfy `0 <= left < right <= len(raw_text)`.

## 10. Execution order

1. Stage 1: create `mark_files_v2.py`; delete `process_pdfs.py`; update
   `USAGE.md` (root `Dockerfile` already updated).
2. Stage 2: apply config changes; create `extract_text_v2.py`.
3. Stage 3: create `dehyphenise_v2.py`.
4. Stage 4: create `deromanise_v2.py`.
5. Stage 5: create `labelstudio_export_v2.py`.
6. Regenerate artifacts (Section 13).

## 11. Implementation checklist

Status: all core stages are implemented and verified. Evidence is noted per item.

### Stage 1
- [x] Create `mark_files_v2.py` with argparse and dict skip map.
- [x] Delete `process_pdfs.py`.
- [x] Update `USAGE.md` references (root `Dockerfile` already updated).
- [x] Run on `raw_pdfs/`; verify registry (155 entries).
- [x] Add `relative_path` to registry entries and skip lookups (Stage 1/2).

### Stage 2
- [x] Add uppercase `Q` to `allowed_chars.txt`.
- [x] Keep boilerplate regexes and remove URL/email/tel patterns.
- [x] Create `extract_text_v2.py`.
- [x] Verify only `url`/`email`/`phone` tags, stats present, illegal report.
- [x] Verify URL/email/phone tagging and filter exemption with a small fixture.
- [x] Verify soft-hyphen join and blacklist space-collapse with a small fixture.
- [x] Rebuild PDF paths from `relative_path` (no fallback).

### Stage 3
- [x] Create `dehyphenise_v2.py`.
- [x] Implement P/R/B/A/C and two passes.
- [x] Implement tag retargeting and rerun behavior.
- [x] Verify the four examples in Section 7.
- [x] Verify no XML tags in text.

### Stage 4
- [x] Create `deromanise_v2.py`.
- [x] Verify Option B and no `dehyphenised_auto` changes.

### Stage 5
- [x] Create `labelstudio_export_v2.py`.
- [x] Verify task list, fields, offsets, sentence indexes.
- [x] Verify all tag types appear where expected.

### Tests
- [x] Unit tests for all five v2 stages plus a pipeline smoke test.
- [x] Update the two ranker-server word-perplexity tests to match the
      implemented logging format (Section 22.3).

## 12. Config changes (exact)

### `extract_text_files/allowed_chars.txt`
- Add uppercase `Q`.
- Keep `q`, `w`, `x`, and everything else.

### `extract_text_files/allowed_patterns.txt`
- Keep contents.
- Implement as second-stage fallback.

### `extract_text_files/not_allowed_patterns.txt`
- Remove the URL patterns (`http://`, `https://`, `www\.`, `ftp://`,
  `file://`), the email regex, the generic `(http|https)?://` regex, and the
  whole-line `tel|fax|e-mail|www\.` deletion. These now become tags instead.
- Keep the masthead, continuation, page-number, photo-credit, and publisher
  boilerplate patterns. Preserve date-header lines (do not remove month names).
  Comment lines are skipped by v2.

```regex
^\s*Ana Sözü Ana Sözü Yaşa, benim Halkım!.*$
(?:Sonu\.\s*)?Çeketmesi\s*\d+-ci sayfada\.?
^\s*\d+-ci sayfada\s*$
Foto\s*-\s*"Ana Sözü"
^\s*Çıkêr\s+14\.08\.1988.*$
^\s*Todur\s+ZANET\s+Baş\s+redaktor.*$
```
- Do not add a bare-domain pattern.

### `extract_text_files/transformations.txt`
- No changes.

### `dehyphenise_files/known_hyphenated_words.txt`
- Create if missing; one term per line; maintained externally.

### `dehyphenise_files/known_hyphenated_word_patterns.txt`
- Keep; comment-aware loading.

### `dehyphenise_files/known_word_bank.txt`
- Keep.

## 13. Regeneration commands

Regenerate the artifacts with:

```
python mark_files_v2.py
python extract_text_v2.py
python dehyphenise_v2.py
python deromanise_v2.py
python labelstudio_export_v2.py
```

Expected outputs:
- `registry.json`
- `raw_corpus_v2.json`
- `dehyphenised_corpus_v2.json`
- `dehyphenised_failed_v2.json`
- `deromanised_corpus_v2.json`
- `labelstudio_import_v2.json`

Current regenerated results (for reference; counts are corpus-specific):
- 155 PDFs; 44,348 exported tasks; 0 inline XML tags.
- Stage 3: 45,192 candidates detected, 34,554 resolved, 10,638 unresolved.
- Stage 4: 3,007 checked, 1,979 corrected, 1,028 `romanism` tags.
- Stage 2 reruns are byte-for-byte idempotent (identical file/page order, text,
  tags, and stats).
- Only `registry.json` changed after the `relative_path` rollout; all downstream
  artifacts were unchanged.

Run the tests with:

```
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

## 14. Acceptance criteria / definition of done

Global:
- No inline XML tags in any stage's `text`.
- Stages are self-contained; no imports from other v2 stages.
- Original scripts untouched except `process_pdfs.py` deletion and doc updates.
- Rerunning any stage does not duplicate tags or `dehyphenised_auto` entries.
- Stats nested per stage and earlier stats preserved.

Stage 2:
- Only `url`, `email`, and `phone` tags may appear; no other tag types.
- URL/email/phone text is kept and tokens overlapping those tags bypass the
  word filter.
- `metadata.stats.extract` present, including URL/email/phone tag counters.
- Illegal-char report grouped by character (console).
- Soft hyphens joined.
- Blacklist match replacement uses a single space/collapse.

Stage 3:
- Tags only on pages with entries.
- `dehyphenised_auto` entries have `{word, case_type, pass}`.
- `dehyphenised_failed_v2.json` entries have `{candidate, file_name, page, pass}`.
- Proper-term/name tags present for matching sequences.
- `hyphenated-multi-variant` has a `candidate`.
- Partial joins keep unresolved hyphens.
- Pass 2 stats present.
- `url`, `email`, and `phone` tags survive unchanged.

Stage 4:
- Option B whole-word verification.
- No `dehyphenised_auto` changes.
- `romanism` tags have no candidate.
- Tag retargeting keeps `tag.word` valid.
- Words with `url`, `email`, or `phone` tags are skipped.

Stage 5:
- Plain JSON list.
- Task fields and offsets valid.
- All tag types emitted; overlaps emitted.
- `url`, `email`, and `phone` use exact substring matching.
- Console stats.

## 15. OPEN items and decisions

1. Bare-domain blacklist (`gagauzinfo.md`, `parlament.md`): **deferred / not
   added**. It risks removing legitimate abbreviations. `not_allowed_patterns.txt`
   stays as-is.
2. Exploratory scripts migration (`count_word_occurrences`, SentencePiece,
   token probability, n-gram): **deferred / out of scope**; not part of the
   pipeline.
3. Docs updates beyond `USAGE.md` and `Dockerfile`: **resolved**. `README.md` now
   documents the v2 pipeline.
4. Stage 1 nested-directory behavior: **resolved** — `relative_path` (POSIX,
   relative to `--directory`) is required; `file_name` stays the basename.
   Stage 2 rebuilds paths from `directory` + `relative_path`; `skip.json` is
   keyed by `relative_path` only (no basename fallback).

## 16. Do-not-do list

- Do not modify `/workspace/text-tagger`.
- Do not modify `tagger.py`, `tagger_files/*`, `ranker_server*`.
- Do not add shared modules (`utils_v2.py`, `corpus_meta_v2.py`, etc.).
- Do not reformat unrelated code.
- Do not change `transformations.txt` behavior.
- Do not add NFC/invisible/dash/quote/ligature normalization in Stage 2.
- Do not remove `q`, `w`, or `x` from `allowed_chars.txt`.
- Do not update `dehyphenised_auto` in Stage 4.
- Do not add `candidate` to pending tags (`hyphenised`, `romanism`).
- Do not introduce XML tags in `text`.
- Do not modify Docker files unless explicitly asked.
- Do not commit to git unless asked.

## 17. Reporting protocol for the next session

After each stage, report:
- Files created/edited/deleted.
- Commands run.
- Verification output (counts, a few sample tasks/tags).
- Any OPEN item encountered.
- Stop after the stage if the human wants incremental review.

## 18. Decision log

- Keep repo2; discard repo1 after salvaging `PLAN.md`. Docker changes are
  off-limits.
- All new scripts use `_v2`; originals untouched until removal.
- No shared code module; stages self-contained.
- Stage 1: keep `mark_files.py`; create `mark_files_v2.py`; delete `process_pdfs.py`.
- Stage 2: no hyphenation tags; uppercase Q added; q/w/x kept; 2-stage filter;
  soft-hyphen join; blacklist comment-aware/MULTILINE; boilerplate kept; space
  replacement with horizontal-space collapse; no extra normalization; rejected
  pages disregarded.
- Stage 2 URL/email/phone: keep the text, add informational tags, remove the
  matching blacklist patterns, exempt tagged token spans from the word filter,
  add `url_tags`/`email_tags`/`phone_tags` stats. Phone detection is conservative.
  Same-type absorption drops shorter tags contained in longer same-type tags;
  different-type tags on identical spans are kept and stats count survivors.
- Stage 3: two passes; P->R->B->A->C; proper terms/names tagged; known hyphenated DB
  exact then lower; Phase C variant match + greedy partial joins; partial joins keep
  unresolved hyphens; per-distinct-word-per-page; tags only on non-empty pages;
  failed file includes pass; `dehyphenised_auto` `{word, case_type, pass}`;
  rerun-safe.
- Stage 3 reduplication: P->R->B->A->C; equal case-insensitive hyphenated parts with
  a known repeated word are preserved, tagged `hyphenised-reduplication`, and never
  dehyphenised. This is informational and excluded from rerun processing.
- Stage 4: Option B whole-word; no hyphenation logic; no `dehyphenised_auto` updates;
  no candidate on `romanism`; known words from cleaned corpus words.
- Stage 5: plain task list; inline sentence splitter; exact then case-insensitive
  fallback; all occurrences; all tag types; overlaps emitted; indent=2; console stats.
- Status: core Stages 1-5 implemented and artifacts regenerated; `relative_path`
  is implemented in Stages 1-2 and Stage 2 reruns are byte-for-byte idempotent.
- Ranker word perplexity: keep the compact single-line `word=perplexity` map and
  the three prefixed `/predict` log lines; update the stale tests to match.
- Docker files are off-limits unless explicitly requested.
- Stage 2 phone detection keeps the extra leading-hyphen and date-like guards.
- Stage 5 wraps the inline splitter with private-use placeholders for
  URL/email/phone words (U+E000/U+E001) so sentences do not split inside them.
- Stage 1/2: `relative_path` is required (POSIX, relative to `directory`);
  `file_name` stays the basename; `skip.json` keys on `relative_path` only (flat
  layouts still work because `relative_path` equals the basename).
- §21 text-tagger fixes are implemented in text-tagger commit `79947d9` and were
  confirmed by the user on 2026-11-26.
- §23 fetch-next-batch reload glyph is implemented in text-tagger commit
  `8675ef1` and confirmed by the user on 2026-11-26.
- §22.1 review logging is committed in text-tagger `9b4da3c`. Logs use
  `Importing...|Submitting...|Unapproving...|Skipping...|Reopening... [status=...;
  job_id=...; file=...; relative_path=...; page=...; sentence=...; text='...']`;
  statuses are imported/approved/rejected/unapproved/skipped/reopened; text is
  capped at 20 characters plus `...`; no score, model version, event, or
  from-status fields. Reject logs `Submitting... [status=rejected]` while
  persisting `skipped`; Skip logs `Skipping... [status=skipped]`. Action failures
  log `status=failed` with the intended action prefix and a `reason` field.
- §25 tag-click prefill uses `tagPrefill(job, index, tagColors)` in
  `static/logic.js`; identical spans resolve by `tag_color_config.json` priority.
  Only an explicit tag click fills the replacement box and focuses it (caret at
  end). Internal caret/selection changes clear the box as before; clearing the
  selection clears it. No ranker or persistence changes. Committed in
  text-tagger `10f0c89` and confirmed by the user on 2026-11-26.
- §32-§36 were recorded as backlog on 2026-11-26. §36 is now implemented; §32-§35
  remain proposed (low-probability/new-word tags, async ranker sorting, a
  floating first candidate, and number normalization for perplexity).
- §36/§38 parent implementation is committed in `7dec9f0`; §37/§38 text-tagger
  implementation is committed in `ffebaa1`; user confirmed the behavior on
  2026-11-27.
- §36 manual-corpus identity is `(source.file_name, source.relative_path,
  source.page_nr, source.sentence_index)`, string-normalized; `total_sentences`
  and `original` are not guards. Incoming records with missing/empty coordinates
  get HTTP 400 before corpus or cache mutation. Repeated submissions replace all
  matching records; existing files are not migrated at startup.
- §36 writes are atomic and durable by default; `RANKER_MANUAL_CORPUS_BUFFERED_MODE`
  and `RANKER_MANUAL_CORPUS_FLUSH_SECONDS` provide opt-in buffered development
  mode. Caches are rebuilt after each accepted upsert.
- §37 allows rejecting approved text-tagger items. Approve/Reject/Skip set a
  transient `item.submitting`, disable actions, and update local status only after
  the ranker webhook returns 2xx; a NACK keeps the old status and reports the
  upstream detail in the existing toast.
- §38 ranker `/push` now accepts `{"project": ...}` from text-tagger. If the
  project has no LS project ID yet, `/push` runs the setup initialization
  (persist ID, sync dispatched state) without dispatching a batch, then performs
  the normal single push and returns the normal `/push` shape.
- Next feature is not selected.
- Documentation convention: one living `HANDOFF.md` rewritten per feature;
  `GENERAL-PLAN.md` is the permanent progress ledger.
- Parent `text-tagger` gitlink is still at `08e1925` (`AD`) and was not updated by
  these commits; text-tagger HEAD is `ffebaa1`. Update the gitlink deliberately if
  the parent should pin the new text-tagger revision.
- Sections 20-38 are retained as an appendix (future/backlog), not core scope.

## 19. URL/email/phone tagging (implemented)

Stage 2 detects and tags URL, email, and phone text after transformations and
before token filtering. Detection regexes:

```regex
(?:https?://|ftp://|file://|www\.)[^\s<>"]+
[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}
(?<![\w+\-])(?!0\d-\d{2}(?:\s|$))(?:\+373|0)(?:[\s\-]*\d){7,11}(?!\w)
```

- URL/email matches trim trailing `.,;:!?)]}'"`.
- Phone matches must contain 8-12 digits and are normalized to single spaces.
- Tags are `{word, type}` and deduplicated by `(word, type)` in insertion order.
- Same-type absorption drops a tag whose word is a strict substring of a longer
  same-type tag on the same page (e.g. `http://anasozu` is absorbed by
  `http://anasozu.com/x`). Different-type tags on identical spans are kept.
  Absorbed tags still contribute their spans to filter exemption; stats count
  surviving tags only.
- Tokens overlapping a tag span bypass the word filter, so `@`, `#`, and `=`
  survive.
- Stage 3 treats these as informational and preserves them; Stage 4 skips them;
  Stage 5 uses exact substring matching for them.
- The URL/email/phone blacklist patterns and the `tel|fax|e-mail|www.` whole-line
  deletion are removed. Boilerplate removals stay. No bare-domain pattern is
  added.

## Appendix — Backlog / future work

Sections 20-38 are downstream or exploratory work, not part of the core corpus
pipeline. Most text-tagger items live in `/workspace/text-tagger` (out of scope
for this repo); ranker items live in `ranker_server_files/`. Section 22.3 is the
one implemented item here; its tests are up to date.

## 20. Basic authentication (to implement)

Add HTTP Basic Auth to the text-tagger service (and optionally the ranker server
endpoints) before exposing it beyond a trusted network.

Scope and requirements:
- Protect text-tagger UI and API routes; leave `/api/ui-config` or a dedicated
  health endpoint unauthenticated if needed for container health checks.
- Credentials from environment/config, never committed:
  - `TEXT_TAGGER_BASIC_USER`
  - `TEXT_TAGGER_BASIC_PASSWORD`
- Disable auth when both are unset (local development); enable it when set.
- Return `401 Unauthorized` with `WWW-Authenticate: Basic realm="text-tagger"`
  on missing/invalid credentials.
- Use constant-time comparison (`hmac.compare_digest`).
- Do not log credentials.
- Document that Basic Auth must be used over TLS when exposed beyond localhost.
- Optional: apply the same or separate credentials to ranker server
  `/setup`, `/webhook`, `/push`, `/predict`.
- Tests:
  - auth disabled: requests succeed;
  - auth enabled: missing/wrong credentials → 401;
  - correct credentials → expected response;
  - health check remains reachable.
- Docker Compose / docs: wire the env vars and show an example (Docker changes
  only if explicitly requested).
- Out of scope: user accounts, sessions, OAuth, per-user permissions.

## 21. Known text-tagger bugs to fix

Status: implemented in text-tagger commit `79947d9` and confirmed by the user on
2026-11-26. Evidence: text-tagger 53 Python tests and the Node logic suite pass;
parent suite remains at 101 tests.

1) **Selecting text and choosing a tag does not apply it.**
   - Repro: select a span in the sentence editor, choose an existing tag from the tag toolbar.
   - Expected: the tag is applied to the selected span and remains visible/selectable.
   - Investigate: selection/caret offsets, apply button handler, tag toolbar state, overlap validation after the overlap-preservation change.

2) **A newly created tag type is not immediately available on the same unapproved sentence.**
   - Repro: on a reviewing sentence, create a new custom tag, then select text again.
   - Expected: the new tag type appears in the toolbar for the current sentence before approval/save.
   - Investigate: tag-type list source (`/api/tag-types` currently derived from approved tasks), local UI cache refresh after creating a tag, and whether the current job’s own tags are included.

Both need regression tests in the text-tagger UI/logic suite.

## 22. Text-tagger logging and storage format (logging implemented; storage implemented)

Status: §22.1, §22.2, and §22.3 are implemented.

1) **Log predicted sentences and scores.**
   Status: implemented in text-tagger on 2026-11-26; the ranker is unchanged.
   Each new import, status transition, and action failure logs one action-prefixed line:
   `Importing... [status=imported; job_id=...; file=...; relative_path=...; page=...; sentence=...; text='...']`.
   Actions are `Importing...`, `Submitting...`, `Unapproving...`, `Skipping...`,
   and `Reopening...`; statuses are `imported`, `approved`, `rejected`,
   `unapproved`, `skipped`, `reopened`; `text` is capped at 20 characters plus
   `...`. Score, model version, `event`, and `from_status` are intentionally
   omitted. UI Reject sends `action=reject` and logs
   `Submitting... [status=rejected]` while persisting `skipped`; UI Skip logs
   `Skipping... [status=skipped]`. Action failures log `status=failed` with the
   intended action prefix and a `reason` field, covering missing jobs, invalid
   approval requests, and failed upstream webhooks. Evidence: 62 text-tagger
   Python tests and the Node suite pass; parent suite remains at 101.
   - `backlog.py`: added `review_text_preview`, action mapping, per-import and
     per-transition logging, `log_status` override for Reject, and
     `log_review_failure(action, task, reason, job_id)`.
   - `server.py`: maps `action=reject` to log status `rejected`; logs failures for
     invalid approval requests, missing jobs, failed approve webhooks, and failed
     rejection webhooks.
   - `static/index.html`: Reject sends `action=reject`; the backlog Skip action
     sends `action=skip`.
   - `test_backlog.py` / `test_server.py`: cover import logging, all transitions,
     Reject override, text-preview boundaries, failure reason/status, missing
     jobs, and failed webhooks.
   - `README.md`: documents the format, actions/statuses, and failure entries.
   - No ranker changes; committed in text-tagger `9b4da3c`.
   - Log each predicted/served sentence with its score and coordinates:
     timestamp, task/job id, `file_name`, `page_nr`, `sentence_index`, score, model version, and whether it was approved/rejected/skipped.
   - Use the existing logging style; do not log credentials or full secrets.
   - Decide whether logs live in text-tagger, the ranker, or both.

2) **Persisted review format (implemented).**
   - The ranker's `manual_tagged_corpus.json` now stores one array containing
     both approved and rejected records:
     - approved: `original`, `corrected`, `rejected: false`, `author`, `source`,
       `tags`;
     - rejected: `original`, `corrected: null`, `rejected: true`, `author`,
       `source` (no `tags`).
   - `source` stores `file_name`, `relative_path`, `page_nr`, `sentence_index`,
     and `total_sentences`; `relative_path` flows from Stage 2 through Stage 5
     task data.
   - The legacy `index`, `before`, and `tagged` fields are removed and are not
     read. `tagger.py` still writes them and is documented as legacy /
     non-interoperable.
   - The text-tagger backlog schema is unchanged; the ranker accepts its task
     `data` as-is.
   - Tests cover approve, reject, source fields, `relative_path`, and ignoring
     legacy records.

3) **Word-level perplexity transparency for sentence ranking (implemented).**
   - `RANKER_DEBUG_WORD_PERPLEXITY=1` enables per-word logging on `/predict`.
   - Logs the sentence, aggregate score, then a compact `word=perplexity` map; `?` for unavailable/unknown.
   - Computed in the ranker server from the ranker’s trained models; tagger files
     stay model-agnostic and only expose normal scoring.
   - Covers morph/SentencePiece modes; missing models degrade to `?`.
   - Tests cover tokenization, alignment, missing scores, and `/predict` logging.
     The two logging/format tests currently need updating to match the compact
     single-line output.

## 23. Text-tagger reload / fetch-next-batch button

Status: implemented in text-tagger commit `8675ef1` on 2026-11-26 and confirmed by
the user. The reload glyph in the backlog header forces `POST /api/next-batch`,
refreshes the window, preserves dirty local items, and shows a disabled spinning
state. Tests cover the button state, exhausted push, and upstream error.

Add a visible reload button to the text-tagger UI that forces fetching the next batch from the upstream ranker.

Requirements:
- Button somewhere obvious in the backlog/header controls, e.g. "Reload" or "Fetch next batch".
- Calls the existing `POST /api/next-batch` endpoint, then refreshes the job window/backlog.
- Shows a loading/disabled state while the request is in flight.
- Handles no-more-work and upstream errors without losing current local edits.
- Keep current polling behavior unchanged; the button is an explicit manual trigger.
- Add UI/logic/server tests for the button action, request, and refreshed window.

## 24. Tag feedback → known word banks (rough idea; discuss later)

Use human-confirmed tags fed back from text-tagger to build/extend known word banks:
- **Known hyphenated terms** from confirmed hyphenation tags, feeding
  `dehyphenise_files/known_hyphenated_words.txt`.
- **Known words written with Romanian diacritics / confirmed romanisms** from
  confirmed `romanism` tags, feeding a future known-romanism/word bank.

Rough scope and open questions to revisit:
- Which tags qualify? Only human-approved/curated tags, not rejected/skipped or
  purely informational auto tags.
- Current conflict: `drop_on_send` removes `hyphenised`,
  `hyphenated-multi-variant`, `dehyphenised-auto`, `romanism`, and
  `hyphenised-reduplication` before the ranker webhook. Decide whether to:
  - include them in the webhook,
  - add a separate feedback/export channel,
  - or have text-tagger write a bank file directly.
- Bank ownership/location: corpus `dehyphenise_files/` vs ranker-side store.
- Format: one term per line vs structured records with provenance
  (file/page/sentence/author/time/tag type).
- Case handling, deduplication, conflicts, rejection rollback.
- How banks feed back into Stage 2/3/4 on the next corpus run and/or ranker
  scoring.
- Tests and migration for existing banks.
- No implementation yet; needs a concrete design discussion with examples.

## 25. Text-tagger: prefill replacement box on tag selection

Status: implemented in text-tagger commit `10f0c89` and confirmed by the user on
2026-11-26. `tagPrefill()` in `static/logic.js` resolves identical spans by
`tag_color_config.json` priority and returns the selected slice. An explicit tag
click fills “Retype or split”, focuses the input, and places the caret at the end.
Internal caret/selection changes only clear the box; clearing the tag clears it.
Evidence: Node logic suite passes; text-tagger Python suite remains at 62 tests;
parent suite remains at 101 tests. No commit was made.

When the operator selects an existing tagged word/underline in the sentence editor,
populate the right-side suggestion/replacement text box with that word so it can
be edited immediately.

Requirements:
- Clicking a tag (or the tagged word) selects it and pre-fills the replacement
  input/textarea with the current text slice for that tag: `job.text[left:right]`.
- Clicking a tag, jumps the caret cursor to that right suggestion box text area.
- Keep the existing selection/edit behavior; only add the prefill.
- If multiple tags share the same span, use the highest-priority tag (per
  `tag_color_config.json`) for the prefill.
- Clear or update the box when selection changes or is cleared.
- Do not overwrite unsaved operator input without a clear rule; prefer updating
  only on an explicit new tag selection.
- Add UI/logic tests for selection → prefill, multi-tag priority, and selection
  clearing.

## 26. Text-tagger: basic hyphenation candidate (rough idea; discuss later)

When a hyphenated word/tag is selected, offer a basic candidate equal to the word
with all hyphens removed (e.g. `premyer-minis-tru` → `premyerministru`).

Rough behavior:
- Show the candidate in the suggestion/replacement area for the selected
  `hyphenised` tag.
- Selecting/applying it replaces the tagged word with the candidate text.
- Update tag offsets/tags accordingly (same-span tags, later tags shift).
- Preserve case and surrounding punctuation.

Open questions to revisit:
- Only for `hyphenised`, or also `hyphenated-multi-variant`/legitimate terms?
- How to handle proper hyphenated terms, reduplications, and multiple hyphens?
- Should additional candidates (known terms, observed forms) appear later?
- What tag/state remains after applying the candidate; is it removed, converted,
  or kept as informational?
- Undo/approval interactions and tests.

## 27. Text-tagger "useful metadata below" (rough idea; needs revisiting)
- After the multiple tag color have been added, it would be nice to include there a color legend of tags.
- It needs to be dynamic as to faciltiate later added tags colors.
- Design must be consistent with curent design-language.

## 28 Ranker-server, brainstorm about adding an automatic naive deromanisation procedure
1) Sometimes during reviews and submission, some deromanised and legit hyphenised words are being submitted
2) Why should user again rewrite same word again for that category if the word was previously approved?
3) Solution is to try and simply do a string match between the tagged romanianism and hyphenated words, and check against submitted correction by the user.

## 29 Ranker-server, worth to try and introduce a new tag, purely for user/operator informativity
- Let's think about adding a new kind of tag, to emphasize new words or words with high perplexity.
- Known words or words with low perplexity should be excluded from this.

## 30. Possible bugs:
- Need to check why sometime, the ranker-server, outputs training of kenlm, and user observed this when calling /predict endpoint. Need to make sure that /predict doesn't "trigger" by itself with sentence fed from /predict.
- Need to also check that when a sentence is first approved, then rejected, that it will be deleted from the approved stences cashe inside the ranker_server.

## 31 text traceability:
- Need to see how can we introduce a traceabilty for ranker_server, to be able to have the original raw_corpus metadata like: page, sentenxe index, and source file.
- This is for the purpose is to have a trace of sentences and if desired, they'd be removed or sent in bulk to other processing (for example an order standard or writing that might need correction for newer grammar).

## 32. Text-tagger: tags for low-probability and new words

Status: proposed; needs design and thresholds. Overlaps §29 (informativity tags)
and §35 (number normalization may change what is considered new).

Requested wording (verbatim):

> feature: to make the tags for low probability words and new words.

Scope to define:
- Add operator-informative tag type(s) for words with low probability/high
  perplexity and for words absent from the known-word banks.
- Follow §29: known words and low-perplexity words should be excluded.
- Decide the score source: ranker sentence score, per-word perplexity, or tagger
  metadata; keep the tagger model-agnostic where possible.
- Decide tag names, colors/priority in `tag_color_config.json`, and whether the
  tags are informational only, dropped before the webhook (`tag_rules.json`), or
  persisted in task data.
- Define behavior for overlapping tags, standalone numbers (§35), punctuation,
  case, and repeated occurrences.
- Add tests for thresholding, new-word detection, color priority, and webhook
  filtering.

## 33. Ranker-server: async sorting over all unprocessed sentences

Status: proposed; first confirm current behavior and define “that index”.

Requested wording (verbatim):

> feature: (ranker) since sorting of all sentences is now an async process, let's try and see that we sort all collection of unprocessed sentences based on that index, rather than count of new words then with perplexity for top N sentences. (not sure if this is how it works rn, but it was the old functionality).

Current-state note to verify: `background.py` already scores all undispatched
sentences and sorts by score into `_cached_scores`; `dispatch.py:get_next_batch`
uses those cached scores when present and otherwise falls back to novelty count
(`len(words - known_words)`). Confirm whether this is the behavior being
described before changing it.

Scope to define:
- Clarify whether “that index” means the async rebuild's score/index, the stable
  sentence index, or a combined rank.
- Sort the entire unprocessed collection with the chosen rank instead of novelty
  count followed by perplexity for only the top N, if that is still the current
  fallback.
- Preserve dispatch exclusions, cached score ordering, batch size, and idempotent
  `/push` behavior.
- Define whether perplexity is needed for the full collection or only candidates,
  and how it interacts with §35.
- Add tests for full-collection ordering, cache invalidation after approvals, and
  stable tie-breaking.

## 34. Text-tagger: floating first replacement candidate near the word

Status: proposed; needs UX/positioning design.

Requested wording (verbatim):

> feature: make the first candiate for replacement a flaoting window near the word, when it is clicked

Scope to define:
- On click, show the first candidate (`candidates[0]`) in a floating window
  anchored near the clicked word, in addition to the existing side panel.
- Confirm whether “when it is clicked” means the tagged word or the candidate;
  the wording suggests the window appears when the word/tag is clicked.
- Decide whether the popover shows only the first candidate or all candidates
  with the first highlighted. The request specifies the first candidate.
- Clicking the floating candidate should reuse `applySpecificCandidate(0)` /
  `replaceSegment` semantics so existing tag-offset rules still apply.
- Handle viewport edges, scrolling, zoom, mobile widths, cleared selections, and
  words with no candidates.
- Add logic/UI tests for anchor placement inputs, first-candidate content, apply
  behavior, and the no-candidate case.

## 35. Ranker-server: normalize standalone numbers for perplexity

Status: proposed; needs tokenization and affix rules.

Requested wording (verbatim):

> feature: when evaluating the perplexity of a sentence for sorting and returing result for /predict, since each number for osme reason seems something "new", let's try for evaluation, replacing sole numbers (numbers without numeral affixes) with some token, like "<|number|>" or something.

Scope to define:
- During scoring/perplexity only, replace standalone numeric tokens (numbers with
  no numeral affixes) with one fixed placeholder such as `<|number|>`.
- Preserve the original text for display, storage, approval, and webhook payloads.
- Apply the normalization consistently wherever sentence perplexity is computed
  for sorting and `/predict`; document whether known-word/new-word counting uses
  the normalized text.
- Define numeral-affix detection and edge cases: dates, decimals, percentages,
  ranges, ordinals, mixed alphanumerics, and phone/URL/email-tagged tokens.
- Add tests for normalization, original-text preservation, and score/log output.

## 36. Manual tagged corpus singleton and durable writes (implemented)

Status: implemented in parent commit `7dec9f0` on 2026-11-26; automated checks
pass, and the user confirmed the behavior on 2026-11-27. Related to §30
(approve→reject cleanup) and §31 (traceability).

Requested wording (verbatim):

> bug: (ranker server) submitting same sentence, gets appened to teh corpus, thus breaking singleton principle. That, if broken, in case of learning the corpus will create essentially copies of same sentence withing the corpus, skewing the final Machine Learning result bias. Need to make sure that within that manual tagged corpus, only a single record exists with same identifying coordinates like: page, sentence_index, source_file, relative_file (and what else). Regardless if it's either rejected or approved.

Decisions:
- Identity key is the string-normalized tuple
  `(source.file_name, source.relative_path, source.page_nr,
  source.sentence_index)`. `total_sentences` and `original` are not guards.
- Incoming records with missing, empty, or non-numeric coordinates are anomalies:
  log loudly, return HTTP 400, and do not mutate memory, disk, or training caches.
  Existing records in the file are loaded as-is and are not validated/migrated.
- Upsert removes every existing record with the same key and appends the latest
  submission. Untouched duplicate keys remain until their key is submitted.
- Latest submission wins across repeated approve/reject and approve↔reject.
- Persistence is atomic: same-directory temp file, flush + `fsync`, `os.replace`,
  parent-directory `fsync`; failures leave memory/caches untouched and return 500.
- Immediate durable mode is the default. A per-project re-entrant lock serializes
  writers. ACK is sent only after the durable write succeeds.
- Buffered development mode is opt-in via
  `RANKER_MANUAL_CORPUS_BUFFERED_MODE=true`; ACK is sent after the RAM commit and
  changes flush on a fixed cadence controlled by
  `RANKER_MANUAL_CORPUS_FLUSH_SECONDS` (default 60, positive integer). Invalid
  values fail startup loudly. The flusher writes only when
  `hasPendingChanges`; close/atexit flushes pending changes.
- After each upsert, `known_words` and `ranker._tagged_texts` are rebuilt from the
  resulting record list, keeping approve/reject transitions and duplicates
  consistent with training state.
- No text-tagger backlog buffering is added; this scope is only the ranker's
  manual corpus.

Implementation:
- `ranker_server_files/manual_corpus.py`: identity normalization, atomic write,
  cache rebuild, `ManualCorpusPeriodicFlusher`, `ManualCorpusStore`.
- `ranker_server_files/config.py`: buffered-mode and flush-interval parsing.
- `ranker_server_files/project.py`: per-project store creation and atomic legacy
  save helper.
- `ranker_server_files/handlers.py`: webhook upsert with 400/500 failures and no
  direct append/cache mutation.
- Tests cover identity validation, repeated approve/reject transitions, duplicate
  existing records, write failure, buffered ACK/tick/close/retry, env parsing, and
  the HTTP 400 no-mutation path.

## 37. Text-tagger: reject approved items and strict webhook NACK (implemented)

Status: implemented in text-tagger commit `ffebaa1` on 2026-11-26; automated checks
pass, and the user confirmed the behavior on 2026-11-27.

Requirements:
- Allow Reject for approved items; only skipped items must be reopened first.
- Treat the ranker webhook as the commit point for Approve, Reject, and Skip.
  Send the webhook first and update local status only after a 2xx response.
- A NACK (non-2xx, timeout, or transport error) leaves status and edits unchanged,
  clears the transient pending flag, and surfaces the ranker detail in the
  existing toast so the operator can retry.
- While an action is in flight, set a transient `item.submitting` flag, disable
  Approve/Reject/Skip and queue actions, and prevent duplicate submissions.
- Do not add a new notification mechanism or backlog-level buffering.

Implementation:
- `static/logic.js`: `canRejectStatus()`, `submitting: false` on queue items.
- `static/index.html`: approved items are rejectable; actions disable while
  submitting; Skip/Reject wait for 2xx before mutating item status; NACK keeps the
  previous state and reports ranker detail.
- `server.py`: `/api/skip` (Reject and Skip) sends the rejection webhook first and
  only then persists `skipped`; failure returns the upstream status plus detail and
  leaves the stored status unchanged.
- Tests cover reject-approved success, reject-approved NACK, skip NACK unchanged,
  and reject eligibility.

## 38. Ranker `/push` recovers missing project setup (implemented)

Status: implemented in parent `7dec9f0` and text-tagger `ffebaa1` on 2026-11-26;
automated checks pass, and the user confirmed the behavior on 2026-11-27.

Problem: text-tagger triggers `/setup` only once at startup. If it starts before
the ranker, setup is lost. Later `/api/next-batch` calls ranker `/push`, which
returns `No LS project ID configured` because no setup configured the project.

Decision:
- `/push` accepts an optional `{"project": ...}` body from text-tagger.
- If `ls_project_id` is absent, `/push` runs the same initialization used by
  `/setup`: resolve/store the LS project ID, set `created_at`, save config, and
  sync dispatched tasks.
- It does **not** dispatch a batch during this recovery, because the normal push
  path immediately dispatches exactly one sentence. This avoids an extra batch.
- After initialization it continues the normal push and returns the usual
  `{"result": "ok", "message": ..., "index": ..., "raw_text": ...}` shape, not the
  `/setup` response shape.
- If no project ID can be resolved, `/push` keeps returning the normal push error
  shape and does not append dispatch/cache state.
- Text-tagger `/api/next-batch` sends its `PROJECT_ID` with every `/push`.

Implementation:
- `ranker_server_files/handlers.py`: shared `_configure_project()` helper used by
  `/setup` and `/push`; `/push` no longer requires a prior `/setup`.
- `server.py` (text-tagger): `/api/next-batch` posts `{"project": PROJECT_ID}`.
- Tests cover bootstrap-then-push, missing project ID, and no reconfiguration when
  a project is already configured.
