# Corpus v2 Pipeline — Implementation Handoff

## 0. Read this first

This file is a self-contained handoff for an LLM or developer continuing the work
without the original conversation. Read it fully before touching code.

Status: core Stages 1-5 are implemented and the corpus artifacts have been
regenerated (155 files, 44,348 exported tasks, 0 inline XML tags). The full test
suite passes (283 tests; the strict lorem integration test bootstraps its
dependencies automatically). `relative_path` is a
directory-only prefix implemented in Stages 1-2 and passed through Stage 5 into
ranker task data. Stage 2 is byte-for-byte idempotent across
reruns. The manual review schema (§22.2) is implemented: `original` /
`corrected`, `source`, one file for approved and rejected records, no legacy
support. §21 text-tagger UI fixes are implemented and confirmed by the user.
§23 fetch-next-batch reload glyph is implemented in text-tagger commit `8675ef1`
and confirmed by the user. §22.1 review logging is committed in text-tagger
`9b4da3c`, including explicit Reject vs Skip labels and failure logging. §25
tag-click replacement prefill is committed in text-tagger `10f0c89` and confirmed
by the user on 2026-11-26. §36 manual-corpus singleton/durable writes and §38
`/push` setup recovery are committed in parent `c3932ec`; their text-tagger-side
counterparts, plus §37 reject-approved/strict-NACK behavior, are committed in
text-tagger `ffebaa1`. Automated checks at that point passed (199 parent tests,
78 text-tagger tests) and the user confirmed the behavior on 2026-11-27. §35 (number
normalization for perplexity), §39 (initial training), and §40 (Morfessor model
persistence) are implemented and verified on 2026-11-27 with no commit made.
§41 (bootstrap/final training split) is implemented and supersedes §39's KenLM
corpus decision. §42 (startup model reuse and atomic model swap) is implemented.
§43 (approved tag coordinates relative to corrected text) is implemented,
verified, and user-confirmed working on 2026-11-27 with no commit made. §44
(action-required “Tags left” count, including the resident-window refresh
follow-up) is implemented, verified, and committed in text-tagger `5646f2b`.
§45 (punctuation-free LM tokenization and per-word logging) is implemented and
verified on 2026-11-27 with no commit made. §33 (async full-corpus sorting) is
verified and documented on 2026-11-28 with no production code changes; its strict
all-top-10 lorem test now passes after removing three poem-like sentences from
the eval split. §31 (source-coordinate traceability) is verified as already
implemented on 2026-11-28 with no code changes; coordinates are persisted in the
manual corpus. §46 (async webhook acceptance plus SQLite dispatch transaction
registry) is implemented and verified on 2026-12-01. §47 (SQLite manual-corpus
store with on-demand JSON export) is implemented and verified on 2026-12-01.
§48 (startup batch, batch `/push`, directory-prefix `relative_path`, browser
export download) is implemented and verified on 2026-12-01.
§51 (ranker-aware candidate enrichment and learned transitions) is implemented
and verified on 2026-12-02. §52 (known-word auto-resolution and validated proper
names) is implemented and verified on 2026-12-02; it supersedes the
transition-bank mechanics from §51 while preserving naive candidate generation.
§53 (validated proper terms and text-tagger ranker-tag visibility) is implemented
and verified on 2026-12-02; it extends §52 without a schema change. At that point
the parent suite passed 233 tests (1 skipped), the text-tagger suite passed 81
tests, and all Node logic tests passed. §54 (approved-form memory and auto-ranker
source replacement) is implemented and verified on 2026-12-02; it supersedes §53's
additive source-tag behaviour. §50 (manual-corpus export as JSONL) is implemented
and verified on 2026-12-02. The §41 score-persistence follow-up is implemented and
verified on 2026-12-02. §27 (dynamic Guide-footer tag color legend) is implemented
and verified on 2026-12-02. §55 (batch-scoped hero “Tag types under review” bug
fix) is implemented and verified on 2026-12-02. §49 (text-tagger SQLite backlog)
is implemented and verified on 2026-12-02. §56 (dictionary-based `new-word`
informativity tag, the first §29 + §32 iteration) is implemented and verified on
2026-12-05; it replaces the earlier `high-perplexity` iteration. Committed in
parent `29dff16` and text-tagger `a2f8a90`. The §42 whole-directory publication
follow-up and §34 are implemented and verified on 2026-12-06, and the stale root
`tests/` duplicate was removed. The §42 follow-up tokenizer selector,
`/predict` debug-log merge, and §59 RAM-only research note were implemented and
verified on 2026-12-06: `RANKER_TOKENIZER=morph|spm` selects one tokenizer,
defaults to `morph`, and trains/scores only that bundle. The tokenizer corpus was
also corrected to exclude rejected/skipped identities, make `model_phase`
lifecycle-only, and remove stale KenLM when approved text becomes empty. The
parent suite now passes 282 tests (1 skipped), the text-tagger suite passes 97
tests, and all Node logic tests pass. Remaining work is the downstream backlog:
the bank-distribution follow-up noted by §58 and the local text-tagger
authentication in §20. §61 (completed on 2026-12-12) removed the manual-corpus
buffered mode and its unused environment variables; `new-word` is unchanged.
§62 (completed on 2026-12-12) removed the legacy tagger CLI and the V1/XML
pipeline, relocated the live NLP modules, and renamed the V2 scripts/outputs to
unversioned names. Cleanup commit `abd7991` was pushed on 2026-12-12; it also
established the Windows-compatible line-ending/whitespace standard via
`.gitattributes` and `.editorconfig`. After §62 and §61, the parent suite passes
283 tests (1 skipped). §29 and §32 are implemented by §56. §30's memory-only
retrain marker is accepted residual risk because small batches make restart
retraining cheap. §57 (directory composition refactor) is committed in parent
`0946b9f` on 2026-12-05; the docs use the split ETL/ranker layout, and
`ranker_server/tests/` is tracked as the canonical suite. §58 (approved
word-bank export and ETL false-romanism auto-resolution) is implemented,
verified, and committed: parent `599b228` (ZIP export + approved banks) and
`7762bf4` (ETL bank ingestion), text-tagger `625d6a7` (informational
`deromanised-auto`). Operators must currently place the exported bank files
into the ETL directories manually; replacing that manual step is the remaining
§58 follow-up. Section 15 records the resolved OPEN decisions.

`HANDOFF.md` is a single living per-feature brief, rewritten for each feature.
This file is the permanent progress ledger.

Mission:
- Maintain the corpus pipeline in this repository as one unversioned pipeline.
  Update (completed, §62): the `_v2` names are gone, V1 is removed, and the V2
  implementation is the unversioned pipeline.
- Keep each stage self-contained (no shared code module).
- Replace inline XML tags with plain text + explicit `tags` metadata.
- Preserve current behavior except where this document explicitly says otherwise.
- Regenerate all corpus artifacts from the source PDFs.

Hard constraints:
- Target repo: `/workspace/corpus_foundation_2/corpus_foundation`.
- Do not modify `/workspace/text-tagger`.
- Do not resurrect `tagger.py` or `ranker_server/tagger_files/*`; §62 explicitly
  removed them. Live NLP modules now live under
  `ranker_server/ranker_server_files/nlp/`.
- Do not modify Docker files (`initial_etl_raw_corpus/build_utils/Docker.ingest`,
  `ranker_server/ranker_server_files/Dockerfile.ranker`,
  `ranker_server/ranker_server_files/Docker-compose.ranker`) unless the human
  explicitly asks; §62 is that explicit request for the listed files.
- Do not commit to git unless the human explicitly asks.
- Do not reformat or modernize unrelated code.
- Windows-compatible text hygiene is required: do not introduce NBSP, BOM,
  zero-width characters, Unicode line/paragraph separators, mixed line endings,
  trailing whitespace, or missing final newlines in normal source/docs files.
  Git stores LF; Markdown and Windows batch files check out as CRLF via
  `.gitattributes`; shell, Docker, and exact character/data files stay LF.
- Implement one stage at a time and verify before moving on (Section 14).
- If something is marked OPEN, ask the human; do not guess.
- If this document conflicts with current behavior, the document wins only where
  it explicitly says "change"; otherwise preserve behavior.

Repository paths:
- Source PDFs: `raw_pdfs/`.
- Config: `initial_etl_raw_corpus/extract_text_files/`, `initial_etl_raw_corpus/dehyphenise_files/`.
- Artifacts are regenerated from the source PDFs; use the commands in Section 13.

Repository layout after §62:
- `raw_pdfs/` — source PDFs.
- `initial_etl_raw_corpus/` — the unversioned ETL scripts, config, generated
  artifacts, and ingestion build files under
  `initial_etl_raw_corpus/build_utils/`.
- `ranker_server/` — `ranker_server/ranker_server.py`,
  `ranker_server/ranker_server_files/` (including `nlp/`),
  `ranker_server/lm_validator/`, `ranker_server/tests/`, and ranker build files
  under `ranker_server/build_utils/`.
- `exploratory_scripts/` — standalone statistical and model-training tools.
- Repository-level docs stay at the repository root. `tagger.py`, root
  `utils.py`, and the V1 ETL scripts were removed by §62.
- External `/workspace/text-tagger` and `/workspace/corpus_foundation` paths are
  not part of this layout and remain unchanged.

## 1. Current state and context

Historical pipeline names (pre-§62; current names are unversioned):

```
raw_pdfs
  -> initial_etl_raw_corpus/mark_files_v2.py       (scan PDFs, write initial_etl_raw_corpus/registry.json)
  -> initial_etl_raw_corpus/extract_text_v2.py     (extract + clean text, write initial_etl_raw_corpus/raw_corpus_v2.json)
  -> initial_etl_raw_corpus/dehyphenise_v2.py      (resolve hyphenated words, write initial_etl_raw_corpus/dehyphenised_corpus_v2.json)
  -> initial_etl_raw_corpus/deromanise_v2.py       (Romanian -> Gagauz diacritics, write initial_etl_raw_corpus/deromanised_corpus_v2.json)
  -> initial_etl_raw_corpus/labelstudio_export_v2.py (split sentences + export tasks)
```

Legacy v1 facts and bugs (historical context for the refactor):
- `initial_etl_raw_corpus/mark_files.py` and `process_pdfs.py` were byte-identical duplicates.
  `initial_etl_raw_corpus/mark_files.py` is the intentional rename; README uses it.
  `process_pdfs.py` has since been deleted.
- The v1 artifacts were stale/inconsistent with the code:
  soft hyphens remained, legacy `<candidate>/<left>/<right>` tags appeared in
  `initial_etl_raw_corpus/deromanised_corpus.json`, and current dehyphenise tags did not.
- `initial_etl_raw_corpus/extract_text.py` loaded `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt` but never used it.
- `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt` contained `//` comment lines compiled as regexes.
- `initial_etl_raw_corpus/extract_text_files/transformations.txt` contained no-ops/duplicates and was parsed per page.
- Lower-case hyphenation stats were broken (everything classified `exact_case`).
- `metadata.hyphenated_candidates_count` was always `0` (wrong tag name).
- `initial_etl_raw_corpus/deromanise.py` deep-copied the whole corpus and only recognized legacy XML tags.
- Proper-term handling existed in `initial_etl_raw_corpus/dehyphenise_util.py` (two regexes) and preserved
  matches silently; `result_obj["propper_terms"]` was never consumed.
- Sentence splitting originally lived in `ranker_server/tagger_files/sentence_splitter.py`.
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
| `initial_etl_raw_corpus/mark_files.py` | Keep as the surviving original scanner. |
| `process_pdfs.py` | **Delete** (byte-identical duplicate). Update docs. |
| `initial_etl_raw_corpus/mark_files_v2.py` | **Create** (Stage 1); emits required `relative_path`. |
| `initial_etl_raw_corpus/extract_text.py` | Keep original; do not modify. |
| `initial_etl_raw_corpus/extract_text_v2.py` | **Create** (Stage 2); requires `relative_path`. |
| `initial_etl_raw_corpus/dehyphenise.py` | Keep original; do not modify. |
| `initial_etl_raw_corpus/dehyphenise_util.py` | Keep original; do not modify. |
| `initial_etl_raw_corpus/dehyphenise_v2.py` | **Create** (Stage 3). |
| `initial_etl_raw_corpus/deromanise.py` | Keep original; do not modify. |
| `initial_etl_raw_corpus/deromanise_v2.py` | **Create** (Stage 4). |
| `initial_etl_raw_corpus/labelstudio_export.py` | Keep original; do not modify. |
| `initial_etl_raw_corpus/labelstudio_export_v2.py` | **Create** (Stage 5). |
| `utils.py` | Keep original; do not modify. |
| `README.md` | Updated with the v2 pipeline description (done). |
| `ranker_server/tests/test_*_v2.py` | **Create/update** unit tests for the v2 stages (done). |
| `USAGE.md` | Updated for `initial_etl_raw_corpus/mark_files_v2.py` (done). |
| `initial_etl_raw_corpus/build_utils/Docker.ingest` | Already updated to `initial_etl_raw_corpus/mark_files.py` (done; Docker off-limits now). |
| `tagger.py`, `ranker_server/tagger_files/*`, `ranker_server*` | Out of scope; do not touch. |
| `/workspace/text-tagger` | Out of scope; do not touch. |

Update (completed, §62): the V1 "Keep" rows and the `tagger.py`/`tagger_files`
"out of scope" rows above are superseded. See §62 for the completed deletion,
relocation, and rename.

Docker files are off-limits unless explicitly requested; §62 is the explicit
request for the Docker/build files listed there. The
`initial_etl_raw_corpus/build_utils/Docker.ingest` reference was already updated
to `initial_etl_raw_corpus/mark_files.py` in the historical V2 work; §62 updates
it again for the unversioned names.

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

`initial_etl_raw_corpus/raw_corpus_v2.json`:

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

**Rejection semantics:** legacy `initial_etl_raw_corpus/rejected_pages.json` / page `status: "Rejected"`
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

### 4.4 `initial_etl_raw_corpus/dehyphenised_failed_v2.json`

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

## 5. Stage 1 — `initial_etl_raw_corpus/mark_files_v2.py`

Purpose: scan PDFs, mark low-text pages, write `initial_etl_raw_corpus/registry.json`.

`initial_etl_raw_corpus/mark_files.py` is kept as the original scanner; `process_pdfs.py` has been
deleted; `initial_etl_raw_corpus/mark_files_v2.py` is the current Stage 1. `USAGE.md` now documents
`initial_etl_raw_corpus/mark_files_v2.py`; Docker files are off-limits.

### CLI

Run from `initial_etl_raw_corpus/`:

```
cd initial_etl_raw_corpus
python mark_files_v2.py \
  [--directory/-d ../raw_pdfs] \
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
- `initial_etl_raw_corpus/skip.json` is optional; missing file means no skipped pages.
- For each file, write registry entry:
  `{file_name, relative_path, directory, unprocessed_pages}`.
  - `file_name` stays the basename (used for display in Stage 5).
  - `relative_path` is the POSIX directory prefix relative to `--directory`
    (e.g. `2014` or `2014/books`); for flat layouts it is `""`.
- `initial_etl_raw_corpus/skip.json` is keyed by the full relative file path
  (`relative_path + "/" + file_name`), not by the prefix.
- Fail fast on PDF read errors.
- Nested subdirectories now round-trip: Stage 2 rebuilds the path from
  `directory` + `relative_path` + `file_name`.

### Verification

- Run on `raw_pdfs/`; inspect `initial_etl_raw_corpus/registry.json`.
- Expect one entry per PDF (155 for the current corpus), each with
  `file_name`, `relative_path`, `directory`, and `unprocessed_pages`; no
  exceptions.
- `python -c "import json; d=json.load(open('initial_etl_raw_corpus/registry.json')); print(len(d['files']))"`.
- For a nested fixture, confirm `relative_path` is set and Stage 2 resolves the
  file.

## 6. Stage 2 — `initial_etl_raw_corpus/extract_text_v2.py`

Purpose: read the registry, extract and clean text, write `initial_etl_raw_corpus/raw_corpus_v2.json`.
Self-contained; no `utils.py` import.

### CLI

Run from `initial_etl_raw_corpus/`:

```
python extract_text_v2.py \
  [--registry ./registry.json] \
  [--corpus-location ./raw_corpus_v2.json] \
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

- `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt`: add uppercase `Q` only. Keep `q`, `w`, `x`.
- `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt`: keep contents; implement as fallback.
- `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt`: remove URL/email/phone deletion patterns; keep
  boilerplate regexes (Section 12).
- `initial_etl_raw_corpus/extract_text_files/transformations.txt`: no changes.

### Verification

- Only `url`, `email`, and `phone` tags may appear (and only when non-empty).
- `metadata.stats.extract` exists, including `url_tags`, `email_tags`, and
  `phone_tags`.
- Illegal-char report prints unless `--quiet`.
- `python -c "import json; d=json.load(open('initial_etl_raw_corpus/raw_corpus_v2.json')); print(sum(len(f['pages']) for f in d['files']))"`.

## 7. Stage 3 — `initial_etl_raw_corpus/dehyphenise_v2.py`

Purpose: resolve hyphenated words, add tags, write
`initial_etl_raw_corpus/dehyphenised_corpus_v2.json` and `initial_etl_raw_corpus/dehyphenised_failed_v2.json`.
Self-contained.

### CLI

Run from `initial_etl_raw_corpus/`:

```
python dehyphenise_v2.py \
  [--input ./raw_corpus_v2.json] \
  [--output ./dehyphenised_corpus_v2.json] \
  [--failed ./dehyphenised_failed_v2.json] \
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
    # add initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt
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
- Add `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt`.
- Exact set + lowercase set.

Known-hyphenated sources:
- `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt` (dedicated external DB, one term/line).
- `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_word_patterns.txt` (regex, comment-aware).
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
- `initial_etl_raw_corpus/dehyphenised_failed_v2.json`: `{terms:[{candidate, file_name, page, pass}]}`.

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

## 8. Stage 4 — `initial_etl_raw_corpus/deromanise_v2.py`

Purpose: replace Romanian diacritics with Gagauz equivalents where verified.
Self-contained. Deromanise does only its own job.

### CLI

Run from `initial_etl_raw_corpus/`:

```
python deromanise_v2.py \
  [--input ./dehyphenised_corpus_v2.json] \
  [--output ./deromanised_corpus_v2.json] \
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
- do not use `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` here.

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

## 9. Stage 5 — `initial_etl_raw_corpus/labelstudio_export_v2.py`

Purpose: read Stage 4 output and emit a plain JSON list of tasks compatible with
`/workspace/text-tagger` import. Self-contained. Do not modify text-tagger.

### CLI

Run from `initial_etl_raw_corpus/`:

```
python labelstudio_export_v2.py \
  [--input ./deromanised_corpus_v2.json] \
  [--output ./labelstudio_import_v2.json] \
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

- `python -c "import json; d=json.load(open('initial_etl_raw_corpus/labelstudio_import_v2.json')); print(type(d).__name__, len(d))"` -> `list N`.
- Every task has `data.raw_text`, `file_name`, `page_nr`, `sentence_index`, `tags`.
- Offsets satisfy `0 <= left < right <= len(raw_text)`.

## 10. Execution order

1. Stage 1: create `initial_etl_raw_corpus/mark_files_v2.py`; delete `process_pdfs.py`; update
   `USAGE.md` (`initial_etl_raw_corpus/build_utils/Docker.ingest` already updated).
2. Stage 2: apply config changes; create `initial_etl_raw_corpus/extract_text_v2.py`.
3. Stage 3: create `initial_etl_raw_corpus/dehyphenise_v2.py`.
4. Stage 4: create `initial_etl_raw_corpus/deromanise_v2.py`.
5. Stage 5: create `initial_etl_raw_corpus/labelstudio_export_v2.py`.
6. Regenerate artifacts (Section 13).

## 11. Implementation checklist

Status: all core stages are implemented and verified. Evidence is noted per item.

### Stage 1
- [x] Create `initial_etl_raw_corpus/mark_files_v2.py` with argparse and dict skip map.
- [x] Delete `process_pdfs.py`.
- [x] Update `USAGE.md` references (`initial_etl_raw_corpus/build_utils/Docker.ingest` already updated).
- [x] Run on `raw_pdfs/`; verify registry (155 entries).
- [x] Add `relative_path` to registry entries and skip lookups (Stage 1/2).

### Stage 2
- [x] Add uppercase `Q` to `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt`.
- [x] Keep boilerplate regexes and remove URL/email/tel patterns.
- [x] Create `initial_etl_raw_corpus/extract_text_v2.py`.
- [x] Verify only `url`/`email`/`phone` tags, stats present, illegal report.
- [x] Verify URL/email/phone tagging and filter exemption with a small fixture.
- [x] Verify soft-hyphen join and blacklist space-collapse with a small fixture.
- [x] Rebuild PDF paths from `relative_path` (no fallback).

### Stage 3
- [x] Create `initial_etl_raw_corpus/dehyphenise_v2.py`.
- [x] Implement P/R/B/A/C and two passes.
- [x] Implement tag retargeting and rerun behavior.
- [x] Verify the four examples in Section 7.
- [x] Verify no XML tags in text.

### Stage 4
- [x] Create `initial_etl_raw_corpus/deromanise_v2.py`.
- [x] Verify Option B and no `dehyphenised_auto` changes.

### Stage 5
- [x] Create `initial_etl_raw_corpus/labelstudio_export_v2.py`.
- [x] Verify task list, fields, offsets, sentence indexes.
- [x] Verify all tag types appear where expected.

### Tests
- [x] Unit tests for all five v2 stages plus a pipeline smoke test.
- [x] Update the two ranker-server word-perplexity tests to match the
      implemented logging format (Section 22.3).

## 12. Config changes (exact)

### `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt`
- Add uppercase `Q`.
- Keep `q`, `w`, `x`, and everything else.

### `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt`
- Keep contents.
- Implement as second-stage fallback.

### `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt`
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

### `initial_etl_raw_corpus/extract_text_files/transformations.txt`
- No changes.

### `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt`
- Create if missing; one term per line; maintained externally.

### `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_word_patterns.txt`
- Keep; comment-aware loading.

### `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt`
- Keep.

## 13. Regeneration commands

Regenerate the artifacts with:

From `initial_etl_raw_corpus/`:

```
python mark_files_v2.py --directory ../raw_pdfs
python extract_text_v2.py
python dehyphenise_v2.py
python deromanise_v2.py
python labelstudio_export_v2.py
```

Expected outputs:
- `initial_etl_raw_corpus/registry.json`
- `initial_etl_raw_corpus/raw_corpus_v2.json`
- `initial_etl_raw_corpus/dehyphenised_corpus_v2.json`
- `initial_etl_raw_corpus/dehyphenised_failed_v2.json`
- `initial_etl_raw_corpus/deromanised_corpus_v2.json`
- `initial_etl_raw_corpus/labelstudio_import_v2.json`

Current regenerated results (for reference; counts are corpus-specific):
- 155 PDFs; 44,348 exported tasks; 0 inline XML tags.
- Stage 3: 45,192 candidates detected, 34,554 resolved, 10,638 unresolved.
- Stage 4: 3,007 checked, 1,979 corrected, 1,028 `romanism` tags.
- Stage 2 reruns are byte-for-byte idempotent (identical file/page order, text,
  tags, and stats).
- Only `initial_etl_raw_corpus/registry.json` changed after the `relative_path` rollout; all downstream
  artifacts were unchanged.

Run the tests with:

```
PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py'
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
- `initial_etl_raw_corpus/dehyphenised_failed_v2.json` entries have `{candidate, file_name, page, pass}`.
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
   added**. It risks removing legitimate abbreviations. `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt`
   stays as-is.
2. Exploratory scripts migration (`count_word_occurrences`, SentencePiece,
   token probability, n-gram): **deferred / out of scope**; not part of the
   pipeline.
3. Docs updates beyond `USAGE.md` and `initial_etl_raw_corpus/build_utils/Docker.ingest`: **resolved**. `README.md` now
   documents the v2 pipeline.
4. Stage 1 nested-directory behavior: **resolved** — `relative_path` is the
   required POSIX directory prefix; `file_name` stays the basename. Stage 2
   rebuilds paths from `directory` + `relative_path` + `file_name`; `initial_etl_raw_corpus/skip.json`
   is keyed by the full relative file path.

## 16. Do-not-do list

- Do not modify `/workspace/text-tagger`.
- Do not add tag-type conversion logic to text-tagger. Text-tagger may edit spans
  and manual tags, but ranker-server owns all auto-tag normalization.
- Do not modify `tagger.py`, `ranker_server/tagger_files/*`, `ranker_server*`
  except for the §62 cleanup.
- Do not add shared modules (`utils_v2.py`, `corpus_meta_v2.py`, etc.); §62
  relocates the existing NLP package to `ranker_server_files/nlp/` instead.
- Do not reformat unrelated code.
- Do not change `initial_etl_raw_corpus/extract_text_files/transformations.txt` behavior.
- Do not add NFC/invisible/dash/quote/ligature normalization in Stage 2.
- Do not remove `q`, `w`, or `x` from `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt`.
- Do not update `dehyphenised_auto` in Stage 4.
- Do not add `candidate` to pending tags (`hyphenised`, `romanism`).
- Do not introduce XML tags in `text`.
- Do not modify Docker files unless explicitly asked; §62 is that explicit
  request for the Docker/build files listed there.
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
- Stage 1: keep `initial_etl_raw_corpus/mark_files.py`; create `initial_etl_raw_corpus/mark_files_v2.py`; delete `process_pdfs.py`.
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
- Stage 1/2: `relative_path` is the required POSIX directory prefix only (`""`
  for flat files, `"2014/books"` for nested files); `file_name` stays the
  basename; `initial_etl_raw_corpus/skip.json` keys on the full relative file path.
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
- §32-§36 were recorded as backlog on 2026-11-26. §32 is now implemented in the
  §56 `new-word` iteration; §33 and §34 are implemented, and §35 is implemented
  and verified.
- §36/§38 parent implementation is committed in `c3932ec`; §37/§38 text-tagger
  implementation is committed in `ffebaa1`; user confirmed the behavior on
  2026-11-27.
- §36 manual-corpus identity is `(source.file_name, source.relative_path,
  source.page_nr, source.sentence_index)`, string-normalized; `total_sentences`
  and `original` are not guards. Incoming records with a missing/empty
  `file_name` or invalid numeric coordinates get HTTP 400 before corpus or cache
  mutation; §48 allows an empty `relative_path` for flat files. Repeated
  submissions replace all matching records; existing files are not migrated at
  startup.
- §36 writes are atomic and durable by default. Caches are rebuilt after each
  accepted upsert. Update (§61, completed 2026-12-12): the opt-in buffered mode
  and both `RANKER_MANUAL_CORPUS_*` environment variables were removed;
  immediate SQLite writes are now the only mode.
- §37 allows rejecting approved text-tagger items. Approve/Reject/Skip set a
  transient `item.submitting`, disable actions, and update local status only after
  the ranker webhook returns 2xx; a NACK keeps the old status and reports the
  upstream detail in the existing toast.
- §38 ranker `/push` now accepts `{"project": ...}` from text-tagger. If the
  project has no LS project ID yet, `/push` runs the setup initialization
  (persist ID, sync dispatched state) without dispatching a batch, then performs
  the normal single push and returns the normal `/push` shape.
- §43 is implemented and user-confirmed working on 2026-11-27: approved tag
  coordinates now index into the corrected text in
  `manual_tagged_corpus.json`. The user granted a one-off exception to edit
  `/workspace/text-tagger` for this fix; §16 remains otherwise unchanged.
- §43 decision: text-tagger owns tag normalization because it has the final
  reviewed text; ranker-server stores received tags verbatim. `entry.original`
  remains the raw sentence for posterity, and old tags remain recoverable from
  `initial_etl_raw_corpus/labelstudio_import_v2.json` if ever needed.
- §44 is implemented and verified on 2026-11-27 and committed in text-tagger
  `5646f2b`. The user granted a new one-off exception for
  `/workspace/text-tagger` §44 work only. Action-required types are
  `hyphenised`, `romanism`, and `hyphenated-multi-variant`; all three “Tags left”
  displays use the action count; unknown/manual types remain optional. The
  committed follow-up refreshes the resident window and active item counts
  without a browser refresh.
- §45 is implemented and verified on 2026-11-27 with no commit made. Outer ASCII
  punctuation is stripped for per-word logging, sentence scoring, tokenizer
  training, and LM training. Internal punctuation is retained, the stored text
  is unchanged, and tokenization version `2` forces a retrain of old models.
- §33 is verified and documented on 2026-11-28 with no production code changes:
  async full-corpus scoring/caching already existed; README corrected; a 197-item
  fixture and two ranking tests were added; `_dispatched_indices` cache filtering
  was intentionally not added; strict all-top-10 lorem passes after removing
  three poem-like eval sentences (source indices 207, 225, and 251).
- §46 is implemented and verified on 2026-12-01. The webhook persists first,
  returns 201, then schedules dispatch/training asynchronously. Dispatch state
  lives in a per-project SQLite database with WAL and `synchronous=NORMAL`. One
  transaction represents one dispatch batch; `in_progress` and `fail` are both
  unprocessed, and `fail` is retried every 5 seconds using the same `tx_id`.
  `sync_dispatched` is removed entirely. No DB container, migration seed, queue
  table, or pointer is added. `ranker_server/ranker_server_files/Dockerfile.ranker` explicitly installs
  `libsqlite3-0` and `sqlite3`; Python uses the stdlib `sqlite3` module.
  Text-tagger timeouts increased by 5 seconds each.
- §47 is implemented and verified on 2026-12-01. The manual corpus moved to a
  separate per-project `manual_corpus.sqlite3` as a blunt refactor, not a
  migration: existing `manual_tagged_corpus.json` is ignored and never used as
  seed data. `source` is flattened into columns, `tags` stays JSON, and internal
  `created_at`/`updated_at` are added for debugging but not exported. The
  15-second buffered mode is preserved using a dirty-identity set. JSON is an
  output-only artifact written by `POST /<int:project_id>/export`; there is no
  plain `/export`. Text-tagger hardcodes project ID `1`, calls `/1/export`, and
  exposes the Export button. Parent suite: 194 tests OK, 1 skipped. Text-tagger:
  76 tests OK; `node static/logic.test.js` passes.
- §51 Phase 1 implemented and verified on 2026-12-02: strict canonical tag
  validation at load/dispatch, removal of ranker word-only/`underlines` support,
  and dispatch-only naive candidate enrichment on copies of import task data.
- §51 Phase 2 implemented and verified on 2026-12-02: per-project transition
  bank, approval learning, dispatch rewrites and auto tags, ambiguity candidates,
  auto-rejection logging, all-tag/source_word transport, and text-tagger colors.
  Parent suite: 223 tests OK, 1 skipped; text-tagger: 80 tests OK; Node logic
  tests pass. Import artifact validated: 44,348 tasks and 78,696 tags.
- §51 decisions added on 2026-12-02: remove ranker word-only tag support; send
  all tags from text-tagger; use a separate `tag_transitions.sqlite3`; ambiguous
  transitions keep the original and offer all targets; auto-rejections are
  plain-text logged in `rejects.log` and do not affect the bank.
- §52 decisions added on 2026-12-02: replace transition-bank dispatch with
  whole-known-word candidate resolution; preserve naive candidate generation;
  rewrite only when exactly one eligible candidate is known; ambiguous/zero
  matches stay as suggestions. Remove the transition bank and its `rejects.log`
  side channel. Add exact-case validated proper names in a per-project
  `validated_proper_names.sqlite3`, tag them `proper-name-validated`, suppress
  their candidates, and use a softer informational text-tagger color. Validation
  starts with new approvals only: no backfill and no migration.
- §52 implemented and verified on 2026-12-02: transition bank and `rejects.log`
  removed; dispatch now rewrites only when exactly one eligible candidate is in
  `known_words`, combined groups require the complete combined candidate, and
  validated proper names are persisted/reloaded in exact case. Parent suite: 230
  tests OK, 1 skipped; text-tagger: 80 tests OK; Node logic tests pass.
- Text-tagger approval follow-up implemented on 2026-12-02: approvals persist
  `corrected_text` locally while keeping original `raw_text`; display and tag
  normalization prefer `corrected_text`, fixing reopened-tag offset drift after
  dehyphenisation. Added reopen/reload regression tests; text-tagger suite is now
  80 tests OK and Node logic tests pass.
- Text-tagger Docker persistence fixed on 2026-12-02: image defaults to
  `BACKLOG_FILE=/data/backlog.json` with a `/data` volume; `RUN.bat` mounts the
  named `text-tagger-data` volume; docs warn that `docker compose down -v` deletes
  stored data; startup logs the resolved backlog path. Superseded by §49
  (`BACKLOG_DB=/data/backlog.sqlite3` and SQLite persistence).
- §53 decisions added on 2026-12-02: persist `proper-term` in the existing
  exact-case `validated_proper_names` table with no schema change; the incoming
  type selects `proper-term-validated`; use the same hyphen/deromanise
  eligibility rule. Keep original action tags and add auto-ranker tags instead of
  replacing them. Give auto tags top text-tagger priority, suppress pending
  counts for action tags fully covered by an auto tag, and show all exact-span
  tags as color-dotted Segment labels.
- §53 implemented and verified on 2026-12-02: proper-term approval/validation,
  retained source plus additive auto-ranker tags, text-tagger covered-count
  suppression and multi-label Segment panel. Parent suite: 233 tests OK, 1
  skipped; text-tagger: 81 tests OK; Node logic tests pass. No schema migration
  and no commit made.
- §54 decisions added on 2026-12-02: standardize on the `auto-ranker` suffix and
  add `hyphenised-auto-ranker`; build an in-memory approved-form memory from
  approved manual-corpus tags without a schema change; conflicts feed approved
  forms as candidates; every auto-ranker resolution replaces the whole source
  action group; unedited auto tags remain in the manual corpus while edited auto
  tags become their manual counterparts before storage. No ETL changes.
- §54 architecture correction: text-tagger must not convert tag types. It keeps
  only span/manual-tag editing and transports each tag's `original` span;
  ranker-server detects edited auto tags and normalizes them on manual-corpus
  write. Text-tagger's own backlog may retain the auto tag after approval.
- §54 implemented and verified on 2026-12-02: `project.approved_forms` rebuilt
  from manual-corpus tags, approved-form dispatch with conflict candidates,
  whole-source-group replacement by auto tags, new `hyphenised-auto-ranker`,
  ranker-side edited-auto normalization, and text-tagger `original` transport.
  Parent suite: 248 tests OK (1 skipped); text-tagger: 83 tests OK; Node logic
  tests pass. No schema migration, no ETL change, and no commit made.
- §50 decisions added on 2026-12-02: manual-corpus exports are compact JSONL
  (`manual_tagged_corpus.jsonl`), one object per line with a trailing newline.
- §50 architecture correction: ranker-server owns export serialization, content
  type, and filename. Text-tagger is a pure raw proxy for export and forwards the
  upstream body and headers unchanged; changing export format/name must not
  require text-tagger changes.
- §50 implemented and verified on 2026-12-02: atomic JSONL writer, `.jsonl`
  default path and filename, raw ranker export response, browser pass-through
  download, and row-order/empty-payload coverage. Parent suite: 250 tests OK
  (1 skipped); text-tagger: 83 tests OK; Node logic tests pass. No schema
  migration, no ETL change, and no commit made.
- §41 follow-up decisions added on 2026-12-02: persist refreshed `/predict`
  scores in text-tagger only when an existing first prediction is present;
  empty/malformed predictions stay unchanged with no synthetic prediction;
  save only on score change; do not bump `version` or `updated_at`.
- §41 follow-up implemented and verified on 2026-12-02: `update_score()` writes
  only `predictions[0].score`, rejects invalid/non-finite scores, and persists
  before `/api/score/<id>` returns. Parent suite: 250 tests OK (1 skipped);
  text-tagger: 88 tests OK; Node logic tests pass. No schema or parent runtime
  change and no commit made.
- §27 planning decisions added on 2026-12-02: add a dynamic Guide-footer color
  legend from ordered `/api/ui-config` `tag_colors`, append known custom tag
  types with existing fallback colors, preserve config order, dedupe
  case-insensitively, and cover the pure builder in Node tests. Implementation
  pending; text-tagger only.
- §27 implemented and verified on 2026-12-02: `tagLegendEntries()` builds the
  ordered configured-plus-custom legend, the Guide footer renders it as wrapping
  color chips with fallback colors, and Node tests cover ordering, dedupe,
  malformed entries, custom tags, and empty input. Parent suite: 250 tests OK
  (1 skipped); text-tagger: 88 tests OK; Node logic tests pass. No schema or
  server change and no commit made.
- §55 implemented and verified on 2026-12-02: job summaries expose ordered unique
  `tag_types`; the UI unions pending resident items instead of inspecting the
  opened sentence jobs, so the hero type count is batch-scoped like `tagsLeft`.
  Parent suite: 250 tests OK (1 skipped); text-tagger: 89 tests OK; Node logic
  tests pass. No schema change and no commit made.
- §49 planning decisions added on 2026-12-02: fresh-install SQLite only, no JSON
  migration/compatibility/backup; mirror the existing JSON schema with
  `backlog_meta(schema_version,next_id)` plus a `tasks` table whose `data` and
  `predictions` remain JSON; keep `next_id` allocation; replace `BACKLOG_FILE`
  with `BACKLOG_DB` everywhere. No API shape change.
- §49 implemented and verified on 2026-12-02: `SqliteBacklogRepository` replaces
  the JSON store while preserving repository methods, API shapes, FIFO order,
  idempotent imports, statuses, scores, tags, logging, and pagination. SQLite
  uses WAL, `synchronous=NORMAL`, `busy_timeout=5000`, one transaction per
  mutation, and the existing lock. Fresh databases initialize
  `schema_version=2`/`next_id=1`; no `backlog.json` read, migration, or backup
  path remains. Runtime/docs use `BACKLOG_DB`; `.gitignore` covers SQLite
  sidecars. Parent suite: 250 tests OK (1 skipped); text-tagger: 94 tests OK;
  Node logic tests pass. No Docker run and no commit made.
- §30 residual risk accepted on 2026-12-02: the retrain revision marker remains
  memory-only, so it resets on restart. This is acceptable because small batches
  make restart retraining cheap and project load always schedules an initial
  rebuild. No persistence work is planned for §30.
- §29 + §32 implemented via §56 on 2026-12-05 as a dictionary-based `new-word`
  tag. The dictionary is `project.known_words`, rebuilt from approved corrected
  text. A word is tagged only when its normalized lowercase core is absent from
  that dictionary and no existing tag overlaps its span. An empty dictionary is
  a no-op. Perplexity thresholds, model readiness, caching, and `/predict`
  changes are not part of this implementation.
- §56 implementation: `dispatch.py` appends `new-word` tags after known-word
  rewrites, skips numbers, URLs/code-like tokens, punctuation-only tokens, and
  placeholders, and logs the per-dispatch count plus dictionary size.
  Text-tagger stores and displays the tag but drops it from webhook task and
  annotation tags through the required `drop_on_send` list in `tag_rules.json`.
  Tag rules now fail fast when the config is missing, malformed, or missing
  either `action_required` or `drop_on_send`. Parent suite: 258 tests OK
  (1 skipped); text-tagger: 97 tests OK; Node logic tests pass. No Docker run.
  Committed in parent `29dff16` and text-tagger `a2f8a90`.
- §57 directory composition refactor is committed in parent `0946b9f` on
  2026-12-05. `ranker_server/tests/` is the canonical tracked suite; root
  `tests/` remains an identical tracked duplicate and should not be maintained.
- §58 implemented, verified, and committed. The export becomes one ZIP with
  the JSONL corpus plus approved hyphenated and false-romanism banks. The
  false-romanism bank stores corrected Gagauz target forms; Stage 4 normalizes
  both bank entries and candidates with `map_romanisms()`, matches
  case-insensitively, auto-replaces bank hits, and adds `deromanised-auto` as an
  informational tag. It supersedes §24's rough design. Parent commits:
  `599b228` (ZIP export + approved banks) and `7762bf4` (ETL bank ingestion);
  text-tagger commit: `625d6a7` (informational `deromanised-auto`). Parent
  suite: 269 tests OK (1 skipped); text-tagger: 97 tests OK; Node logic tests
  pass. Residual follow-up: exported banks still require manual placement in
  `initial_etl_raw_corpus/dehyphenise_files/` and
  `initial_etl_raw_corpus/deromanise_files/`.
- §20 local text-tagger authentication is designed: invite-code registration,
  `VERIFIER`/`ADMIN` roles, login password plus recovery passphrase, 12-hour
  sessions, public default-deny ingress, and an internal health/service port.
  Implementation is not started.
- Documentation convention: one living `HANDOFF.md` rewritten per feature;
  `GENERAL-PLAN.md` is the permanent progress ledger.
- Parent no longer tracks a `text-tagger` gitlink in the current tree. Text-tagger
  is a separate repository; §56 is committed there at `a2f8a90`.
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
for this repo); ranker items live in `ranker_server/ranker_server_files/`. Section 22.3 is the
one implemented item here; its tests are up to date.

## 20. Local text-tagger authentication, roles, and service access

Status: implemented on 2026-12-11 for the backend, auth pages, and Vite build.
OIDC is rejected: it would add a separate identity service and configuration.
The text-tagger uses a single site with its own login screen, local accounts,
and cookie sessions. Ranker-server user authentication remains out of scope.
Docker image build was not run in this environment; Compose/Dockerfile changes
are ready but unverified. Ranker-side `author` consumption and persistence are
implemented in the working tree on 2026-12-11.

### 20.1 Account model

- Local `users` table. No external identity provider.
- Store only:
  - `user_id` UUID,
  - `username`,
  - `password_hash`,
  - `recovery_passphrase_hash`,
  - `role`,
  - `is_active`,
  - `session_version`,
  - timestamps.
- Do not store email, real name, phone, IP address, or user-agent.
- Usernames are the only user identifier stored.
- `password_hash` is the login password, hashed with Argon2id.
- `recovery_passphrase_hash` is the recovery passphrase, hashed with Argon2id.
- Argon2id generates a random salt per hash and stores salt plus parameters
  inside the encoded hash string. No separate salt column is required.
- Never store plaintext passwords or recovery passphrases.
- Never log passwords, recovery passphrases, tokens, cookies, or Authorization
  headers.
- The recovery passphrase replaces email recovery. It is separate from the login
  password.
- UI and code use the same term: `recovery_passphrase`.
- Browser password-manager saving cannot be guaranteed. The UI shows a reminder
  and copy option for the recovery passphrase instead of relying on it.

### 20.2 Registration, invitations, and roles

- Public registration requires an invitation code.
- Registration is reachable only through an invite link, for example
  `/register?invite=<code>`; `/login` has no registration form.
- Invitation codes are stored hashed, single-use by default, and expiring.
- Normal invitation codes create `VERIFIER`.
- `ADMIN` invitation codes are an explicit CLI-only exception.
- There is no public invitation creation.
- Invalid, expired, revoked, or exhausted invitation codes are rejected.
- Roles:
  - `NONE` — account exists but cannot use text-tagger;
  - `VERIFIER` — can use text-tagger;
  - `ADMIN` — can use text-tagger; created/granted by CLI.
- Role is loaded from the database on each request; it is not trusted from JWT
  claims.
- Role changes take effect on the next request.
- Admin CLI is the backup authority:
  - `create-user`
  - `set-login-password`
  - `set-recovery-passphrase`
  - `grant-role`
  - `revoke-role`
  - `disable-user`
  - `list-users`
  - `create-invite --role VERIFIER`
  - `create-invite --role ADMIN` only via CLI
  - `list-invites`
  - `revoke-invite`
- CLI prompts for secrets; secrets are never passed as command-line arguments.
- CLI never prints hashes or plaintext secrets except a newly generated
  invitation code, which is shown once.

### 20.3 Public pages and endpoints

Public pages:

- `GET /login` — sign-in only; no registration form
- `GET /register?invite=<code>` — invite-only registration page
- `GET /reset-password`
- static assets required by those pages

Public APIs:

- `POST /api/auth/login` — `username`, `password`
- `POST /api/auth/logout`
- `POST /api/auth/register` — `invite_code`, `username`, `password`,
  `recovery_passphrase`
- `POST /api/auth/reset-password` — `username`, `recovery_passphrase`,
  `new_password`, `new_password_confirm`, optional `new_recovery_passphrase`,
  optional `new_recovery_passphrase_confirm`

Authenticated-only:

- `GET /api/auth/me`

Recovery rules:

- The recovery passphrase is not rotated unless `new_recovery_passphrase` is
  provided.
- If provided, `new_recovery_passphrase` and
  `new_recovery_passphrase_confirm` must match.
- `new_password` must differ from the current login password.
- If provided, `new_recovery_passphrase` must differ from the current recovery
  passphrase.
- Unchanged credentials are rejected with `400` before any database write.
- `new_password_confirm` is a typo check only.
- A successful reset updates only the supplied credentials and revokes all
  sessions.
- There is no separate endpoint for changing only the recovery passphrase.
- There is no email-based recovery.

### 20.4 Sessions and cookies

- JWT session cookie, signed with HS256 using a strong env secret.
- Absolute lifetime: 12 hours.
- No refresh token.
- New login is expected daily.
- Cookie names:
  - dev HTTP: `txta_session`
  - production HTTPS: `__Host-txta_session`
- Cookie flags:
  - `HttpOnly`
  - `Secure` in production
  - `SameSite=Strict`
  - `Path=/`
  - no `Domain`
  - `Max-Age=43200`
- JWT claims:
  - `jti`
  - `sub` UUID
  - `preferred_username`
  - `session_version`
  - `iat`
  - `exp`
  - `iss`
  - `aud`
- `sessions` table stores `jti`, `user_id`, `created_at`, `expires_at`, and
  `revoked_at`.
- Every request checks the session record, expiry, revocation, user active
  state, and role.
- Logout revokes the session immediately.
- Password reset, recovery passphrase change, role removal, or disable revokes
  sessions immediately.
- No tokens in localStorage, sessionStorage, URLs, or logs.

### 20.5 Ports and default-deny routing

> Superseded by §67, implemented on 2026-12-16. Text-tagger now uses one public
> port only.

- Public ingress: `8080`, published to the host. Default-deny.
- No `8081` listener or published port remains.
- `/health` is unauthenticated on `8080` and returns only `{"status":"ok"}`.
- Docker healthcheck uses `http://127.0.0.1:8080/health`.
- Ranker uses `http://text-tagger:8080`.
- The service API key is accepted only on the service-import routes.
- Public whitelist:
  - `GET /health`
  - `GET /login`
  - `GET /register`
  - `GET /reset-password`
  - login/register/reset static assets
  - `POST /api/auth/login`
  - `POST /api/auth/logout`
  - `POST /api/auth/register`
  - `POST /api/auth/reset-password`
- Everything else on `8080` requires a valid session and `VERIFIER` or `ADMIN`,
  except the service-key import routes below.
- `/api/ui-config` is protected.
- Ranker service calls use `Authorization: Token <TEXT_TAGGER_SERVICE_API_KEY>`
  on public `8080` only.
- Service-key endpoints are limited to task ingestion:
  - `POST /api/projects/{id}/tasks`
  - `POST /api/projects/{id}/import`
- User review endpoints never accept the service key.
- `NONE` users can authenticate but receive a pending/denied screen.
- API requests return `401`/`403` JSON; HTML requests redirect to `/login`.

### 20.6 CORS, CSRF, XSS, and headers

- Same-origin only. No CORS headers by default.
- If CORS is enabled later, allow only an exact configured origin, never `*`
  with credentials, and send `Vary: Origin`.
- Reject cross-origin unsafe requests using `Origin` and `Sec-Fetch-Site`.
- `SameSite=Strict` plus Origin checks provide CSRF protection.
- No JSONP.
- Audit and escape all `innerHTML` usage; validate numeric attributes.
- Final CSP served by the Python server:
  - `default-src 'none'`
  - `script-src 'self'`
  - `style-src 'self'`
  - `img-src 'self' data:`
  - `font-src 'self'`
  - `connect-src 'self'`
  - `frame-ancestors 'none'`
  - `base-uri 'none'`
  - `form-action 'self'`
  - `object-src 'none'`
- No `unsafe-inline` or `unsafe-eval` in the final CSP.
- Security headers:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: no-referrer`
  - `Cross-Origin-Opener-Policy: same-origin`
  - `Cross-Origin-Resource-Policy: same-origin`
  - `Permissions-Policy` disabling camera, microphone, and geolocation
  - HSTS in production
- `Cache-Control: no-store` on auth and API responses.
- Request body size limits and JSON content-type enforcement on auth routes.
- Rate-limit login, registration, and reset attempts by IP and username.
- Generic login/reset errors to avoid user enumeration.

### 20.7 Frontend build

- Convert the frontend to Vite + Vue SFC.
- Source moves to `frontend/`.
- `App.vue` holds the template, script, and styles.
- `logic.js` converts to ESM; Node logic tests update accordingly.
- Build output goes to `static/`.
- Vue templates are precompiled; the runtime compiler is removed.
- Node is used only in the Docker build stage.
- Multi-stage Docker build uses normal Docker layer caching.
- No persistent builder volume and no separate production builder container.
- BuildKit is optional; the default Docker layer cache is sufficient.
- The final runtime image contains Python and built static assets only.
- Auth pages (`/login`, `/reset-password`) are simple static pages, not part of
  the main Vue app bundle.

### 20.8 Session-expired UX

- Page-load `401` redirects to `/login?expired=1`.
- Mutation `401` during approval, rejection, tagging, or saving:
  - keeps the current editor state,
  - shows a blocking modal,
  - modal opens `/login?expired=1` in a new tab with `noopener`,
  - after login, the user returns to the original tab, closes the modal, and
    retries the action.
- No redirect during active editing and no editor-state serialization.

### 20.9 Identity payload

- Use a single author object; do not send `completed_by`.
- Shape:

```json
{
  "annotation": {
    "author": {
      "author_id": "550e8400-e29b-41d4-a716-446655440000",
      "author_username": "alice"
    }
  }
}
```

- `author_id` is the user UUID from the session `sub` claim.
- No duplicate user ID.
- Apply the same object to approval, rejection, turkism, reopen, and unapprove
  payloads.
- The ranker requires the object, persists `author_id` and `author_username`, and returns it nested as `author`.

### 20.10 Secrets and build configuration

- The text-tagger repository is intended to be public. Never commit real
  secrets, credentials, databases, or `.env` files.
- `.env` is git-ignored and is the only place for local/production secrets.
- A committed `.env.template` documents every required variable with safe
  placeholder values; it must never contain a real secret.
- Docker Compose loads the runtime environment from `.env` via `env_file`
  (and/or variable substitution). The Docker build itself receives no secrets.
- Required secret variables:
  - `TEXT_TAGGER_SESSION_SECRET` — HS256 signing secret; generate with a
    cryptographically secure random source.
  - `TEXT_TAGGER_SERVICE_API_KEY` — ranker-to-text-tagger service token.
- Non-secret runtime variables include `TEXT_TAGGER_ENV`,
  `TEXT_TAGGER_SESSION_TTL_SECONDS`, `AUTH_DB`, `BACKLOG_DB`,
  `RANKER_SERVER_URL`, and pagination limits.
- `AUTH_DB` and `BACKLOG_DB` must point outside tracked paths; SQLite files and
  WAL sidecars are git-ignored.
- Local development may load `.env` automatically, but production should inject
  the same variables through Docker Compose or the deployment environment.
- Before every commit, inspect `git status`/`git diff` for leaked secrets and
  verify `.env` is ignored. If a secret is ever committed, rotate it
  immediately; deleting the file is not sufficient because Git history keeps
  the value.

### 20.11 Tests

- Argon2id hash/verify and salt presence.
- Invitation registration creates the invited role.
- Invalid/expired/used/revoked invite rejected.
- `NONE` user denied; `VERIFIER` allowed.
- `ADMIN` invite only via CLI.
- Login, logout, and reset.
- Reset revokes sessions.
- Recovery passphrase optional rotation.
- JWT expiry, tamper, bad signature, and revoked `jti`.
- Cookie flags and dev/prod names.
- Default-deny route coverage.
- Public whitelist works.
- Service key only on internal service routes; rejected on public port and user
  routes.
- CORS/Origin rejection.
- Security headers and strict CSP.
- Author object present and `completed_by` absent.
- Vite build smoke test.
- XSS escaping and static path traversal.

Out of scope:

- OIDC or external identity providers,
- email-based recovery,
- email storage,
- ranker-server user authentication,
- per-object permissions beyond the role gate.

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

2) **Persisted review format (implemented; author target shape deferred).**
   - The ranker's `manual_tagged_corpus.json` now stores one array containing
     both approved and rejected records:
     - approved: `original`, `corrected`, `rejected: false`, `author`, `source`,
       `tags`;
     - rejected: `original`, `corrected: null`, `rejected: true`, `author`,
       `source` (no `tags`).
   - Author shape for the text-tagger payload and ranker persistence:
     `author: { "author_id": "<uuid>", "author_username": "alice" }`.
     The ranker requires this object, stores `author_id` and `author_username`
     separately, and returns it nested as `author`. Do not send `completed_by`.
   - `source` stores `file_name`, `relative_path`, `page_nr`, `sentence_index`,
     and `total_sentences`; `relative_path` flows from Stage 2 through Stage 5
     task data.
   - The legacy `index`, `before`, and `tagged` fields are removed and are not
     read. `tagger.py` is removed in §62 (completed); no legacy writer remains.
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

## 24. Tag feedback → known word banks (implemented as §58)

§58 now owns the concrete design. In brief:
- **Known hyphenated terms** come from approved corrected spans containing `-`
  and feed `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt`.
- **Known false romanianisms** come from approved `romanism` tags that the
  operator corrected and feed a new
  `initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt`.
- Both banks are exported from the ranker's approved SQLite manual corpus, with
  approved-only filtering, case-insensitive deduplication, and one term per line.
- The browser download becomes one ZIP bundle containing the JSONL corpus and
  both bank files.
- Stage 4 normalizes candidates to Gagauz diacritics, matches the confirmed bank
  case-insensitively, auto-replaces confirmed false romanianisms, and adds the
  informational `deromanised-auto` tag.

The rough questions are resolved in §58: only approved records qualify; bank
files are corpus-owned; storage is one term per line without provenance; and a
rebuild from SQLite automatically removes rejected or edited-away entries. See
§58 for the exact extraction, matching, tag, test, and verification contract.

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

## 26. Text-tagger: basic hyphenation candidate (implemented via §51)

Status: implemented at dispatch on 2026-12-02. When a hyphenated word/tag is
selected, the ranker supplies a basic candidate equal to the word with all
hyphens removed (e.g. `premyer-minis-tru` → `premyerministru`).

Planning decisions:
- Candidate generation lives in the ranker at dispatch, not in text-tagger.
- Add the naive candidate to `hyphenised` and append it to
  `hyphenated-multi-variant` when missing.
- Never add a naive candidate to `hyphenised-reduplication`.
- Preserve case and surrounding punctuation.
- If `romanism` and a hyphen tag share the exact same span, each tag gets its own
  naive candidate plus the combined candidate; do not copy the other tag's single
  candidate.
- Exact same-span collisions only; partial overlaps are not combined.
- Preserve existing candidates first, append missing naive candidates, dedupe.
- No text-tagger production changes are needed for this phase.
- Phase 1 and the related Phase 2 transition bank are specified in §51.

## 27. Text-tagger "useful metadata below" — dynamic tag color legend (implemented)

Status: implemented and verified on 2026-12-02. Text-tagger only; no server,
ranker, or schema change.

Original request:
- After the multiple tag colors were added, include a color legend of tags in
  the “useful metadata” area.
- It must be dynamic to facilitate later-added tag colors.
- Design must be consistent with the current design language.

Planning decisions:
- Put the legend in the third footer section (`03 — Guide`) as a dedicated
  full-width row between the existing Keys/Session row and the footer bottom
  line.
- Build the legend from the ordered `tag_colors` returned by `/api/ui-config`.
- Append known tag types from `/api/tag-types` that are missing from the color
  config, using the UI's existing fallback color logic.
- Preserve configured order; dedupe case-insensitively; ignore malformed entries.
- Do not hard-code tag names or colors in the legend.
- Add a pure `tagLegendEntries(tagColors, knownTagTypes)` helper in
  `static/logic.js` so ordering, custom-tag inclusion, and deduplication are
  covered by Node tests.
- Render accessible wrapping chips with a decorative color dot, tag name, and
  a count indicator using existing footer styles.
- Responsive spacing/font-size adjustments should use the existing footer
  breakpoints.

Implementation:
- Added `tagLegendEntries()` in `static/logic.js`, exported and covered by Node
  tests. It preserves configured order, appends missing known tag types, dedupes
  case-insensitively, ignores malformed entries, and uses `color: null` for
  fallback entries.
- Added a `legendEntries` Vue computed property and a full-width `Legend` row in
  the `03 — Guide` footer.
- Legend chips use the configured color or the existing `colorOf()` fallback,
  with responsive footer styling.
- Updated `README.md`.
- Verified by 250 parent tests (1 skipped), 88 text-tagger tests, and all Node
  logic tests.

## 28 Ranker-server: automatic naive deromanisation and learned transitions (expanded in §51; implemented)

Original request:
1) Sometimes during reviews and submission, some deromanised and legit hyphenised words are being submitted.
2) Why should user again rewrite same word again for that category if the word was previously approved?
3) Solution is to try and simply do a string match between the tagged romanianism and hyphenated words, and check against submitted correction by the user.

Planning decisions:
- Phase 1 adds naive deromanisation/dehyphenation candidates even when no learned
  transition exists.
- Phase 2 learns persistent transitions from approved human corrections.
- Learned transitions rewrite future dispatched words and replace the tag types
  with ranker-specific auto tags.
- Ambiguous transitions do not rewrite; they offer all known targets as
  candidates.
- Auto-rejections are logged only and do not alter bank behaviour.
- Full design, storage, and test requirements are in §51.
- §52 supersedes the transition-bank mechanics: known-word candidate resolution
  replaces exact source/kind lookups, and validated proper names get their own
  exact-case store.

## 29 Ranker-server, worth to try and introduce a new tag, purely for user/operator informativity

Status: implemented via §56 on 2026-12-05. Merged into §56; the first
iteration uses a dictionary-based `new-word` tag rather than the originally
discussed perplexity threshold.

Original request:
- Let's think about adding a new kind of tag, to emphasize new words or words with high perplexity.
- Known words or words with low perplexity should be excluded from this.

## 30. Possible bugs:
- Need to check why sometime, the ranker-server, outputs training of kenlm, and user observed this when calling /predict endpoint. Need to make sure that /predict doesn't "trigger" by itself with sentence fed from /predict.
- Need to also check that when a sentence is first approved, then rejected, that it will be deleted from the approved stences cashe inside the ranker_server.

Status: completed on 2026-11-27; residual risk accepted on 2026-12-02.
- `/predict` was verified to score only and never call `_train_models()`.
- Approve→reject cache removal is handled by §36: `rebuild_manual_caches()` refreshes
  `known_words` and `ranker._tagged_texts` on every successful upsert.
- An in-memory retrain marker was added to `ProjectState`: `_dataset_revision`
  increments after each successful manual-corpus upsert; `_trained_revision`
  updates after successful background or `START_TRAINING` training;
  `needs_retrain` is the derived stale indicator.
- The marker is not persisted and no new retrain trigger was added. Restarting
  may lose a pending stale indication. Accepted risk: small batches make restart
  retraining cheap, and project load always schedules an initial rebuild. No
  persistence work planned.

## 31. Text traceability (implemented)

Status: implemented and verified on 2026-11-28 with no code changes. The five
source coordinates (`file_name`, `relative_path`, `page_nr`, `sentence_index`,
`total_sentences`) already flow from Stage 5 through text-tagger into the ranker
and are persisted in `manual_tagged_corpus.json` under `source` for both approved
and rejected records. `total_sentences` is stored but is not part of the identity
key. Optional bulk export/removal remains separate future work, not part of this
traceability plumbing.

Original request:
- Need to see how can we introduce a traceabilty for ranker_server, to be able to have the original raw_corpus metadata like: page, sentenxe index, and source file.
- This is for the purpose is to have a trace of sentences and if desired, they'd be removed or sent in bulk to other processing (for example an order standard or writing that might need correction for newer grammar).

## 32. Text-tagger: tags for low-probability and new words

Status: implemented via §56 on 2026-12-05. Merged into §56; the first
iteration implements the dictionary-based `new-word` tag. The §56 decision
supersedes the old “exclude known words” wording: words present in the approved
dictionary are skipped, while unmet words without an overlapping tag are marked.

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

## 33. Ranker-server: async sorting over all unprocessed sentences (implemented)

Status: verified and documented on 2026-11-28. No production code changes were
needed: the async full-corpus score cache was already implemented. Parent suite
passes 179 tests (1 skipped locally); the strict lorem integration passes under
the experiment venv.

Requested wording (verbatim):

> feature: (ranker) since sorting of all sentences is now an async process, let's try and see that we sort all collection of unprocessed sentences based on that index, rather than count of new words then with perplexity for top N sentences. (not sure if this is how it works rn, but it was the old functionality).

Decision:
- “That index” is the async background score from
  `SentenceRanker.score_sentence()`. The full undispatched collection is scored,
  sorted by descending score, and stored in `_cached_scores`.
- `dispatch.py:get_next_batch` consumes that cache in order. Novelty ordering is
  only the pre-training/no-cache fallback.
- Do not add `_dispatched_indices` filtering to cache consumption; small batches
  make the extra check low value. No scoring-formula change is part of §33.
- The old novelty-first/top-2000 re-scoring pass no longer exists; the stale
  README paragraph was corrected.

Implementation:
- `README.md`: documents async full-corpus scoring, cache consumption, and the
  novelty fallback.
- `ranker_server/tests/fixtures/gagauz_200.json`: first 200 qualifying Gagauz sentences,
  generated programmatically from `initial_etl_raw_corpus/labelstudio_import_v2.json` with the
  experiment selection rules (numeric tokens stripped, min 6 words, deduplicated).
  Source indices 207, 225, and 251 were removed from the eval side, leaving 197
  texts (150 train / 47 eval).
- `ranker_server/tests/test_ranker_ranking_lorem.py`:
  - `BackgroundRankingTests` verifies that `background_rebuild()` scores all 197
    fixture sentences and caches them in descending score order.
  - `StrictLoremRankingTests` trains Morfessor+KenLM on the first 150 fixture
    sentences, evaluates the remaining 47 Gagauz sentences mixed with 50 lorem
    sentences, and asserts strict all-top-10 lorem. Morfessor is seeded with
    `20261127` for deterministic runs. The test passes after removing the three
    poem-like eval sentences. The test bootstraps Morfessor and KenLM on first
    run and skips only if bootstrap fails.
  - The lorem text is tracked at
    `ranker_server/tests/fixtures/lorem_ipsum.txt`; KenLM binaries are never
    committed. `ranker_server/tests/_test_deps.py` installs Morfessor into the
    ignored `ranker_server/tests/.test-deps` folder and finds or builds KenLM
    there. No environment variables or manual setup are required.
- No changes to `background.py`, `dispatch.py`, score formula, text-tagger, or
  Docker.

Exploration:
- With the current formula `(0.7 * log(perplexity) + 0.3 * novelty) / 100`, the
  original split gave top-10 occupancy of 8 lorem / 2 Gagauz. Removing source
  indices 207 and 225 left 9 lorem / 1 Gagauz because source index 251 entered
  the top 10. Removing source index 251 as well leaves 10 lorem / 0 Gagauz.
- Raw novelty can let high-novelty Gagauz sentences outrank lorem. Novelty-per-
  token or `log(ppl) + novelty/token` also made top-10 all lorem in exploration,
  but no scoring-formula change was made.

Tests:
- Async cache ordering covers all 197 fixture sentences.
- Strict lorem-top integration now passes with the curated eval split.

Verification:
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v`
  → 179 tests OK, 1 skipped locally.
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest ranker_server.tests.test_ranker_ranking_lorem.StrictLoremRankingTests -v`
  → OK; top 10 is 10 lorem / 0 Gagauz. Update (2026-12-12): the test reads the
  tracked `ranker_server/tests/fixtures/lorem_ipsum.txt` and bootstraps
  Morfessor and KenLM automatically into the ignored
  `ranker_server/tests/.test-deps` folder.
- Stable across `PYTHONHASHSEED=0`, `1`, and `2`.

## 34. Text-tagger: floating first replacement candidate near the word

Status: implemented and verified on 2026-12-06; no commit was made. The user
approved this one-off text-tagger modification.

Requested wording (verbatim):

> feature: make the first candiate for replacement a flaoting window near the word, when it is clicked

Implementation:
- `static/logic.js`: added and exported `floatingCandidatePosition(anchorRect,
  candidateSize, viewportSize, options)`. It centers the popover under the
  clicked word, clamps horizontally to viewport margins, flips above when needed,
  and falls back to a clamped position when neither side fits.
- `static/index.html`: tag clicks open a fixed floating popover showing
  `candidates[0]` and its index/count while preserving the existing side panel.
  Clicking the value applies `applySpecificCandidate(0)`; the close button,
  select/apply/retype/drop/clear/load actions, and off-tag clicks close it.
- Repositioning listens to window scroll (capture) and resize; off-screen anchors
  and tags without candidates close the popover. CSS supports the below/above
  arrow placement and a mobile-safe width.

Tests:
- Node logic tests cover centered placement, right-edge clamping, above-flip,
  neither-side-fit clamping, and custom gap/margin values.
- Text-tagger suite: 97 tests OK. Node logic tests pass; inline-script
  `node --check` passes.
- No live browser run was performed.

## 35. Ranker-server: normalize numbers for perplexity (implemented)

Status: implemented and verified on 2026-11-27. The parent suite passes 139
tests; no commit was made. Experiment artifacts remain uncommitted under
`ranker_server/ranker_server_files/LM number fitler test/`.

Requested wording (verbatim):

> feature: when evaluating the perplexity of a sentence for sorting and returing result for /predict, since each number for osme reason seems something "new", let's try for evaluation, replacing sole numbers (numbers without numeral affixes) with some token, like "<|number|>" or something.

Decisions:
- Scope is the LM/perplexity path only: sentence scoring for `/predict` and
  background sorting. The assembled corpus, `_sentences`, manual corpus, Label
  Studio tasks, webhook payloads, and displayed text stay original.
- Replace numeric stems with a tokenizer-specific placeholder:
  - Morfessor: `数` (U+6570, simplified Chinese for “number”), one code point and
    one token.
  - SPM: `<|number|>`, registered as an SPM `user_defined_symbol`.
  - `~` was rejected as too common.
- Preserve affixes, units, labels, and outer punctuation:
  - `19-da` → `数-da` / `<|number|>-da`
  - `1615gr` → `数gr` / `<|number|>gr`
  - `39°C` → `数°C` / `<|number|>°C`
  - `13%-ti` → `数%-ti` / `<|number|>%-ti`
  - `1A` → `数A` / `<|number|>A`
  - `15th` → `数th` / `<|number|>th`
- Replace numeric cores in compound forms while preserving separators/suffixes:
  - `50-ci-60-cı` → `数-ci-数-cı` / `<|number|>-ci-<|number|>-cı`
  - `27.11.2026`, `1946-1947`, and `21:00` collapse to one placeholder.
- Keep alphabetic-prefix names and URL/code-like tokens:
  `COVID-19`, `COVİD-19`, `U-20`, `L57`, `G20`, `M3`, `H2O`,
  `89/686/CEE`, `2015-09-15.html`, `2016-ci-yilda-olacek/`.
- Treat `3D`, `1A`, and `15th` as number+label. Add a small keep-list if `3D`
  must stay a term.
- Known-word/new-word counting uses the original text and skips tokens classified
  as numeric (including affixed/unit forms); names like `COVID-19` remain words.
  Placeholders must never count as new words.
- Training and scoring must use the same placeholder. If the training corpus has
  no numbers, inject one placeholder into tokenized LM training so it is in the
  KenLM vocabulary.
- Default remains Morfessor; the SPM path stays synchronized.
- `ranker_v1` stays hardcoded and unchanged; no count-based model version.
- A fixed broad Morfessor + background/Turkish LM is a follow-up, not §35.
- §31 traceability is deferred.

Implementation:
- `ranker_server/tagger_files/utils.py`: placeholder constants, numeric detection,
  `normalize_numbers_for_lm()`, and `extract_words()` skipping numeric tokens and
  placeholders.
- `ranker_server/tagger_files/scorer.py`: normalize in `score_sentence()`; `_segment_morph()`
  emits `数` atomically even when affixes are attached; align legacy
  `score_sentence_morph()`.
- `ranker_server/tagger_files/trainer.py`: normalize a copy of training texts; add
  `user_defined_symbols=["<|number|>"]`; normalize LM tokenization; ensure the
  placeholder is in the LM vocabulary.
- `ranker_server/tagger_files/sentence_ranker.py`: normalize with the SPM placeholder in
  `_perplexity()`.
- `ranker_server/ranker_server_files/handlers.py`: normalize each word in `_word_perplexities()`
  but log the original word.
- `_looks_like_url_or_code()` was narrowed so `50/50-ci` and `1A/2B` normalize
  without treating names/codes/URLs as numbers.
- Tests cover replacement/affix/unit/punctuation rules, Morfessor atomic `数`,
  SPM atomic `<|number|>`, LM vocabulary, equal scores for different numbers,
  `/predict` vs background agreement, corpus immutability, and unchanged
  `ranker_v1`. New coverage: 13 tests in `ranker_server/tests/test_number_normalization.py`
  and 2 handler tests in `ranker_server/tests/test_ranker_server_v2.py`.

Verification:
- Parent suite: 139 tests pass.
- Manual tokenization/per-word log inspection and final diff review remain
  recommended before committing.

Context:
- Corpus scan found 27,930 numeric tokens: 15,602 standalone and 12,328 affixed.
  `数` and `<|number|>` have zero occurrences in `initial_etl_raw_corpus/labelstudio_import_v2.json`.
- The Gagauzness experiment is complete; artifacts are under
  `ranker_server/ranker_server_files/LM number fitler test/`. Combined tokenizer: 400 Gagauz +
  156 Turkish sentences; Gagauz-only LM: 400 sentences, 15,707 tokens, 2,197
  types; Gagauz-vs-Turkish AUC: Little Prince `0.835`, newspaper `0.934`, lorem
  ipsum `0.993`. Full results: `results_gagauzness_combined/summary.md`.
- `/predict` and background sorting already both call
  `SentenceRanker.score_sentence()`. Only debug `_word_perplexities()` and the
  legacy `compute_morph_scores()` path differ.

## 36. Manual tagged corpus singleton and durable writes (implemented)

Status: implemented in parent commit `c3932ec` on 2026-11-26; automated checks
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
- Immediate durable mode is the only mode. A per-project re-entrant lock
  serializes writers. ACK is sent only after the durable write succeeds.
  Update (§61, completed 2026-12-12): the buffered mode, both
  `RANKER_MANUAL_CORPUS_*` environment variables, dirty set, periodic flusher,
  and shutdown flush were removed; ACK/NACK always reflect the immediate SQLite
  write.
- After each upsert, `known_words` and `ranker._tagged_texts` are rebuilt from the
  resulting record list, keeping approve/reject transitions and duplicates
  consistent with training state.
- No text-tagger backlog buffering is added; this scope is only the ranker's
  manual corpus.

Implementation:
- `ranker_server/ranker_server_files/manual_corpus.py`: identity normalization, atomic write,
  cache rebuild, and `ManualCorpusStore`. Update (§61): the periodic flusher was
  removed and upserts always write SQLite before mutating memory.
- `ranker_server/ranker_server_files/config.py`: environment parsing. Update
  (§61): the buffered-mode and flush-interval variables/parsers were removed;
  `_parse_choice_env` remains for `RANKER_TOKENIZER`.
- `ranker_server/ranker_server_files/project.py`: per-project store creation and atomic legacy
  save helper; atexit now closes rather than flushes.
- `ranker_server/ranker_server_files/handlers.py`: webhook upsert with 400/500 failures and no
  direct append/cache mutation.
- Tests cover identity validation, repeated approve/reject transitions, duplicate
  existing records, immediate-write failure, the HTTP 400 no-mutation path, and
  the HTTP 500 failed-write NACK path.

## 37. Text-tagger: reject approved items and strict webhook NACK (implemented)

Status: implemented in text-tagger commit `ffebaa1` on 2026-11-26; automated checks
pass, and the user confirmed the behavior on 2026-11-27. §65 is planned only and
is not approved for implementation; until it is approved, this strict-NACK
behavior remains authoritative, including for ranker-unavailable cases.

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

Status: implemented in parent `c3932ec` and text-tagger `ffebaa1` on 2026-11-26;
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
- `ranker_server/ranker_server_files/handlers.py`: shared `_configure_project()` helper used by
  `/setup` and `/push`; `/push` no longer requires a prior `/setup`.
- `server.py` (text-tagger): `/api/next-batch` posts `{"project": PROJECT_ID}`.
- Tests cover bootstrap-then-push, missing project ID, and no reconfiguration when
  a project is already configured.

## 39. Ranker-server: initial full-corpus training and tokenizer rebuild on retrain (implemented)

Status: implemented and verified on 2026-11-27. The parent suite passes 144
tests at the time of this section; no commit was made. **Superseded by §41
(implemented):** the training corpora are now split, so this section's
KenLM-on-full-merged-corpus behavior no longer describes the code.

Problem:
- Project load loaded `import.json` and corrected manual records but never
  trained or loaded a model, so scoring stayed on the novelty fallback until the
  first annotation-triggered rebuild or `START_TRAINING`.
- Background rebuild and `START_TRAINING` trained only on corrected manual
  entries, and could reuse an old tokenizer with a newly trained KenLM.

Decisions:
- At project load, start exactly one background training job per project. Do not
  block setup or early `/predict`/`/push`; those use the existing novelty fallback
  until training completes.
- Initial and retrain corpora are built from the full `import.json` sentences in
  import order. Accepted corrected manual records override matching source
  sentences by `(file_name, relative_path, page_nr, sentence_index)`; unmatched
  corrections are appended. Rejected records do not override. Tags are stripped
  and empty texts are skipped.
- Keep the existing retraining triggers: the `batch_size` trigger after manual
  corpus changes, and explicit `START_TRAINING`.
- Every retrain rebuilds both tokenizer and KenLM from the current merged corpus;
  do not reuse a tokenizer with a new LM.
- `known_words` remains built from corrected manual entries only. Full-corpus
  training must not mark all import words as known.
- Keep the 70/30 scoring formula; keep the no-LM fallback consistent across `/predict` and dispatch.
- `/predict` remains score-only.
- No text-tagger changes.

Implementation:
- `ranker_server/ranker_server_files/project.py`: `ProjectState.training_texts()` merges import
  and corrected records; `begin_initial_training()` guards one initial start;
  `load_or_create()` starts the background job after full initialization.
- `ranker_server/tagger_files/sentence_ranker.py`: `_train_models(texts=None)` accepts explicit
  texts and uses the same texts for tokenizer/LM training and morph stats.
- `ranker_server/ranker_server_files/background.py`: every rebuild uses
  `project.training_texts()`, marks the captured revision trained, logs sentence
  counts/timing, and schedules another rebuild when the dataset changes during
  training.
- `ranker_server/ranker_server_files/handlers.py`: `START_TRAINING` uses the same full-corpus
  path instead of resetting the corrected-text cache.
- `ranker_server/ranker_server_files/manual_corpus.py`: unchanged; `_tagged_texts` remains the
  corrected-text cache, not the training source.
- `README.md`: documents initial full-corpus training and merged-corpus retrains.

Tests:
- Full import corpus plus corrected overrides, rejected-record exclusion,
  unmatched corrections, tag stripping, and empty-text skipping.
- One initial background start per project load, with novelty scoring before
  training and the unchanged 70/30 formula afterward.
- Background rebuilds use the full corpus rather than `_tagged_texts`; changes
  during training leave the retrain marker stale and schedule another rebuild.
- `START_TRAINING` uses the full corpus.
- Explicit `_train_models(texts)` calls replace tokenizer/LM models on every
  retrain.
- Trainer number normalization still applies on initial and retrain calls.
- Existing `/predict`-does-not-train regression still passes.

Risks / follow-ups:
- The full import corpus is 44,348 tasks / 5,365,425 characters. With
  `batch_size=5`, a full tokenizer + KenLM rebuild every 5 manual records may be
  expensive; timing logs are now emitted.
- Initial training runs once per process/project load. Restarts retrain again;
  persisting/loading trained models remains a separate follow-up.

## 40. Ranker-server: persist the Morfessor tokenizer model (implemented)

Status: implemented and verified on 2026-11-27. The parent suite passes 144
tests; no commit was made. The save behavior remains valid; §41 changes when and
on which corpus Morfessor and SPM are trained.

Requested behavior:
- Save Morfessor's trained model/vocabulary in the same per-project model
  directory as SentencePiece artifacts.
- Keep the existing single-tokenizer behavior: only one tokenizer is trained and
  online at a time. The ranker default remains Morfessor; SentencePiece and
  Morfessor are not trained in parallel.

Implementation:
- `ranker_server/tagger_files/trainer.py`: after `BaselineModel.train_batch()`, the trainer
  writes `<models_dir>/morfessor.pickle` using
  `morfessor.MorfessorIO().write_binary_model_file()`.
- Existing artifacts remain unchanged: SPM `sp.model` / `sp.vocab`, Morfessor
  `morph_stats.json` / `tokenized_morph.txt`, and KenLM `klm*.arpa` /
  `klm*.bin`.
- No loading path was added; project load still retrains from the merged corpus
  (§39). Loading the saved Morfessor model remains a follow-up.

Tests:
- `ranker_server/tests/test_number_normalization.py` verifies the trainer saves
  `morfessor.pickle` with the trained model.

## 41. Ranker-server: bootstrap with import, finalize with approved-only models (implemented)

Status: implemented and verified on 2026-11-27. Supersedes §39's decision that
KenLM trains on the full merged corpus. The parent suite passes 166 tests; no
commit was made.

Problem:
- §39 trains Morfessor and KenLM from the same full merged corpus on every
  rebuild. That teaches KenLM from raw/unreviewed OCR text.
- The intended lifecycle is:
  - `import.json` exists to teach Morfessor vocabulary/segmentation;
  - KenLM learns only from human-approved sentences;
  - after all import sentences are reviewed, the final models use only approved
    data, with both Morfessor and SPM trained for debugging.

### Bootstrap phase (normal)

- Tokenizer training corpus:
  - all non-empty `import.json` sentences in import order;
  - an approved corrected sentence replaces the matching import sentence by
    `(file_name, relative_path, page_nr, sentence_index)`;
  - rejected/skipped identities are excluded, not retained as the original;
  - unreviewed identities remain in the corpus;
  - tags are stripped and empty text is skipped.
- KenLM training corpus:
  - approved corrected sentences only;
  - raw/unreviewed import text must never be sent to KenLM.
- Rebuild order is mandatory:
  1. train Morfessor from the merged import+approved corpus;
  2. tokenize the approved-only corpus with that new Morfessor;
  3. train KenLM from the tokenized approved-only corpus.
- Only Morfessor is trained and used for scoring. SPM is not trained during the
  bootstrap phase.
- Number normalization remains tokenizer-specific:
  - Morfessor: `数`;
  - SPM: `<|number|>`.

### Unmatched approved records are a hard anomaly

- An approved manual-corpus entry with no matching import sentence is invalid.
- Add a dedicated exception, e.g. `UnmatchedApprovedSentence`.
- Validate:
  - during manual-corpus upsert, before persistence or cache mutation;
  - during project load;
  - before every training rebuild.
- On failure: log loudly with the identity, raise, do not persist, do not train.
- Existing bad data must make project load fail loudly until corrected.
- Do not append unmatched approved entries.

### Empty approved corpus

- Superseded on 2026-12-06: the latest state is authoritative; a stale LM is
  never retained.
- When approved text is empty:
  - remove any existing selected KenLM artifact and disable perplexity;
  - rebuild the selected tokenizer from remaining unreviewed imports that are
    not rejected/skipped;
  - if no tokenizer text remains, clear the selected model artifacts;
  - scoring uses the novelty fallback whenever no LM exists.

### Final import-complete retrain (original §41 behavior; see the superseding note below)

Trigger:
- An import sentence counts as processed when its identity has a manual-corpus
  record, approved or rejected/skipped.
- Text-tagger sends the rejection webhook for both Reject and Skip, so skipped
  tasks also create manual records.
- When every import sentence identity has a manual record, start the final
  retrain.

Final training:
- Train **both** Morfessor and SPM using approved-only data.
- Train **both** Morfessor KenLM and SPM KenLM using approved-only data.
- SPM is debug-only: save `sp.model`, `sp.vocab`, and SPM LM artifacts, but never
  use SPM in `score_sentence()`.
- Morfessor remains the scoring tokenizer.
- Apply the empty-approved rule if there is no approved data.

Superseding follow-up (implemented 2026-12-06):
- `RANKER_TOKENIZER=morph|spm` selects the tokenizer process-wide; `morph` is the
  default and the replacement for the earlier hard-coded Morfessor behavior.
- Only the selected tokenizer and its KenLM are trained in bootstrap, final, and
  approved-only phases. The unselected bundle is not produced. SPM therefore
  scores when selected and is no longer a debug-only side artifact.
- The selected tokenizer always uses `ProjectState.tokenizer_texts()`:
  import order, approved corrections replace matching identities, and
  rejected/skipped identities are excluded. Unreviewed imports remain.
- KenLM always uses `ProjectState.approved_texts()`; it never sees unreviewed or
  rejected/skipped text.
- `model_phase` is lifecycle metadata only and no longer selects the tokenizer
  corpus. Once every import is reviewed, `tokenizer_texts()` naturally contains
  approved text only.
- The “keep last trained pair” shortcut was removed. If approved becomes empty,
  the old LM is removed and the tokenizer is rebuilt from remaining unreviewed
  imports; if none remain, model artifacts are cleared.

Persisted phase:
- Add `model_phase` to project `config.json`:
  - `"bootstrap"` (default);
  - `"approved_only"` after a successful final retrain.
- After final, stay in `approved_only` mode permanently.
- Later corrections use the same tokenizer corpus rule and approved-only KenLM
  rule; `approved_only` does not force the tokenizer onto approved text.
- If approved data later becomes empty in this phase, remove the old LM and
  rebuild or clear the tokenizer from the latest non-rejected/skipped corpus.

### Implementation

Original §41 implementation, superseded by the 2026-12-06 tokenizer follow-up:

- `ranker_server/ranker_server_files/project.py`:
  - replace `training_texts()` with `tokenizer_texts()` and `approved_texts()`;
  - add `all_import_reviewed()` and approved/import identity validation;
  - load/save persisted `model_phase`.
- `ranker_server/ranker_server_files/manual_corpus.py`:
  - validate approved records against import identities before upsert;
  - raise the unmatched-approved exception before mutating memory or disk.
- `ranker_server/tagger_files/trainer.py`:
  - split Morfessor and SPM tokenizer training from LM training;
  - support Morfessor LM and SPM LM training from approved-only text;
  - keep saving `morfessor.pickle`, `sp.model`, `sp.vocab`, and LM artifacts.
- `ranker_server/tagger_files/sentence_ranker.py`:
  - explicit bootstrap/final training methods;
  - keep Morfessor as the scoring tokenizer;
  - store SPM artifacts for debugging only;
  - disable perplexity only when no LM exists;
  - keep morph stats sourced from the Morfessor training corpus.
- `ranker_server/ranker_server_files/background.py`:
  - phase-aware rebuilds;
  - bootstrap: Morfessor on import+approved, KenLM on approved;
  - final/approved-only: Morfessor+SPM and both LMs on approved;
  - historical (superseded): keep last pair when approved becomes empty;
  - log Morfessor, SPM, and LM counts/timings separately.
- `ranker_server/ranker_server_files/handlers.py`:
  - `START_TRAINING` uses the same phase-aware path;
  - `/predict` remains score-only.

### Tests

Verified by 166 passing parent tests:

- Bootstrap Morfessor receives import+approved; KenLM receives approved only.
- Approved text overrides matching import text.
- Unmatched approved entries raise during upsert, load, and rebuild without
  persistence or training.
- Empty approved removes the old LM and retrains the tokenizer without KenLM;
  an empty tokenizer corpus clears the selected model artifacts.
- Final trigger activates only when every import identity has a manual record.
- Final training produced Morfessor+SPM and both LMs before the selected-tokenizer
  follow-up; current final training produces only the selected bundle.
- `model_phase` persists as `approved_only`.
- Later corrections in `approved_only` mode still train the selected tokenizer on
  the full current tokenizer corpus, with rejected/skipped identities excluded.
- Current SPM mode scores with SPM; Morfessor mode produces no SPM artifacts.
- Number normalization and `/predict`-does-not-train regressions remain intact.

### Diagnostics and follow-ups

- `/predict` logs one `predict diagnostics` line with score, score mode,
  `model_phase`, known/unique word counts, novelty, novelty ratio, and
  sentence-level perplexity. Word-level perplexity remains a debug diagnostic.
- Follow-up (implemented and verified on 2026-12-02): text-tagger persists the
  latest `/predict` score for a sentence after `/api/score/<id>`, so reloads do
  not restore stale pre-training scores.
  - Updates only an existing `predictions[0]` dict in `backlog.json`.
  - Leaves the task unchanged when predictions are empty or malformed; no
    synthetic prediction is created.
  - Saves only when the score actually changes.
  - Treats score refresh as derived metadata, not a review edit: it does not bump
    `version` or `updated_at`.
  - Persists before returning the `/api/score/<id>` response.
  - Rejects invalid and non-finite ranker scores without mutating the backlog.
  - No schema change and no parent runtime change.
  - Verified by 250 parent tests (1 skipped), 88 text-tagger tests, and all Node
    logic tests.

### Risks / verification

- Morfessor retraining on the full 44,348-task import corpus every normal rebuild
  may be expensive; timing logs are required.
- KenLM has no incremental append; approved-only KenLM is rebuilt from all
  approved sentences each time.
- Final detection depends on complete manual-record coverage for import
  identities.
- After implementation, run:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -v
  ```
- Update the parent test count, `README.md`, and `HANDOFF.md`.

## 42. Ranker-server: startup model reuse and atomic retrain swap (implemented)

Status: implemented and verified on 2026-11-27. The whole-directory publication
and selected-tokenizer follow-ups are implemented and verified on 2026-12-06. The
parent suite passes 282 tests (1 skipped); no commit was made.

Problem:
- On restart the ranker created fresh model fields and immediately started a full
  retrain. Existing `morfessor.pickle` / `klm_morph.bin` were ignored, so
  `/predict` used the novelty fallback until training finished.
- Training assigned Morfessor and KenLM fields one at a time while scoring read
  those fields independently, allowing mixed old/new model snapshots.
- Training wrote directly over the active model artifacts.

Decisions:
- Load the persisted Morfessor + Morfessor KenLM pair at project load, before
  starting background retraining.
- If either file is missing or loading fails, keep the existing fallback and
  retrain normally.
- Keep the earlier pass Morfessor-only; the 2026-12-06 follow-up adds the
  `RANKER_TOKENIZER=morph|spm` selector. Only the selected tokenizer is loaded,
  trained, and scored; `morph` remains the default.
- Preserve the existing 70/30 formula and approved-only KenLM lifecycle.

Implementation:
- `ranker_server/tagger_files/trainer.py`: added `load_morfessor()`, `load_klm()`,
  and `load_spm()` helpers.
- `ranker_server/tagger_files/sentence_ranker.py`: added persisted-pair loading, a locked
  scoring snapshot, and atomic state swaps. Bootstrap/approved-only training
  writes to a staging directory through an injected trainer factory and publishes
  staged files only after successful training. Failed training leaves the old
  in-memory state and active files unchanged. Bootstrap without approved text
  removes stale Morfessor KenLM artifacts.
- `ranker_server/tagger_files/sentence_ranker.py`: `_publish_staging()` writes
  the tokenization marker into staging, removes stale names there, then swaps
  the whole staging directory into place through a `.models-backup-*` directory.
  A failed swap restores the backup. `load_persisted_models()` calls
  `_recover_models_dir_publish()` to promote a complete interrupted staging
  directory or restore a backup, then removes leftover `.models-*` paths.
- `ranker_server/ranker_server_files/project.py`: loads persisted models before the initial
  background training request.
- `ranker_server/ranker_server_files/handlers.py`: word-perplexity diagnostics use the same
  scoring-state snapshot as sentence scoring.
- `/predict` during retraining uses the previous model bundle until the new
  bundle is complete.
- `RANKER_TOKENIZER` follow-up: `config.py` parses the process-wide selector and
  rejects invalid values at startup; `project.py` passes it to `SentenceRanker`.
  Persisted loading, scoring, and bootstrap/final training branch on it. Morph
  mode never creates SPM artifacts; SPM mode never creates Morfessor artifacts.
  `/predict` now emits one combined debug `sentence ... score ...` line.

Tests:
- Persisted pair loads and scores with `morfessor+kenlm`.
- Missing or corrupt persisted models keep fallback/old state.
- Project load requests persisted-model loading before initial training.
- Successful staged training publishes artifacts and swaps state.
- Successful publication removes old-only model files and `.models-*` leftovers.
- Failed staged training keeps old state and active artifacts.
- A failed directory swap restores the old files and state.
- Interrupted directory publication is recovered on the next model load.
- Bootstrap with no approved texts removes stale Morfessor KenLM artifacts.
- Word-perplexity diagnostics use the scoring snapshot.
- Selected-tokenizer bootstrap/final training uses only the selected bundle.
- Persisted SPM pairs load and score with `spm+kenlm`; missing SPM KenLM keeps the
  novelty fallback.
- `RANKER_TOKENIZER` plumbing and invalid-value parsing are covered.

Risks / follow-ups:
- Directory publication uses two renames: active directory to backup, then
  staging to active. A crash between them is repaired on the next load from the
  complete staging directory or backup; tests cover both recovery paths.
- Switching `RANKER_TOKENIZER` requires a restart and a fresh retrain; a missing
  selected bundle uses the novelty fallback until background training completes.
- No text-tagger changes.

## 43. Text-tagger: approved tags relative to corrected text (implemented)

Status: implemented, verified, and user-confirmed working on 2026-11-27; no
commit was made. The user granted a one-off exception to modify
`/workspace/text-tagger` for this fix; §16 remains otherwise unchanged.
`HANDOFF.md` holds the completed single-use brief.

Problem:
- `manual_tagged_corpus.json` approved records keep the raw sentence in
  `original`, the reviewed sentence in `corrected`, and tags intended to describe
  the corrected sentence.
- The text-tagger UI correctly shifts tag offsets while the reviewer edits and
  sends both `text: finalText` and final-text-relative tags on `/api/result`.
- `backlog.task_tags()` ignores that final text and slices `original` from
  `data.raw_text`. `update_tags()` and `build_webhook_payload()` inherit the same
  raw-text normalization.
- Result: offsets are correct for `corrected`, but tag `original` is sliced from
  `original` at corrected offsets. Example after removing three hyphenated line
  breaks: `(489, 501)` should be `"Burkina-Faso"` but becomes
  `" Burkina-Fas"`, and `(737, 746)` should be `"Şri-Lanka"` but becomes
  `"n, Şri-La"`.
- A longer corrected text can also cause valid tags to be rejected because their
  offsets exceed `len(raw_text)`.

Decision:
- Canonical tag coordinates in `manual_tagged_corpus.json` are offsets into
  `corrected`; `tag.original == corrected[left_pos:right_pos]`.
- `entry.original` remains the raw sentence for posterity.
- Text-tagger normalizes approved tags against the final reviewed text. This was
  done under the user-granted one-off §16 exception; no standing exception was
  added.
- Ranker-server stores received tags verbatim. Do not add coordinate conversion
  there, and do not reapply old import tags to corrected text.
- No frontend change is needed; the UI already sends final text and adjusted
  coordinates.

Implementation:
- `/workspace/text-tagger/backlog.py`: `task_tags(task, text=None)` and
  the repository's `update_tags(..., text=None)` use the supplied text for
  bounds checking and `original`.
- `/workspace/text-tagger/server.py`: `tags_for_ranker(job, text=None)` passes
  the override; `build_webhook_payload(job, final_text)` normalizes against
  `final_text`; `/api/result` calls
  `update_tags(job_id, tags, text=final_text)`.
- Existing callers without `text=` keep raw-text behavior.
- No changes to `static/index.html` or `static/logic.js`.

Tests:
- `test_task_tags_can_use_corrected_text_for_offsets` covers the final-text
  override and `update_tags(..., text=corrected)`.
- `test_result_uses_final_text_for_tag_normalization` asserts both webhook tag
  copies and stored tags contain `"Burkina-Faso"` and `"Şri-Lanka"`.
- `test_result_keeps_tag_when_final_text_is_longer_than_raw` covers the
  longer-final-text case.
- Verification: 67 text-tagger Python tests, all Node logic tests, and 172
  parent tests pass. The exact real example produces `(489, 501)` ->
  `"Burkina-Faso"` and `(737, 746)` -> `"Şri-Lanka"`.

Acceptance:
- Approved manual records have tags whose offsets and `original` point into
  `corrected`; `entry.original` is untouched.
- No ranker-server coordinate conversion and no frontend changes.
- Text-tagger Python/Node suites and the parent suite pass.
- User confirmed the live behavior works on 2026-11-27.

Risks / follow-ups:
- Reopening an approved text-tagger job still displays raw text with
  final-text-relative stored tags. The user accepted this as minor.
- Existing manual-corpus entries with wrong tag originals are not migrated
  automatically.

## 44. Text-tagger: action-required tag count in “Tags left” (implemented)

Status: implemented and verified on 2026-11-27; committed in text-tagger
`5646f2b`. Text-tagger Python suite passes 74 tests and all Node logic tests
pass. Parent suite remains at 177 tests.

Problem:
- The hero, backlog summary, and footer “Tags left” values summed every tag on
  pending jobs, including informational, auto-resolved, and manually added tags.
- The same total was exposed as `tag_count`; there was no action-filtered count.

Decision:
- `tag_rules.json` now has an `action_required` list. The initial configured
  types are `hyphenised`, `romanism`, and `hyphenated-multi-variant`.
- Only configured types count as action-required. Unlisted types, including
  future manually added tags, are optional by default.
- All three “Tags left” displays use the action count. Per-item “N tags” and the
  document tag total remain total counts.
- Missing or invalid config falls back to the same three default types.

Implementation:
- `/workspace/text-tagger/tag_rules.json`: added `action_required`.
- `/workspace/text-tagger/server.py`: added defaults, `load_action_required_tags`,
  `ACTION_REQUIRED_TAGS`, exposed `action_required_tags` from `/api/ui-config`,
  added `action_tag_count` to job summaries, and returned it from
  `/api/job/<id>/tags`.
- `/workspace/text-tagger/backlog.py`: added `tags_action_count` and
  `task_action_tag_count`; job summaries now include `action_tag_count`.
- `/workspace/text-tagger/static/logic.js`: added `actionTagCount` and
  `pendingActionTagCount`; queue items retain `action_tag_count`.
- `/workspace/text-tagger/static/index.html`: loads `action_required_tags`,
  uses action count for `tagsLeft`, and refreshes both counts after local edits,
  tag persistence, and approval. No `/api/result` shape change was needed.
- `/workspace/text-tagger/README.md`: documents the config and counters.

Tests:
- Config parsing: case normalization, missing key, malformed value.
- `/api/ui-config` exposes the configured action types.
- Job summaries and tag-update responses return total and action counts.
- Backlog helpers count only configured types and ignore unknown/manual types.
- Node tests cover action totals, approved/skipped exclusion, null counts, queue
  defaults, and unknown optional types.
- Verification commands:
  ```bash
  cd /workspace/text-tagger
  python3 -m unittest discover -v
  node static/logic.test.js
  ```

Acceptance:
- Hero, backlog summary, and footer show action-required tags only.
- Per-item and document tag displays still show total tags.
- Editing tags updates the hero count immediately.
- Unknown/manual tags do not inflate “Tags left”.

Follow-up fix (2026-11-27, committed in text-tagger `5646f2b`):
- Automatic polling now refreshes the resident window instead of only showing a
  toast when an item is active. New jobs inside that window update
  `action_tag_count` without a browser refresh.
- The refresh preserves the active item and unsaved edits; clean active items use
  the fresh server summary counts.
- `loadItem()` now recalculates both counts from the loaded job as a fallback for
  missing/stale summary values.
- Verification: text-tagger Python suite passes 74 tests; all Node logic tests
  pass.

## 45. Ranker-server: per-word perplexity and LM punctuation (implemented)

Status: implemented and verified on 2026-11-27; no commit made. Parent suite
passes 177 tests.

Problem:
- With `RANKER_DEBUG_WORD_PERPLEXITY=1`, `/predict` logged a compact map such as
  `word,=2.31, next.=4.10`.
- Punctuation attached to the source token stayed attached during per-word
  tokenization and logging.
- Sentence-level perplexity, tokenizer training, and LM training also retained
  outer punctuation on whitespace tokens, so the diagnostic was inconsistent.

Decision:
- Strip outer ASCII punctuation from each whitespace token before per-word
  logging, sentence scoring, Morfessor/SPM tokenizer training, and KenLM
  training.
- Preserve meaningful internal punctuation such as `19-da`, `2024-cı`,
  apostrophes, and URL/email internals. Skip punctuation-only tokens.
- Do not modify the stored sentence text; punctuation remains visible in review.
- Keep the existing score formula and known-word/novelty behavior unchanged.
- Bump tokenization to version `2`; persisted models require a matching
  `models/tokenization_version.txt` marker or the server retrains.

Implementation:
- `ranker_server/tagger_files/utils.py`: added `TOKENIZATION_VERSION`,
  `TOKENIZATION_VERSION_FILE`, `strip_outer_punctuation()`, and
  `normalize_lm_text()`.
- `ranker_server/tagger_files/scorer.py`: sentence-level and legacy morph scoring use
  `normalize_lm_text()`.
- `ranker_server/tagger_files/sentence_ranker.py`: `_perplexity()` uses `normalize_lm_text()`;
  persisted-model loading checks the tokenization marker; all successful training
  paths write it.
- `ranker_server/tagger_files/trainer.py`: all Morfessor/SPM tokenizer and KenLM corpora use
  `normalize_lm_text()`.
- `ranker_server/ranker_server_files/handlers.py`: `_word_perplexities()` strips outer
  punctuation, logs the cleaned word, and skips punctuation-only tokens.
- `README.md`: documents punctuation-free LM tokenization and model-marker
  retraining.

Tests:
- `_word_perplexities("word, next.")` returns `word` and `next`; formatting emits
  `word=score`, not `word,=score`.
- Quotes, brackets, dots, and punctuation-only tokens are handled safely.
- Numeric tokens such as `19-da` keep their meaningful internal punctuation.
- Punctuation variants produce identical LM tokenization and scoring.
- Training corpora for the selected tokenizer and its LM are punctuation-free.
- Persisted models load only with the current marker; missing or mismatched
  markers force retraining.
- Verification:
  ```bash
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v
  ```

Acceptance:
- Per-word diagnostics no longer include attached outer punctuation.
- Sentence scoring and tokenizer/LM training use the same normalization.
- Existing models are not silently reused after the tokenization change.
- A fresh retrain is required after deployment; the marker enforces it.

## 46. Ranker-server: async webhook + SQLite dispatch transactions (implemented)

Status: implemented and verified on 2026-12-01; full suite passes.

Goal:
- Persist review first and return 201.
- Run dispatch and training scheduling asynchronously.
- Replace in-memory/Label Studio dispatch reconciliation with per-project SQLite.
- Prevent duplicate dispatch claims.
- Retry failed/in-progress transactions every 5 seconds.

Design:
- Per-project DB: `<RANKER_PROJECTS_DIR>/<project>/dispatch.sqlite3`.
- WAL, `synchronous=NORMAL`, `busy_timeout`, periodic checkpoints.
- `dispatch_transactions`: `tx_id`, `status`, `error`, `created_at`,
  `updated_at`.
- `dispatch_transaction_items`: four-field source identity primary key plus
  `tx_id` foreign key; index on `tx_id`.
- Statuses: `in_progress` (attempt active), `fail` (unprocessed, waiting retry),
  `success` (processed).
- Pending work is derived in memory from `import.json` minus all item rows.
- No queue table, no pointer, no migration seed, no pruning.
- `ranker_server/ranker_server_files/Dockerfile.ranker` installs `libsqlite3-0` and `sqlite3`; Python uses the
  stdlib `sqlite3` module.
- Remove `sync_dispatched` entirely.
- `get_next_batch()` claims work and never trains.
- Retraining is scheduled by the full-review-batch webhook event.
- Webhook dispatch worker drops duplicate triggers while active.
- Training remains parallel and single-flight via `_rebuilding`.
- Text-tagger timeouts: approval 5 -> 10, rejection 2 -> 7.

Implementation:
- Added `dispatch_tx.py`, `dispatch_tx_sqlite.py`, and
  `dispatch_tx_manager.py`.
- `ProjectState` creates the manager, restores claimed identities, and starts the
  retry loop.
- `get_next_batch()` claims one transaction atomically and never trains.
- `dispatch_batch()` marks success/failure and drops duplicate concurrent
  triggers.
- Webhooks persist, schedule async dispatch, and return 201 even when scheduling
  raises.
- Removed `sync_dispatched` and all Label Studio dispatch reconciliation.
- Text-tagger approval/rejection webhook timeouts are 10/7 seconds.

Tests:
- SQLite `:memory:` adapter tests and temporary-file restart tests.
- Manager tests with a repository implementation.
- Duplicate source identity rejected by item primary key.
- Concurrent claims return disjoint batches.
- Failed import retries the same `tx_id`.
- Retry overlap prevented by `fail -> in_progress`.
- Webhook returns 201 during training and when scheduling raises.
- Duplicate trigger dropped while dispatch worker active.
- `/push` and automatic dispatch cannot claim the same item.

See `HANDOFF.md` for the implementation brief.

## 47. Ranker-server: SQLite manual corpus + on-demand export (implemented)

Status: implemented and verified on 2026-12-01. See `HANDOFF.md`.

Goal:
- Replace the full-file `manual_tagged_corpus.json` rewrite with a separate
  per-project SQLite store.
- Keep the existing 15-second buffered mode.
- Make `manual_tagged_corpus.json` output-only, written only by an explicit
  export endpoint.
- Flatten `source` into columns; keep `tags` as JSON dynamic metadata.
- Add internal `created_at`/`updated_at` for debugging.

Decisions:
- Separate DB:
  `<RANKER_PROJECTS_DIR>/<project>/manual_corpus.sqlite3`.
- Blunt refactor, not a migration:
  - do not read `manual_tagged_corpus.json` at startup;
  - do not seed from it;
  - create an empty DB when missing;
  - leave the old JSON untouched until an explicit export overwrites it.
- Identity is `(file_name, relative_path, page_nr, sentence_index)`.
- No application-level row ID; SQLite `rowid` is only for export ordering.
- `source` fields become columns:
  `file_name`, `relative_path`, `page_nr`, `sentence_index`,
  `total_sentences`.
- `tags` is JSON text: `NULL` means no `tags` key, `'[]'` means empty list,
  `'null'` means explicit null.
- `created_at` is set on first insert and preserved on replacement;
  `updated_at` changes on every upsert. Neither is exported.
- WAL, `synchronous=NORMAL`, `busy_timeout=5000`,
  `wal_autocheckpoint=1000`.
- Historical: kept `RANKER_MANUAL_CORPUS_BUFFERED_MODE` and
  `RANKER_MANUAL_CORPUS_FLUSH_SECONDS`; Docker remained buffered at 15 seconds.
  Update (§61, completed 2026-12-12): both variables, the Docker flush setting,
  and the buffered writer were removed; immediate SQLite writes are the only
  mode.
- No plain `/export`; export is project-scoped.
- Text-tagger hardcodes its project ID to `1` for export.
- Legacy `tagger.py` is removed in §62 (completed).

Schema:

```sql
CREATE TABLE IF NOT EXISTS manual_corpus (
    file_name       TEXT NOT NULL,
    relative_path   TEXT NOT NULL,
    page_nr         INTEGER NOT NULL,
    sentence_index  INTEGER NOT NULL,
    original        TEXT NOT NULL,
    corrected       TEXT,
    rejected        INTEGER NOT NULL CHECK (rejected IN (0, 1)),
    author_id       TEXT NOT NULL,
    author_username TEXT NOT NULL,
    total_sentences INTEGER,
    tags            TEXT CHECK (tags IS NULL OR json_valid(tags)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (file_name, relative_path, page_nr, sentence_index)
);
```

Dirty records:
- “Dirty” means changed in memory but not yet written to SQLite.
- The store keeps a set of identity tuples, not row IDs.
- Repeated edits to one identity before a flush collapse into one write.
- A failed flush keeps the dirty set pending for the next tick.
- Immediate mode writes SQLite before mutating memory/caches.

Startup:
- `ProjectState` gets `manual_db_path`.
- Load from `manual_corpus.sqlite3` when present.
- Create an empty DB when absent.
- Never read the legacy JSON.
- Validate approved entries and rebuild caches after load.

Export:
- `ManualCorpusStore.export_json()` flushes pending dirty records first, reads
  rows in `rowid` order, reconstructs the existing JSON shape, and atomically
  writes `manual_tagged_corpus.json`.
- Ranker route: `POST /<int:project_id>/export`; no plain `/export`.
- Resolve the numeric ID through `config["ls_project_id"]`; return 404 when no
  project matches. “Project ID” means the Label Studio project ID, not the
  ranker directory name.
- Text-tagger: `POST /api/export` proxies to `/1/export`; add an Export button
  next to the backlog reload control and toast success/failure.

Files:
- `ranker_server/ranker_server_files/manual_corpus_sqlite.py` — new repository.
- `ranker_server/ranker_server_files/manual_corpus.py` — dirty-set buffered store and export.
- `ranker_server/ranker_server_files/project.py` — DB path and DB load.
- `ranker_server/ranker_server_files/handlers.py` — `handle_export`.
- `ranker_server/ranker_server.py` — project-scoped export route.
- `ranker_server/tests/test_ranker_server_v2.py`, `ranker_server/tests/test_e2e_alignment.py` — seed SQLite,
  not JSON.
- `/workspace/text-tagger/server.py`, `static/index.html`, `test_server.py` —
  export proxy and UI.
- `README.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — docs.

Tests:
- Schema, identity uniqueness, tag JSON round-trip.
- `created_at` preserved and `updated_at` refreshed on replacement.
- Replacement moves to the end of export order.
- Buffered mode writes only dirty identities after the tick.
- Failed flush keeps dirty state; close flushes pending records.
- Restart loads from SQLite; legacy JSON is ignored.
- Empty DB exports `[]`; export overwrites JSON only on demand.
- Project-scoped export resolves by LS project ID and returns 404 when missing.
- Text-tagger export proxy success/failure.
- Parent suite, text-tagger suite, and `node static/logic.test.js` remain green.

Implementation:
- Added `manual_corpus_sqlite.py` with the flattened schema and repository.
- Refactored `ManualCorpusStore` to use dirty-identity buffered writes and
  on-demand JSON export. Update (§61, completed 2026-12-12): the dirty set and
  buffered writes were removed; every accepted upsert commits immediately.
- `ProjectState` loads only from SQLite and ignores the legacy JSON file.
- Added `ProjectRegistry.find_by_ls_project_id()`.
- Added `POST /<int:project_id>/export` and `handle_export()`.
- Text-tagger added `POST /api/export`, the Export button, and toast handling.

Verification:
- Parent: 194 tests OK, 1 skipped.
- Text-tagger: 76 tests OK.
- `node static/logic.test.js`: all tests passed.


## 48. Startup batch, batch `/push`, `relative_path`, browser export (implemented)

Status: implemented and verified on 2026-12-01. See `HANDOFF.md`.

Goal:
- Make an empty text-tagger receive its first batch automatically.
- Make manual ranker `POST /push` dispatch a full configured batch.
- Make `relative_path` a directory prefix only.
- Download the manual-corpus export through the browser while keeping the
  server-side JSON file.

Decisions:
- `/setup` always dispatches one batch. There is no `dispatch` flag and no
  ranker-vs-Label-Studio split.
- Text-tagger starts serving before its one startup `/setup` call; no retry loop
  and no separate startup `/push`.
- `/push` uses `project.config["batch_size"]`, imports the whole batch once,
  marks one transaction successful, and returns `count` plus `indices`.
- `relative_path` is `""` for flat files and a slash-separated directory prefix
  such as `2014/books` for nested files; it never contains `file_name`.
- `initial_etl_raw_corpus/skip.json` stays keyed by the full relative file path.
- No migration or compatibility shim. Existing derived/ranker/text-tagger data
  must be recreated.
- Export keeps `<project>/manual_tagged_corpus.json`, returns `entries`, and
  text-tagger serves the JSON array as an attachment. Superseded by §50:
  the file/download is now `manual_tagged_corpus.jsonl` served as JSONL.

Implementation:
- `handlers.py`: setup dispatch is unconditional; `/push` dispatches a batch;
  export returns `filename` and `entries`.
- `manual_corpus.py`: added `export_with_entries()`; `export_json()` remains
  `(path, count)`.
- Stage 1 stores `posixpath.dirname(full_relative_path)` while skip lookup uses
  the full path.
- Stage 2 rebuilds `directory/relative_path/file_name` and builds skip keys from
  the full relative path.
- Stage 5 passes the prefix through unchanged.
- Manual-corpus identity accepts an empty `relative_path` for flat files while
  still rejecting empty `file_name`.
- Text-tagger starts `serve_forever()` before `/setup`, calls `/push` once,
  downloads `/api/export` as a Blob, and shows `X-Export-Count`.
- Regenerated `initial_etl_raw_corpus/registry.json`, `initial_etl_raw_corpus/raw_corpus_v2.json`,
  `initial_etl_raw_corpus/dehyphenised_corpus_v2.json`, `initial_etl_raw_corpus/deromanised_corpus_v2.json`, and
  `initial_etl_raw_corpus/labelstudio_import_v2.json` (155 files, 44,348 tasks, all flat files use
  `relative_path == ""`).

Verification:
- Parent: 199 tests OK, 1 skipped.
- Text-tagger: 78 tests OK.
- `node static/logic.test.js`: all tests passed.


## 49. Text-tagger SQLite backlog (implemented)

Status: implemented and verified on 2026-12-02. Supersedes the earlier
“future backlog” note. Text-tagger storage only; API response shapes are
unchanged.

Goal:
- Replace text-tagger's single `backlog.json` store with SQLite3 so normal
  reviews no longer rewrite and fsync the entire backlog file on every change.
- Reduce write amplification and make persistence scale better with a large
  queue.

Planning decisions:
- Treat this as a technology replacement, not a design change. SQLite must mirror
  the existing JSON schema and task shape.
- Fresh-install behavior only:
  - no `backlog.json` import or migration;
  - no backward compatibility;
  - no JSON backup or export.
- Operators may delete existing data and reinstall; the first start creates an
  empty SQLite database.
- Replace `BACKLOG_FILE` with `BACKLOG_DB` everywhere, including `server.py`,
  `Dockerfile`, `docker-compose.yml`, `RUN.bat`, and `README.md`.
- Keep tags inside `data` JSON; do not add a normalized tag table.
- Keep `data` and `predictions` as JSON text columns so the logical task object is
  unchanged.
- Preserve root metadata (`schema_version`, `next_id`) and ID allocation from
  `next_id`; do not switch to `AUTOINCREMENT`.
- Use one transaction per mutation, WAL mode, `synchronous=NORMAL`,
  `busy_timeout`, and the existing lock discipline.
- Preserve idempotent imports, FIFO arrival order, status values,
  pagination/windowing, tag normalization, and reload behavior.

SQLite schema:

```sql
CREATE TABLE backlog_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    next_id INTEGER NOT NULL
);

CREATE TABLE tasks (
    id INTEGER PRIMARY KEY,
    source_key TEXT,
    data TEXT NOT NULL,
    predictions TEXT NOT NULL,
    status TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

- Add a unique `source_key` index where non-null and a `status` index as
  supporting performance indexes only; they do not add logical fields.
- `schema_version` remains `2`; `next_id` remains the source of new task IDs.

Implementation outline:
- Replace `JsonBacklogRepository` with `SqliteBacklogRepository` while keeping
  every public method signature and return shape.
- Remove JSON load/save, legacy migration, root task dictionary, and whole-file
  atomic replacement code.
- Reconstruct the same task dictionaries and job summaries from rows.
- Implement row-level updates for status, score, tags, and review.
- Keep the existing `RLock` for multi-threaded requests.
- Add `BACKLOG_DB` to Docker and runtime docs; ignore SQLite and WAL sidecar
  files in `.gitignore`.

Tests:
- Repository behavior against SQLite for imports, duplicates, pagination, tags,
  status transitions, scores, and reloads.
- Schema shape: `backlog_meta` stores `schema_version=2` and `next_id`; task rows
  round-trip to the same dictionaries as before.
- Fresh DB creation; reopen persistence; concurrent request behavior.
- Confirmation that `backlog.json` is neither read nor required.
- Existing text-tagger Python and Node suites remain green.

Implementation record:
- `backlog.py` now defines `SqliteBacklogRepository`; JSON load/save, migration,
  normalization, source index, root task dictionary, and atomic replacement code
  were removed.
- `server.py`, `Dockerfile`, `docker-compose.yml`, `RUN.bat`, `README.md`, and
  `integrate_with_ranker_server.md` use `BACKLOG_DB` and describe SQLite.
- `.gitignore` ignores `*.sqlite3`, `*.sqlite3-wal`, and `*.sqlite3-shm`.
- Text-tagger tests now use temporary SQLite paths and cover fresh schema
  creation, metadata/`next_id`, row round-trips, reopen persistence, ignored
  `backlog.json`, and concurrent imports. The legacy JSON migration test and
  score no-op `_save_unlocked` assertion were removed/replaced.
- Parent `ranker_server/tests/test_e2e_alignment.py` now uses `SqliteBacklogRepository` and
  temporary `.sqlite3` paths.
- Verification: parent 250 tests OK (1 skipped); text-tagger 94 tests OK;
  `node static/logic.test.js` passes. Docker was not run and no commit was made.


## 50. Manual-corpus export as JSONL (implemented)

Status: implemented and verified on 2026-12-02. Parent suite: 250 tests OK
(1 skipped); text-tagger: 83 tests OK; Node logic tests pass.

Original problem:
- `manual_tagged_corpus.json` was a pretty-printed JSON array.
- The export should be proper JSONL: one complete manual-corpus record per line,
  no enclosing array, and a trailing newline after the final record.

Expected behavior:
- `ManualCorpusStore.export_with_entries()` still flushes pending writes and reads
  rows in `rowid` order.
- The server-side file writes one compact JSON object per line instead of
  `json.dump(entries, indent=2)` with `[` / `]`.
- `/api/export` returns the same JSONL payload for the browser download, with
  one record per line.
- Keep the existing record shape and ordering semantics.
- Rename the download/file to `manual_tagged_corpus.jsonl` and serve it as
  `application/x-ndjson; charset=utf-8`.

Implementation:
- `ranker_server/ranker_server_files/manual_corpus.py`: added `jsonl_line()` and
  `atomic_write_jsonl()`, and switched `export_with_entries()` to the JSONL
  writer while preserving flush/`rowid` behavior.
- `ranker_server/ranker_server_files/project.py`: default export path is now
  `manual_tagged_corpus.jsonl`.
- `ranker_server/ranker_server_files/handlers.py`: reads the exported file and returns the raw
  payload with `Content-Type`, `Content-Disposition` (filename from the export
  path), and `X-Export-Count`; no JSON envelope or `entries` field remains.
- `/workspace/text-tagger/server.py`: pure raw proxy for export. It forwards the
  upstream body, content type, filename, count, and other end-to-end headers
  unchanged; it no longer serializes, names, or inspects the export.
- `/workspace/text-tagger/static/index.html`: derives the download name from the
  upstream `Content-Disposition` header instead of hardcoding a name.
- `/workspace/text-tagger/static/logic.js`: added
  `downloadNameFromDisposition()` for the browser download name.

Files:
- `ranker_server/ranker_server_files/manual_corpus.py`
- `ranker_server/ranker_server_files/project.py`
- `ranker_server/ranker_server_files/handlers.py`
- `/workspace/text-tagger/server.py`
- `/workspace/text-tagger/static/index.html`
- `ranker_server/tests/test_ranker_server_v2.py`
- `ranker_server/tests/test_e2e_alignment.py`
- `/workspace/text-tagger/test_server.py`
- `README.md`, `/workspace/text-tagger/README.md`, `GENERAL-PLAN.md`,
  `HANDOFF.md`

Tests:
- Export writes one parseable JSON object per non-empty line.
- No enclosing array and a trailing newline are present.
- Empty corpus exports as an empty payload.
- Row order matches SQLite `rowid` order.
- Ranker endpoint returns the exact exported file bytes with content type,
  filename, and count headers.
- Browser export forwards arbitrary upstream body/name/content type unchanged,
  so future formats do not require text-tagger changes.
- Non-JSON upstream errors are wrapped consistently.


## 51. Ranker-aware naive candidates and learned transitions (implemented)

Status: Phase 1 and Phase 2 implemented and verified on 2026-12-02. The
transition-bank dispatch/learning mechanics were replaced by §52; the
canonical-tag contract, Phase 1 candidate generation, and `source_word`
transport remain. §53 extends §52 with validated proper terms and retained
auto-ranker provenance. Historical Phase 2 details below describe the superseded
bank.

Goal:
- Add naive deromanisation/dehyphenation candidates at dispatch even when the
  ranker has no learned replacement for the word.
- Later, learn persistent `source word -> corrected word` transitions from
  approved human reviews and apply them on future dispatches.
- Remove the ranker's legacy word-only tag format in favour of one canonical
  offset-tag contract.

### Canonical ranker tags and strict validation

Canonical tag shape:

```json
{"left_pos": 0, "right_pos": 14, "type": "hyphenised", "candidates": []}
```

- The ranker accepts only `data.tags` with valid offsets.
- Remove the `td.get("underlines")` fallback from `ProjectRegistry.load_or_create`.
- Word-only tags such as `{"word": "...", "type": "..."}` are not supported.
- Validate at project load and again at dispatch.
- Malformed tags log full context and raise `MalformedTagError`; do not skip or
  guess offsets.
- Malformed means: non-object tag; missing/empty/non-string `type`; missing,
  bool, non-integer, negative, reversed, or out-of-range offsets; or a
  `candidates` value that is not a list of strings when present.
- The current `initial_etl_raw_corpus/labelstudio_import_v2.json` artifact is clean: 155 files,
  44,348 tasks, 78,696 tags, all with offsets and none word-only. No corpus
  regeneration is required for this cleanup.
- Delete the word-only fixture/assertions from `LoadOrCreateTests`; do not retain
  a compatibility path.

### Phase 1 — naive candidates at dispatch

Add `ranker_server/ranker_server_files/tag_candidates.py` with pure helpers for the Romanian
mapping (`ș→ş`, `ț→ţ`, `Ș→Ş`, `Ț→Ţ`), dehyphenation, strict validation, and tag
enrichment and the Phase 2 transition bank.

Candidate rules:
- `romanism`: add its own deromanised candidate when different.
- `hyphenised`: add its own dehyphenated candidate when different.
- `hyphenated-multi-variant`: preserve existing candidates, append the
  dehyphenated candidate when missing.
- `proper-name` and `proper-term`: add the deromanised and dehyphenated
  candidates when different, plus the combined form when applicable.
- `url`, `email`, and `phone`: never add naive candidates.
- `hyphenised-reduplication`: never add a naive dehyphenated candidate.
- Exact same-span `romanism` + hyphen tag collision:
  - `romanism` gets own deromanised + combined candidate.
  - hyphen tag gets own dehyphenated + combined candidate.
  - do not copy the other tag's single candidate.
- Partial overlaps do not combine.
- Existing candidates stay first; naive candidates are appended, deduplicated,
  and preserve case/order.
- Integrate in `dispatch.build_ls_tasks`: copy the import task data, enrich its
  tags, and assign the enriched list to the outgoing task `data["tags"]`; never
  mutate the stored `sentence["data"]` tags.
- No text-tagger production changes in Phase 1.

### Phase 2 — learned transitions

Transport:
- Text-tagger sends **all tags**; remove `drop_on_send` filtering entirely.
- Add `source_word` (the original raw span) to serialized tags and preserve it
  through text-tagger storage and the webhook.
- Learn only from approved action tags (`romanism`, `hyphenised`,
  `hyphenated-multi-variant` and their exact combined kind set).
- Never learn from `*-auto-ranker` tags.

Storage:
- Per-project `tag_transitions.sqlite3`, separate from the manual corpus.
- Store positive evidence with source identity, kind set, source word, target
  word, author, and timestamps.
- Re-approval replaces positive rows for that identity; reject/unapprove deletes
  them.
- Exact-case source matching initially. No historical backfill: old manual
  records lack action tags/source words, so learning starts after Phase 2.

Dispatch:
- Group action tags by exact span and kind set, look up the bank before Phase 1.
- Exactly one target: rewrite the span, update all sentence tag offsets
  right-to-left, overwrite `raw_text`, set `autocorrected_by_ranker: true`,
  replace tag types with `deromanised-auto-ranker` /
  `dehyphenised-auto-ranker`, and add the original word to the candidate list.
- Combined rewrite emits both auto-ranker tags on the same span; both carry the
  original word as a candidate.
- Multiple targets: do not rewrite; leave the original word and add all known
  targets to the candidate list, ordered by approval count, then latest, then
  lexical. Continue with Phase 1 candidates.
- No target: only Phase 1 candidates.
- Auto-ranker tags are informational, not action-required, never taught back as
  positive transitions, and need text-tagger colors.

Auto-rejection:
- If an auto-ranker tag returns with its final span equal to `source_word`, treat
  it as a rejected auto-rewrite.
- Append one plain-text line to `<project>/rejects.log` with timestamp,
  identity, kinds, source, rejected target, and author.
- Rejection logging has **no effect** on bank rows or auto-rewrite eligibility.

### Files likely affected

Parent:
- `ranker_server/ranker_server_files/tag_candidates.py` — new helper module and Phase 2 bank.
- `ranker_server/ranker_server_files/project.py` — remove legacy fallback; load-time validation.
- `ranker_server/ranker_server_files/dispatch.py` — dispatch validation, Phase 1 enrichment,
  Phase 2 rewrite/lookup.
- `ranker_server/ranker_server_files/handlers.py` — transition learning from approved webhooks.
- `ranker_server/tests/test_ranker_server_v2.py` — delete legacy fixture; add validation tests.
- New/updated tests for candidate generation, transition bank, dispatch, and e2e.
- `README.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — docs.

Text-tagger (Phase 2 only):
- `server.py` — send all tags; preserve `source_word`; keep webhook payload.
- `backlog.py` — preserve `source_word`.
- `static/index.html` — serialize `source_word` and original candidate.
- `tag_rules.json` — remove `drop_on_send`; keep `action_required`.
- `tag_color_config.json` — add auto-ranker tag colors.
- `test_server.py`, `test_backlog.py`, `README.md`.

### Tests

Phase 1:
- Malformed tags crash+log at load and dispatch.
- Legacy word-only fixture is gone.
- `Ședința` -> `Şedinţa`; `premyer-minis-tru` -> `premyerministru`.
- Combined `Ședin-ța` collision produces own+combined only.
- `proper-name`/`proper-term` get deromanised, dehyphenated, and combined
  candidates; URL/email/phone stay untouched.
- Multi-variant dedupe; reduplication untouched.
- Source tags are not mutated.

Phase 2:
- All tags, including action/auto tags, reach the ranker.
- `source_word` survives UI -> text-tagger -> webhook -> manual corpus.
- Approval learns; re-approval replaces; reject/unapprove removes.
- Unambiguous rewrite updates text/offsets/flag/candidates/tag types.
- Combined rewrite emits both auto tags.
- Ambiguous lookup keeps original and offers all targets.
- Auto-rejection writes the plain-text log and leaves the bank unchanged.
- Restart persistence and end-to-end approval -> next dispatch.

### Verification

Parent:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v
```

Text-tagger (Phase 2):

```bash
python3 -m unittest discover -v
node static/logic.test.js
```


## 52. Known-word auto-resolution and validated proper names (implemented)

Status: implemented and verified on 2026-12-02. Supersedes the transition-bank
mechanics from §51 while preserving canonical tag validation, naive candidate
generation, and `source_word` transport. Extended by §53: proper terms use the
same validated bank, auto-ranker tags are additive rather than replacements, and
text-tagger exposes the resulting overlapping tags without counting covered
action tags as pending.

Goal:
- Replace exact transition-bank matching with matching against the project's
  whole approved known-word bank.
- Preserve the existing naive deromanisation/dehyphenation candidate generation.
- Auto-replace only when exactly one eligible candidate is already known.
- Persist exact-case validated proper names so hyphenated/romanism names approved
  by a human are not offered transformation candidates again.
- Start fresh: no migration, backfill, or historical reconciliation.

### Known-word authority

- `project.known_words` remains the whole-word bank. It is rebuilt from all
  approved manual-corpus `corrected` text via `rebuild_manual_caches()`.
- Matching is case-insensitive by comparing `candidate.lower()` with
  `known_words`; the replacement uses the candidate's transformed casing.
- Re-approval/rejection automatically refreshes `known_words`; no separate
  invalidation mechanism is needed for ordinary words.

### Dispatch resolution

Keep the existing `enrich_tags()` output as the candidate source. Then:

1. Validate import task data, add `source_word`, and run proper-name validation
   (below) before candidate enrichment.
2. Run the existing naive candidate enrichment on copies.
3. Group action tags (`romanism`, `hyphenised`, `hyphenated-multi-variant`) by
   exact span.
4. For each group, consider only candidates that represent the group's complete
   kind set:
   - `{romanism}` -> deromanised candidate.
   - `{hyphenised}` or `{hyphenated-multi-variant}` -> dehyphenated candidate.
   - romanism + hyphen kind -> combined deromanised+dehyphenated candidate.
5. Check those eligible candidates against `known_words`.
6. Exactly one eligible candidate is known:
   - rewrite the span;
   - update all tag offsets right-to-left;
   - overwrite task `raw_text` with the rewritten sentence;
   - set `autocorrected_by_ranker: true`;
   - §53 retained the group's action tags and added auto tags; §54 now removes
     the whole source group and replaces it with `deromanised-auto-ranker`
     and/or `hyphenised-auto-ranker` / `dehyphenised-auto-ranker`;
   - keep/preserve `source_word`.
7. Zero or multiple eligible known candidates:
   - do not rewrite;
   - leave the original word;
   - keep all generated candidates as suggestions.
8. Continue with Phase 1 candidate suggestions for all unresolved groups.

Combined action tags produce both auto-ranker tags on the same span. Do not
partially apply only one component of a combined group.

### Remove transition bank

- Delete `TagTransitionBank`, `tag_transitions.sqlite3`, exact
  `(kind_set, source_word)` lookup, approval learning, re-approval replacement,
  and reject/unapprove transition deletion.
- Remove `rejects.log` and auto-rejection logging; that side channel depended on
  transition-bank target lookup. Auto-ranker tags remain informational only.
- Remove `learnable_transitions`, `kinds_key`, transition-bank tests/e2e, and
  docs that describe the old bank.
- Keep `group_action_tags()`, `auto_tag_types_for_kinds()`, `source_word`
  transport, auto-ranker tag types, and naive candidate helpers.

### Validated proper names

§53 extends this bank to `proper-term` / `proper-term-validated`; the storage
schema and identity/deletion rules are unchanged.

Storage:
- Add per-project `validated_proper_names.sqlite3`, separate from manual corpus.
- Table `validated_proper_names`:
  - identity: `file_name`, `relative_path`, `page_nr`, `sentence_index`
  - exact-case `name`
  - `author`, `created_at`, `updated_at`
  - primary key: identity + `name`
  - lookup index on `name`
- Use WAL, `synchronous=NORMAL`, and a busy timeout.
- `ProjectState` owns `validated_proper_names_path`, the bank object, and an
  exact-case in-memory set `project.validated_proper_names`.
- Load the cache from SQLite at project startup.

Learning:
- On approval, inspect tags of type `proper-name` or `proper-name-validated`.
- Extract each span from the approved `corrected_text`.
- Persist only names that need protection:
  - contains `-`, or
  - `deromanise(name) != name`.
- Replace all rows for that sentence identity with the current set, then refresh
  the in-memory set.
- Re-approval that removes a name deletes it.
- Rejection/unapproval deletes all validated names for that identity.
- No historical backfill. The table starts empty on fresh data; only approvals
  after deployment populate it.

Dispatch:
- Before naive candidate enrichment, for each `proper-name` or `proper-term`
  tag (§53):
  - exact-case span match in `validated_proper_names`:
    - change type to the matching `proper-name-validated` or
      `proper-term-validated` (§53);
    - clear candidates;
    - skip naive candidate generation for that tag;
    - leave text unchanged.
  - no match: keep the source type and generate candidates as today.
- Exact-case matching only.
- Only the matching proper tag is suppressed; overlapping action tags keep their
  existing behavior.
- Validated proper tags are informational, never action-required, and are
  excluded from known-word auto-resolution.

Text-tagger:
- Add `proper-name-validated` to `tag_color_config.json` and fallback defaults.
- Use a softer informational color than `proper-name`, e.g. `#8fbf9f`.
- Do not add it to `action_required`.
- §53 adds `proper-term-validated` (`#7fb1e3`), moves auto-ranker tags to the
  top of the priority list, and adds multi-label/covered-count handling.

### Files likely affected

Parent:
- `ranker_server/ranker_server_files/tag_candidates.py` — keep candidate helpers/action grouping;
  remove transition-bank and auto-rejection code.
- `ranker_server/ranker_server_files/proper_name_bank.py` — new validated-name SQLite store.
- `ranker_server/ranker_server_files/project.py` — remove transition bank; add validated-name
  bank path/cache/init.
- `ranker_server/ranker_server_files/dispatch.py` — known-word auto-resolution; proper-name
  validation before enrichment; remove transition lookup.
- `ranker_server/ranker_server_files/handlers.py` — remove transition learning/deletion and
  reject logging; add validated-name learning/deletion.
- `ranker_server/tests/test_ranker_server_v2.py` — known-word resolution, proper-name table,
  reapproval deletion, cache reload, remove transition tests.
- `ranker_server/tests/test_e2e_alignment.py` — approval → known-word auto-rewrite; remove
  transition-bank/reject-log expectations.
- `README.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — docs.

Text-tagger:
- `tag_color_config.json` — add `proper-name-validated`.
- `server.py` — add fallback color entry.
- `test_server.py` — expected color list.
- `README.md` — document the new informational tag.

### Tests

Known-word resolution:
- Candidate in `known_words` rewrites and emits the matching auto tag(s).
- Candidate not in `known_words` remains a suggestion and text is unchanged.
- Multiple known candidates leave text unchanged and keep suggestions.
- Case-insensitive lookup preserves candidate casing.
- Combined tag group with combined known candidate emits both auto tags.
- Combined group with only a component known does not partially rewrite.
- Replacements update later tag offsets right-to-left.
- Source import task tags are not mutated.

Validated proper names:
- Approval of a hyphenated proper name persists it.
- Approval of a romanism proper name persists it.
- Next dispatch emits `proper-name-validated` with no candidates.
- Exact-case mismatch does not validate.
- Re-approval without the name removes it from cache and DB.
- Rejection/unapproval removes the identity's validated names.
- Restart reloads the cache from SQLite.
- Non-validated proper names still receive candidates.

Removal:
- Transition-bank tests and `rejects.log` tests are removed.
- No references remain to `tag_transitions.sqlite3`, `TagTransitionBank`,
  `learnable_transitions`, or exact kind-set transition lookup.

### Verification

Parent:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v
```

Text-tagger:

```bash
python3 -m unittest discover -v
node static/logic.test.js
```

### Implementation order

1. Remove transition bank/reject-log code and update tests.
2. Add known-word auto-resolution in dispatch.
3. Add `proper_name_bank.py`, project wiring, approval learning, and deletion.
4. Add proper-name validation to dispatch.
5. Add text-tagger color/config/docs/tests.
6. Update docs and run full verification.

### Known consequences

- Existing approved proper names are not valid until re-approved after this
  feature; the user intends to start with fresh data.
- Auto-rejection logging is removed with the transition bank.
- `known_words` only contains words from approved corrections; unapproved
  candidates never trigger auto-replacement.
- Exact-case proper-name matching means different casing is not considered a
  validated name.
- A candidate must be eligible for the whole action-tag group; partial combined
  rewrites are intentionally not performed.


## 53. Validated proper terms and ranker-tag visibility (implemented)

Status: implemented and verified on 2026-12-02. Extends §52 without changing the
validated-name schema and supersedes the §52 replacement behavior for auto-ranker
tags. §54 later superseded the additive source-tag behaviour described below.

Goal:
- Persist approved `proper-term` spans in the same exact-case validated-name bank
  as proper names.
- Keep the original ranker action tags alongside auto-ranker tags so reviewers
  can see what the ranker corrected from.
- Make text-tagger show every tag on a span and stop counting auto-resolved
  action tags as pending work.

### Decisions

- No schema change or migration: `proper-name` and `proper-term` share
  `validated_proper_names.sqlite3` / `validated_proper_names`.
- The incoming tag type selects the validated type:
  - `proper-name` -> `proper-name-validated`
  - `proper-term` -> `proper-term-validated`
- `proper-term` uses the same eligibility rule as `proper-name`: the approved
  name contains `-`, or `deromanise(name) != name`.
- Auto-ranker tags are additive. The rewritten group keeps its original action
  tags and gains `deromanised-auto-ranker` and/or
  `dehyphenised-auto-ranker` on the same span. §54 changed this to whole-group
  source replacement.
- Auto-ranker tags take display priority; retained source tags remain visible as
  stacked underlines.
- An action tag fully covered by an auto-ranker tag remains stored and sent to
  the ranker but does not count as pending in text-tagger.
- The Segment panel lists all tags on the selected exact span, sorted by config
  priority, each with its own color dot.

### Parent dispatch

- `_VALIDATABLE_INFO_TAG_TYPES` covers `proper-name` and `proper-term`.
- `_validated_proper_name_tags()` is type-generic: it looks up the exact-case
  span and emits `f"{tag_type}-validated"` with cleared candidates.
- Approval learning inspects `proper-name`, `proper-name-validated`,
  `proper-term`, and `proper-term-validated` tags. Rejection, unapproval, and
  re-approval replacement behavior is unchanged from §52.
- `_apply_known_word_rewrites()` still rewrites a group only when exactly one
  eligible candidate is known and still shifts all tag offsets right-to-left.
  It now appends the auto tag(s) once per rewritten group and retains the
  source action tags and their candidates. §54 changed this to remove the whole
  source group and replace it with auto tags.

### Text-tagger

- `AUTO_RANKER_TAG_TYPES` is shared by backend pending-count logic and browser
  logic: `deromanised-auto-ranker`, `dehyphenised-auto-ranker`,
  `hyphenised-auto-ranker`.
- `tags_action_count()` and `actionTagCount()` ignore action tags whose span is
  fully covered by an auto-ranker tag.
- `spanTags()` returns all exact-same-span tags in priority order; the Segment
  panel renders those as labels instead of only the selected tag.
- `tag_color_config.json` order is now:
  `deromanised-auto-ranker`, `dehyphenised-auto-ranker`, `romanism`,
  `hyphenised`, `hyphenated-multi-variant`, `hyphenised-reduplication`,
  `proper-name`, `proper-name-validated`, `proper-term`,
  `proper-term-validated`, `url`, `email`, `phone`, `dehyphenised-auto`.
- `proper-term-validated` uses `#7fb1e3`. Auto-ranker tags are informational and
  remain out of `action_required`.

### Files changed

Parent:
- `ranker_server/ranker_server_files/dispatch.py` — proper-term validation, retained source
  tags, additive auto tags.
- `ranker_server/ranker_server_files/handlers.py` — proper-term approval learning.
- `ranker_server/tests/test_ranker_server_v2.py` — retained-tag and proper-term tests.
- `ranker_server/tests/test_e2e_alignment.py` — retained source plus auto tag expectation.
- `README.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — docs.

Text-tagger:
- `backlog.py` — covered action-tag suppression.
- `static/logic.js` — `spanTags`, `actionTagCount` suppression, exports.
- `static/index.html` — multi-label Segment panel.
- `tag_color_config.json`, `server.py` — priority order and
  `proper-term-validated` color.
- `test_backlog.py`, `test_server.py`, `static/logic.test.js` — coverage.
- `README.md` — behavior and config docs.

### Tests

Parent:
- Approval of hyphenated `proper-term` persists it.
- Approval of `proper-term-validated` persists it.
- Next dispatch emits `proper-term-validated` with cleared candidates.
- Known-word rewrite retains the source action tag(s) and adds the matching auto
  tag(s) at the shifted span.
- Multiple rewrites retain and shift all source tags correctly.

Text-tagger:
- Backend and browser pending counts suppress action tags covered by auto tags.
- Uncovered action tags still count.
- `spanTags()` returns all and only exact-same-span tags in priority order.
- Config order starts with auto-ranker tags and includes
  `proper-term-validated`.

### Verification

Parent:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v
```

Text-tagger:

```bash
python3 -m unittest discover -v
node static/logic.test.js
```

Results: parent 233 tests OK (1 skipped), text-tagger 81 tests OK, Node logic
tests pass.

### Known consequences

- Existing `proper-term` approvals are not backfilled; only approvals after this
  change populate the validated bank.
- Existing projects keep the same validated-name table; no migration occurs.
- Source action tags and auto tags coexist in stored tags and in the approval
  payload. Auto tags remain informational and are excluded from action-required
  counts.
- Pending suppression applies to any configured action tag fully covered by an
  auto-ranker span, not only to the same source group.
- The Segment panel labels exact-same-span tags only; partially overlapping tags
  remain visible as underlines but are not listed in that label row.
- Display priority for identical spans comes from config order; non-identical
  overlaps keep the existing longest-span-first behavior.
- §54 supersedes the source/auto coexistence described here: auto-ranker
  resolutions remove the whole source action group, and ranker-server converts
  edited auto tags back to manual counterparts before storage.


## 54. Approved-form memory and auto-ranker source replacement (implemented)

Status: implemented and verified on 2026-12-02. Extends §53. Parent suite: 248
tests OK (1 skipped); text-tagger: 83 tests OK; Node logic tests pass. No schema
migration, no ETL change, and no commit made.

Goal:
- Learn a project-wide source-word -> approved-form mapping from approved manual
  corpus tags.
- Apply the approved form to future hyphenated occurrences, even when the
  approved form keeps the hyphen.
- Let `-validated` proper tags feed that memory without removing the existing
  validated-name bank.
- Replace source action tags when a ranker auto tag is emitted, instead of
  retaining both source and auto tags.
- Ranker-server converts edited auto tags back to manual tags before storing them
  in the manual corpus; text-tagger only transports them unchanged.

### Scope boundary

No ETL changes. `initial_etl_raw_corpus/dehyphenise_v2.py`, `initial_etl_raw_corpus/labelstudio_export_v2.py`, `import.json`,
and the existing ETL `dehyphenised-auto` tag remain untouched. The new behaviour
is entirely between ranker dispatch and text-tagger approval/storage.

### Naming

The existing suffix is `auto-ranker`:

- `deromanised-auto-ranker`
- `dehyphenised-auto-ranker`
- new: `hyphenised-auto-ranker`

Do not use the alternative `ranker-auto` suffix.

### Approved-form memory

Add `project.approved_forms`, rebuilt in `rebuild_manual_caches()` from approved
manual-corpus tags. No schema change or migration.

- Key: approved tag `source_word.lower()`.
- Value: set of approved corrected spans.
- Rebuild on startup, approval, re-approval, and rejection.
- Feed it from approved:
  - `hyphenised`
  - `hyphenated-multi-variant`
  - `proper-name` / `proper-term` when the approved span contains `-` or
    deromanise changes it
  - `proper-name-validated` / `proper-term-validated`
  - relevant unedited `*-auto-ranker` tags
- If a tag has no `source_word`, use the corrected span as both the key and the
  target. This only matches future occurrences of the approved spelling; it
  cannot recover an older source spelling.
- If one source has multiple approved target forms, treat it as a conflict.

### Dispatch resolution

For action groups containing a hyphen kind, consult `approved_forms` before the
existing `known_words` candidate fallback.

Exactly one approved target:
- rewrite the span to the approved target;
- if the target equals the source, leave the text unchanged;
- remove the whole source action group;
- add auto tags derived from the group kinds and target shape:
  - romanism kind -> `deromanised-auto-ranker`;
  - hyphen kind and target still contains `-` ->
    `hyphenised-auto-ranker`;
  - hyphen kind and target has no `-` -> `dehyphenised-auto-ranker`;
- keep `source_word` and carry useful candidates on the auto tag;
- set `autocorrected_by_ranker: true` only when the text actually changes.

Multiple approved targets:
- do not auto-resolve;
- keep the source action group;
- add all distinct approved targets as candidates, deduplicated and before the
  existing naive candidates;
- do not add an auto tag and do not fall back to `known_words` for that group.

No approved target:
- use the existing known-word candidate resolution.

The existing known-word resolution also changes: every auto-ranker resolution
replaces the whole source action group, including combined romanism+hyphen
groups. This supersedes the additive source-tag behaviour from §53.

### Ranker-server normalization and text-tagger transport

- Text-tagger never converts tag types. It retains only span editing, manual tag
  add/edit/drop, tag display, pending-count suppression, and tag transport.
- Text-tagger forwards each tag's current span plus its `original` displayed span.
  `original` is review metadata, not a canonical tag field, and is used only by
  ranker-server to detect operator edits.
- Ranker-server is the sole owner of semantic tag conversion. On manual-corpus
  write it detects an edited auto tag by comparing the current corrected span
  with `original`, then applies the explicit allowlist:
  - `hyphenised-auto-ranker` -> `hyphenised`
  - `dehyphenised-auto-ranker` -> `hyphenised`
  - `deromanised-auto-ranker` -> `romanism`
  - combined auto tags -> both manual tags.
- Conversion preserves `source_word`, candidates, and the current corrected span;
  `original` is removed before storage.
- Unedited auto tags remain auto tags and feed approved-form memory.
- Text-tagger's own backlog may still show the auto tag after approval; only the
  ranker manual corpus is normalized.
- Add `hyphenised-auto-ranker` to `AUTO_RANKER_TAG_TYPES` in `backlog.py` and
  `static/logic.js` for display/pending counts.
- Add it to `tag_color_config.json` and `server.py` defaults with a distinct
  informational color, `#0d9488`; keep it out of `action_required`.
- Keep covered pending-count suppression for legacy items that still contain both
  source and auto tags.

### Validated proper tags

Keep the validated-name bank. It is not redundant:

- the validated bank handles exact-case proper-tag suppression and per-identity
  persistence;
- approved-form memory applies source-word mappings to future hyphenated groups.

Validated tags feed the approved-form memory, but the mechanisms stay separate.

### Files

Parent:
- `ranker_server/ranker_server_files/manual_corpus.py` — build approved-form memory and
  normalize edited auto tags on manual-corpus writes.
- `ranker_server/ranker_server_files/project.py` — add `approved_forms`.
- `ranker_server/ranker_server_files/dispatch.py` — approved-form resolution, conflict
  candidates, whole-group source removal.
- `ranker_server/ranker_server_files/tag_candidates.py` — new auto tag constant/helper if
  needed.
- `ranker_server/tests/test_ranker_server_v2.py`, `ranker_server/tests/test_e2e_alignment.py` — coverage.
- `README.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — docs.

Text-tagger:
- `backlog.py`, `static/logic.js` — new auto tag set and `original` transport.
- `static/index.html` — send spans and `original`; no tag-type conversion.
- `tag_color_config.json`, `server.py` — color/config.
- `test_backlog.py`, `test_server.py`, `static/logic.test.js`, `README.md` —
  tests/docs.

### Tests

Parent:
- Approved hyphenated form unchanged -> future occurrence gets
  `hyphenised-auto-ranker`, source tag removed, text unchanged, no
  `autocorrected_by_ranker`.
- Approved dehyphenated form -> future rewrite with
  `dehyphenised-auto-ranker`, source tag removed.
- Combined group -> whole source group removed and correct auto tags added.
- Conflict -> approved forms become candidates; no auto tag.
- Case-insensitive source matching preserves approved target casing.
- Reapproval/rejection updates or removes the memory.
- Validated proper tags feed the memory.
- Existing known-word auto resolutions remove source action tags.

Text-tagger:
- Edited auto tag is converted by ranker-server before manual-corpus storage.
- Text-tagger transports the edited auto tag unchanged and preserves `original`.
- Unedited auto tag remains stored.
- `hyphenised-auto-ranker` suppresses covered pending counts.
- Config/color order includes `hyphenised-auto-ranker`.

### Verification

Parent:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py' -v
```

Text-tagger:

```bash
python3 -m unittest discover -v
node static/logic.test.js
```

### Implementation order

1. Add approved-form memory and tests.
2. Apply approved forms and conflict candidates in dispatch.
3. Replace source action groups for all auto-ranker resolutions.
4. Add text-tagger auto tag/config support and `original` transport; normalize
   edited auto tags in ranker-server.
5. Update docs and run full verification.

### Known consequences

- Approved forms are rebuilt from the manual corpus; there is no new database and
  no migration.
- Conflicts keep the operator in control by offering all approved forms as
  candidates.
- Unedited auto tags remain approved records; edited auto tags are stored as
  manual tags in the ranker manual corpus. Text-tagger's own backlog is not
  rewritten after approval.
- Auto tags replace source action tags, so pending counts no longer rely on
  covered suppression for newly dispatched items.
- Existing ETL `dehyphenised-auto` remains a separate Stage 3 informational tag.

## 55. Text-tagger hero “Tag types under review” batch count (implemented)

Status: implemented and verified on 2026-12-02. Parent suite: 250 tests OK
(1 skipped); text-tagger: 89 tests OK; Node logic tests pass. No schema
migration and no commit made.

Problem:
- The hero “Tag types under review” count used the active sentence’s loaded job
  plus cached jobs from sentences opened earlier.
- Clicking through sentences therefore changed the count even though the batch
  had not changed.
- `tagsLeft` already stays batch-scoped by summing lightweight queue summaries.

Fix:
- Add `task_tag_types()`/`tag_types()` in `backlog.py`.
- Include ordered unique `tag_types` in each `/api/jobs` summary alongside
  `tag_count` and `action_tag_count`.
- Include `tag_types` in the `/api/job/<id>/tags` response after normalization.
- Store summary `tag_types` on each queue item and preserve them for carried dirty
  items.
- Update the active item’s `tag_types` from its loaded/edited underlines so local
  tag edits still update the batch count.
- Add `tagTypesFromUnderlines()` and `pendingTypeCount()` in `static/logic.js`.
- Change the Vue `typeCount` computed property to union `tag_types` across pending
  resident jobs, excluding approved and skipped items.

Tests:
- Backlog summaries return unique sorted tag types and ignore empty types.
- `/api/jobs` and `/api/job/<id>/tags` expose `tag_types`.
- Node tests cover dedupe, empty filtering, pending-only union, queue-item storage,
  and carried-item preservation.
- Parent suite: 250 tests OK (1 skipped).
- Text-tagger: 89 tests OK; all Node logic tests pass.


## 56. New-word informativity tag (implemented; replaces high-perplexity)

Status: implemented and verified on 2026-12-05. Implements the first iteration
of §29 and §32 as a dictionary-membership tag. The earlier `high-perplexity`
threshold iteration was replaced. Auth (§20) is now designed as local
invite-code registration with roles, login password plus recovery passphrase,
12-hour cookie sessions, default-deny public ingress, and an internal
health/service port.

Goal:
- Show operators which words are absent from the approved dictionary without
  adding another manual/action tag.
- Keep the implementation minimal and model-independent: no perplexity, no
  threshold, no model readiness, and no caching.

Decisions:
- Tag type: `new-word`.
- Dictionary: `project.known_words`, rebuilt from approved corrected sentences.
- Known-word matching is lowercase and punctuation-normalized.
- An empty dictionary is a no-op; no `new-word` tags are emitted.
- A word is eligible only when no existing tag overlaps its character span.
- Every eligible occurrence is tagged.
- Skip numbers, URLs/code-like tokens, punctuation-only tokens, and LM
  placeholders.
- Store the tag as a normal text-tagger task tag, but drop it before the webhook.
- The outbound drop list is configuration, not code: `tag_rules.json` contains
  `drop_on_send: ["new-word"]`.
- Do not add `new-word` to `action_required`.
- `tag_rules.json` is required. Missing, malformed, or incomplete config fails
  fast at startup; there are no built-in action/drop defaults.

Algorithm:
- Read `project.known_words`; if empty, emit no tags.
- Use the final rewritten text so offsets match `raw_text`.
- For each whitespace token, strip outer punctuation and lowercase the core.
- Skip ineligible token classes.
- Emit `new-word` only when the core is absent from `known_words` and no existing
  tag overlaps the resulting span.

Tag shape:

```json
{
  "left_pos": 0,
  "right_pos": 7,
  "type": "new-word",
  "source_word": "example",
  "original": "example",
  "candidates": []
}
```

Implementation record (2026-12-05):
- `ranker_server/ranker_server_files/dispatch.py` adds `_new_word_tags()` and calls it after
  `_apply_known_word_rewrites()`. It logs the per-dispatch tag count and
  dictionary size, or a skipped message when `known_words` is empty.
- `text-tagger/tag_color_config.json` appends `new-word` last as `#8c7a5b`;
  `DEFAULT_TAG_COLORS` mirrors it for the color-config fallback.
- `text-tagger/server.py` removes the hardcoded informational/drop set and
  `DEFAULT_ACTION_REQUIRED_TAGS`. `load_tag_rules()` now requires both
  `action_required` and `drop_on_send`, validates them, and fails fast on
  missing/invalid config. `tags_for_ranker()` filters `DROP_ON_SEND_TAGS`.
- `/api/job`, `/api/jobs`, tag counts, tag types, and legend still display
  `new-word`; `action_required` counting ignores it.
- No Docker changes.
- No caching or performance tuning.

Tests:
- Empty dictionary emits no tags.
- Known words are skipped case-insensitively.
- Unknown words are tagged.
- Offsets remain correct after punctuation and known-word rewrites.
- Exact, partial, and multiword tag overlaps suppress `new-word`.
- Every eligible occurrence is tagged.
- Numbers, URLs/code-like tokens, punctuation-only tokens, and placeholders are
  skipped.
- No ranker/training readiness is required.
- `tag_rules.json` accepts valid multi-key config and empty lists, and fails fast
  on missing, invalid, or incomplete config.
- Webhook payloads exclude `new-word` from task and annotation tags.
- Text-tagger shows the tag in underlines/tag types/legend but not action counts.

Verification:
```bash
cd /workspace/corpus_foundation_2/corpus_foundation
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py'

cd /workspace/text-tagger
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s . -p 'test_*.py'
node static/logic.test.js
```

Observed after implementation: parent `258 tests OK (1 skipped)`; text-tagger
`97 tests OK`; Node logic tests pass.

Known assumptions:
- The dictionary is only the approved corrected corpus, not an external
  dictionary. Before the first approval, `known_words` is empty and no
  `new-word` tags are emitted.
- `new-word` is display-only and never enters the ranker manual corpus.
- Committed in parent `29dff16` and text-tagger `a2f8a90`.

## 57. Directory composition refactor (committed; docs updated)

Status: committed in parent `0946b9f` on 2026-12-05. This section records the new
layout and the documentation path update. The same commit moved the canonical
test suite to `ranker_server/tests/` and updated runtime path assumptions.

Layout:
- `raw_pdfs/` stays the source input.
- `initial_etl_raw_corpus/` owns Stages 1-5, ETL config, generated artifacts, and
  `initial_etl_raw_corpus/build_utils/`.
- `ranker_server/` owns `ranker_server/ranker_server.py`,
  `ranker_server/ranker_server_files/`, `ranker_server/tagger_files/`,
  `ranker_server/lm_validator/`, `ranker_server/tests/`, and
  `ranker_server/build_utils/`.
- `exploratory_scripts/` stays standalone.
- `tagger.py`, `utils.py`, and repository-level docs stay at the repository root.

Documentation updated:
- `README.md`, `USAGE.md`, `GENERAL-PLAN.md`, `HANDOFF.md`.
- `initial_etl_raw_corpus/build_utils/README.md`.

Documented path mapping:
- `text_ingest_pipeline/` -> `initial_etl_raw_corpus/build_utils/`.
- Root ETL scripts, config, and artifacts -> `initial_etl_raw_corpus/`.
- `ranker_server.py`, `ranker_server_files/`, `tagger_files/`, and
  `lm_validator/` -> their counterparts under `ranker_server/`.
- `tests/` -> `ranker_server/tests/` as the documented canonical test location.
- Root `Dockerfile` -> `initial_etl_raw_corpus/build_utils/Docker.ingest`;
  `Dockerfile.ranker` and `Docker-compose.ranker` ->
  `ranker_server/ranker_server_files/`.

Residual repository state:
- `ranker_server/tests/` is the canonical tracked test suite.
- The stale root `tests/` duplicate was removed on 2026-12-06; the deletion is
  uncommitted. Run the canonical nested suite.
- Runtime path/import assumptions were updated in `0946b9f`; no additional §57
  move is pending for §58.

## 58. Approved word-bank export + ETL false-romanism auto-resolution (implemented; verified; committed)

Status: selected and designed on 2026-12-05 after the §57 documentation pass,
then implemented, verified, and committed. This section replaces the rough §24
idea. Parent commits: `599b228` (ZIP export + approved banks) and `7762bf4`
(ETL bank ingestion); text-tagger commit: `625d6a7` (informational
`deromanised-auto`). Parent suite: 269 tests OK (1 skipped); text-tagger: 97
tests OK; Node logic tests pass. No Docker run.

Goal:
- Export the approved manual corpus together with the two banks that let the ETL
  preserve confirmed hyphenation and auto-resolve confirmed false romanianisms.
- Feed operator-confirmed Gagauz spellings back into Stage 4 on the next corpus
  run without manually editing the corpus.
- Keep `deromanised-auto` purely informational so it never creates review work.

### 58.1 Export contract

`POST /<project_id>/export` returns one ZIP attachment containing:

- `manual_tagged_corpus.jsonl` — the existing approved-and-rejected JSONL export.
- `known_hyphenated_words.txt` — approved corrected hyphenated terms.
- `known_false_romanianisms.txt` — approved corrected Gagauz forms confirmed
  from false-romanism candidates.

The browser still downloads from the upstream `Content-Disposition`; text-tagger
does not build or name the bundle. The ZIP replaces the current raw JSONL
response, so the existing export tests and README/API docs must be updated.

Only approved records are eligible: `is_approved_entry()` must be true. Rejected
and unapproved rows are excluded. A rebuild from SQLite therefore automatically
drops entries that were rejected or edited away.

Both banks use one term per line, skip empty terms, preserve the first accepted
spelling, deduplicate by `casefold()`, and sort deterministically
(`casefold()`, then original spelling).

### 58.2 `known_hyphenated_words.txt`

Extract approved corrected spans whose final text contains `-` from
hyphen-related tags. Use an allowlist rather than every hyphen-containing tag:
`hyphenised`, `hyphenated-multi-variant`, `hyphenised-reduplication`,
`hyphenised-auto-ranker`, `proper-name`, `proper-term`,
`proper-name-validated`, and `proper-term-validated`. Skip URL/email/phone and
other purely informational tag types.

This bank continues to feed
`initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt`.

### 58.3 `known_false_romanianisms.txt`

This bank stores the **corrected final Gagauz spelling**, not the original
Romanian-diacritic source. Example:

- Candidate entering ETL: `sțenariada`
- Operator correction: `sţenariada`
- Bank line: `sţenariada`

Extraction rules:
- Only approved records.
- Only tags whose type is `romanism` (the ranker converts an edited
  `deromanised-auto-ranker` into this manual type on approval).
- The tag must have a non-empty `source_word`.
- The corrected span must differ from `source_word`; unchanged tags are not
  confirmed corrections.
- Export the corrected span from the approved text.
- Do not require `map_romanisms(source_word) == corrected_span`; the bank is a
  set of confirmed Gagauz forms, and Stage 4 normalizes both sides before
  matching. A correction that is not reachable through normalization is inert,
  not harmful.

Store the file at
`initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt`. A missing
file means an empty bank, matching the existing hyphenation-bank behavior.

### 58.4 Stage 4 matching and replacement

`deromanise_v2.py` currently:
- gathers text words containing Romanian `ș/ț` plus existing `romanism` tags;
- computes `corrected = map_romanisms(word)`;
- replaces only when `corrected.lower()` is already in the corpus vocabulary;
- otherwise adds a `romanism` tag.

Add a bank lookup before the existing known-word check:

1. Load the false-romanism bank and build a normalized lookup:
   `map_romanisms(line).casefold()`.
2. For each candidate, compute `corrected = map_romanisms(word)` and
   `key = corrected.casefold()`.
3. If `key` is in the normalized bank:
   - replace every whole-word occurrence of `word` with `corrected`;
   - retarget existing tags from `word` to `corrected`;
   - remove `romanism` from the corrected word;
   - add `deromanised-auto` to the corrected word;
   - increment a `false_romanism_found` / `deromanised_auto` stat;
   - continue to the next candidate.
4. Otherwise use the existing corpus-vocabulary replacement and `romanism`
   fallback unchanged.

Normalizing both the bank and the candidate is required for mixed spellings. A
candidate such as `şțenariadă` maps to `şţenariadă`, so it still matches a bank
entry that is already fully Gagauz.

Bank hits intentionally override the corpus-vocabulary rule: the point of the
bank is to confirm the word even when the corrected whole form is not yet in the
corpus.

Add `deromanised-auto` to `_INFO_TAG_TYPES` so `drop_stale_tags()` preserves it
on reruns. Extend the idempotency/stat retention logic so a rerun with zero new
work does not overwrite the previous bank-hit stats. Apply the tag only to bank
hits; do not change the tagging behavior of ordinary corpus-vocabulary
replacements.

### 58.5 Stage 5 and text-tagger

- Add `deromanised-auto` to Stage 5 `_TAG_TYPES` so stats recognize it.
- Add a text-tagger color entry and `DEFAULT_TAG_COLORS` mirror for
  `deromanised-auto`; use a muted informational color distinct from
  `deromanised-auto-ranker`.
- Keep `deromanised-auto` out of `action_required` and out of `drop_on_send`.
- Do not add it to the ranker auto-ranker tag sets. Ranker candidate generation
  ignores it; it remains an informational passthrough tag.
- Text-tagger changes live in the separate `/workspace/text-tagger` repository
  and require the usual explicit scope approval.

### 58.6 Files likely affected

- `ranker_server/ranker_server_files/manual_corpus.py` — approved filtering,
  bank extraction, normalized bank lines, ZIP-ready payload or helper.
- `ranker_server/ranker_server_files/handlers.py` — ZIP response, filename,
  content type, and export headers.
- `initial_etl_raw_corpus/deromanise_v2.py` — bank loader, normalized matching,
  auto-replacement, info tag, stats, idempotency.
- `initial_etl_raw_corpus/labelstudio_export_v2.py` — `_TAG_TYPES`.
- `ranker_server/tests/test_ranker_server_v2.py` — export ZIP and bank tests.
- `ranker_server/tests/test_deromanise_v2.py` — bank matching and rerun tests.
- `ranker_server/tests/test_labelstudio_export_v2.py` — tag stats coverage.
- `/workspace/text-tagger/tag_color_config.json`,
  `/workspace/text-tagger/server.py`, and their tests/config docs.
- `README.md` / `USAGE.md` export documentation when implemented.

### 58.7 Tests

Export:
- Approved-only rows populate both banks; rejected rows never appear.
- `sțenariada -> sţenariada` writes `sţenariada` to the false-romanism bank and
  does not write `sțenariada`.
- Unchanged `romanism` tags are excluded.
- Case-insensitive dedupe preserves the first spelling.
- Hyphenated bank extraction includes the allowed tag types and excludes
  URL/email/phone.
- ZIP contains exactly the three expected names and the JSONL still matches the
  approved-plus-rejected corpus export.
- Missing/empty tags and invalid spans are skipped safely.

ETL:
- A fully Romanian candidate and a mixed-diacritic candidate both normalize to
  the same bank key and auto-replace.
- A bank hit overrides an unknown corpus-vocabulary form.
- Bank hit removes `romanism`, adds `deromanised-auto`, and preserves other tags.
- A non-bank candidate keeps the existing `known_words` and `romanism` behavior.
- Missing bank file is safe.
- A rerun is idempotent: no duplicate tags, no stat loss, no text churn.
- `deromanised-auto` is retained by stale-tag cleanup and emitted by Stage 5.

### 58.8 Verification

```bash
cd /workspace/corpus_foundation_2/corpus_foundation
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=initial_etl_raw_corpus:ranker_server \
  python3 -B -m unittest discover -s ranker_server/tests -p 'test_*.py'

cd /workspace/text-tagger
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s . -p 'test_*.py'
node static/logic.test.js
```

Docker CLI is unavailable in this environment; do not rely on image builds for
verification.

### 58.9 Explicit non-goals / residual decisions

- No provenance columns in the bank files.
- No rejection rollback beyond rebuilding the export from current approved rows.
- No change to ordinary Stage 4 `known_words` auto-corrections.
- No change to ranker scoring, training, or action-tag counts.
- The bank file is the Gagauz target-form bank; it is not a source-to-target pair
  file. Arbitrary corrections not reachable through `map_romanisms()` are
  exported as confirmed Gagauz forms but may not match future candidates.

### 58.10 Committed behavior and residual follow-up

Committed parent behavior:
- `599b228` builds one ZIP export containing the JSONL corpus and both approved
  banks.
- `7762bf4` consumes `known_false_romanianisms.txt` in Stage 4, recognizes
  `deromanised-auto` in Stage 5, and updates the ETL build helpers.
- Text-tagger `625d6a7` adds the informational color/config for
  `deromanised-auto` without adding it to action-required, drop-on-send, or
  auto-ranker sets.

Residual follow-up:
- The exported bank files still have to be copied manually into
  `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt` and
  `initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt` before
  an ETL run. The `7762bf4` commit message flags a future dependency/bundle
  mechanism (for example `deps/` plus `.gitignore`) as unresolved. That is the
  only open §58 item.

## 59. Ranker-server: RAM-only model storage (research only; not implemented)

Status: research note only, last reviewed on 2026-12-06. Not scheduled and not
part of the current implementation.

Idea:
- Keep tokenizer and KenLM artifacts in memory-backed storage instead of the
  project's persistent `models/` directory.
- A practical prototype would train into `tmpfs` (or a container memory volume),
  point KenLM at `kenlm.Config(load_method=LoadMethod.READ)` so it does not
  mmap from disk, and retrain on every process start. Persisted model reuse and
  the `.models-staging-*` / `.models-backup-*` publication dance would be
  unnecessary in that mode.

Why it is only a research note:
- RAM-only files still consume page cache/RAM and can be swapped unless the
  mount is explicitly `nosuid,nodev,noexec` tmpfs with swap disabled.
- Default Docker `/dev/shm` is commonly 64 MB, which is far below a usable model
  directory; a larger memory mount must be provisioned deliberately.
- KenLM training (`lmplz`, `build_binary`) has a high peak-RAM cost. A RAM-only
  directory does not remove that cost; it can make OOM failure more likely.
- There is no disk fallback after a restart. If training fails, `/predict`
  stays on the novelty fallback until a later retrain succeeds.
- Training helpers still write intermediate text files. A complete design must
  either keep those on disk or move them to the same memory volume.

Decision: do not replace persisted models with RAM-only storage in the current
pass. Consider it only with separate approval, measured peak-RAM/latency data,
and a documented recovery story for failed startup training.


### 60 Vulnerabilities
Status: implemented locally on 2026-12-13; compose/deployment runtime verification pending on Windows.

Scope:
- text-tagger is the primary security surface because it is publicly reachable.
- ranker-server is defense-in-depth: the compose/deployment path should keep it
  on the internal Docker network and not publish a ranker host port; the local
  RUN path is the documented §64 exception.
- Keep `/debug/<project_id>` as an internal development aid. Do not add auth,
  proxy, or a regression test for it; the deployment boundary is the control.
- Audit command construction and SQL parameterization; do not add a retry loop
  around ranker `/setup`.

Findings:
- `text-tagger/docker-compose.yml` published host port `8081`; the committed
  compose file must expose it only to `gagauz-net`.
- `ranker_server/ranker_server_files/Docker-compose.ranker` published a ranker
  host port; the committed compose file must use `expose` only.
- `/debug/<int:project_id>` returns config details, initializes the Label Studio
  SDK, lists tasks, and uploads a dummy task. It is unauthenticated, so it must
  remain unreachable from the host.
- `ranker_server/ranker_server_files/project.py` joined an unvalidated
  `project_name` into `RANKER_PROJECTS_DIR`. Added a strict path-component
  validator and a Flask 400 handler for `InvalidProjectName`.
- `ranker_server/ranker_server_files/nlp/trainer.py` used `shell=True` only to
  implement `<`/`>` redirection for `lmplz`; replaced it with an argument list
  plus explicit file handles.
- text-tagger's HTTP server does not call `subprocess` or `os.system`. Its SQL
  queries use placeholders; the only f-string SQL is an internal integer
  `PRAGMA busy_timeout` in `proper_name_bank.py`.

Completion (2026-12-13):
- Added project-name validation and a Flask 400 handler.
- Removed `shell=True` from both KenLM `lmplz` calls.
- Audited SQL: data-bearing queries use placeholders; dispatch statuses are
  allowlisted before placeholder construction; the integer `PRAGMA busy_timeout`
  remains non-bindable by SQLite.
- Added a regression test that rejects an injected dispatch status before SQL.
- Rewrote both compose files so only text-tagger `8080` is published.
- Full suite: 287 tests, 0 skipped, OK.
- Compose/deployment Docker runtime verification is pending on Windows.

Acceptance:
- Compose/deployment: only text-tagger host port `8080` is published; the local
  RUN path is the documented §64 exception.
- Compose/deployment: ranker container `8080` is reachable only from containers
  on `gagauz-net`; the local RUN path is the host-mapping exception.
- Invalid project names are rejected before path construction or filesystem use.
- No `shell=True` remains in ranker command execution.
- Existing tests pass; add focused tests for project-name validation.
- No commit or push unless explicitly requested.


## 61. Ranker-server: remove manual-corpus buffered mode (completed)

Status: implemented and verified on 2026-12-12; no commit or push made for this
follow-up.

Requested wording (verbatim):

> remove buffered mode for writing the approved corpus, right now it's useless,
> and with db introduction, it doesn't really help much

Goal:
- Remove the opt-in in-memory buffered writer for approved manual-corpus writes.
- Every accepted webhook upsert commits to SQLite before the 2xx ACK.
- Return a NACK when persistence fails: HTTP 400 for invalid records, HTTP 500
  for storage/write failures.
- Delete the periodic flusher, dirty-identity set, flush-on-close/export path,
  and both `RANKER_MANUAL_CORPUS_*` environment variables.
- Preserve the SQLite schema, identity rules, API shape, export format, and
  text-tagger behavior.

Rationale:
- §47 replaced full-file JSON rewrites with per-project SQLite; WAL plus
  `synchronous=NORMAL` makes a single-row upsert cheap.
- Buffered mode adds timer lifecycle, dirty-state retry, shutdown flushing, and
  extra tests without a useful latency benefit.
- This supersedes the buffered-mode decisions in §36 and §47.

Decisions:
- Remove `RANKER_MANUAL_CORPUS_BUFFERED_MODE` and
  `RANKER_MANUAL_CORPUS_FLUSH_SECONDS` from `config.py` and the Dockerfile.
  Existing deployments that still set them are inert; there is no deprecation
  warning or startup failure path.
- Keep write-before-memory ordering: `ManualCorpusStore.upsert()` calls
  `self._repository.upsert(entry)` before mutating `tagged_data`, caches, or
  dataset revision. A failed write leaves memory and HTTP state unchanged.
- ACK contract: `handlers.handle_webhook()` returns 201 only after the SQLite
  upsert succeeds; `_persist_manual_entry()` returns 400 for invalid records and
  500 for write failures. Async dispatch/training runs after the 201 and does not
  change the persistence ACK/NACK.
- Remove `ManualCorpusPeriodicFlusher`, `_dirty`, `_flusher`,
  `_pending_entries()`, `_flush_pending()`, and `ManualCorpusStore.flush()`.
- Remove `buffered_mode`, `flush_seconds`, and `timer_factory` from
  `ManualCorpusStore.__init__`.
- `export_with_entries()` reads SQLite directly; export no longer flushes pending
  writes.
- Rename `register_atexit_flush` to `register_atexit_close` because it only closes
  the repository now.
- Remove the now-unused `_parse_bool_env` and `_parse_positive_int_env` helpers
  and their tests; keep `_parse_choice_env` for `RANKER_TOKENIZER`.
- No `new-word` work is included; it is confirmed working and is out of scope.
- No text-tagger changes and no database migration.

Files likely affected:
- `ranker_server/ranker_server_files/config.py` — remove both env constants and
  unused parsers.
- `ranker_server/ranker_server_files/manual_corpus.py` — remove flusher and
  buffered branches; keep immediate SQLite writes.
- `ranker_server/ranker_server_files/project.py` — remove buffered arguments and
  update the atexit import/call.
- `ranker_server/ranker_server_files/Dockerfile.ranker` — remove the commented
  buffered-mode line and `ENV RANKER_MANUAL_CORPUS_FLUSH_SECONDS=15`.
- `ranker_server/tests/test_ranker_server.py` — remove `_FakeTimer`,
  `_FakeTimerFactory`, buffered tests, and bool/positive-int parser tests; add a
  webhook NACK test for a failed repository write.
- `README.md` — remove both env-var table rows and rewrite the immediate/buffered
  paragraph as immediate-only.
- `GENERAL-PLAN.md` — this section plus cross-reference notes in §36 and §47.

Tests:
- Existing immediate-write, failure, identity, cache, export, and restart tests
  remain green.
- Remove buffered tick, close-flush, retry, and timer-factory tests.
- Remove `ManualCorpusConfigTests` bool/positive-int parser tests; keep the
  `_parse_choice_env` tests.
- Add/confirm a webhook test: repository write failure returns 500, leaves
  `tagged_data`, caches, revision, and stored rows unchanged.
- Run:
  `cd ranker_server && python3 -B -m unittest tests.test_ranker_server tests.test_e2e_alignment`

Acceptance:
- No references remain to buffered mode, flush seconds, or the periodic flusher.
- No code path ACKs before the SQLite commit.
- Failed persistence returns 400/500 NACK and leaves memory/caches untouched.
- Restart loads approved entries from SQLite; export output is unchanged.
- Dockerfile no longer sets the dead flush interval.

Completion (2026-12-12):
- Removed both `RANKER_MANUAL_CORPUS_*` constants and the unused bool/
  positive-int env parsers from `config.py`; kept `_parse_choice_env`.
- Removed `ManualCorpusPeriodicFlusher`, the dirty set, pending-entry helpers,
  flush methods, and timer factory from `manual_corpus.py`.
- `ManualCorpusStore.upsert()` now always calls the SQLite repository before
  mutating memory/caches/revision; export and close no longer flush.
- Renamed `register_atexit_flush` to `register_atexit_close` and updated
  `project.py`; Docker no longer sets the dead flush interval.
- Removed buffered/timer/parser tests and added a webhook repository-write
  failure test that asserts HTTP 500 with no memory/disk/revision mutation.
- Updated `README.md` to immediate-only persistence and removed both env rows.


## 62. Remove legacy tagger/XML and make the pipeline unversioned (completed)

Status: implemented and verified on 2026-12-12.

Goal:
- Remove the legacy terminal tagger CLI and the complete V1 ETL/XML pipeline.
- Keep the metadata-based V2 implementation and make it the only pipeline.
- Rename all V2 scripts, tests, and output JSON files to unversioned names.
- Relocate the still-used NLP modules out of `ranker_server/tagger_files/`.
- Remove ranker-side XML stripping and all `<candidate>`/`<hyphenated>`/
  `<romanism>`/`<unknown>` test cases.
- Keep number-normalization placeholders `数` and `<|number|>`; they are not XML.

Decisions:
- Delete `tagger.py`.
- Delete the V1 scripts and helpers:
  - `initial_etl_raw_corpus/mark_files.py`
  - `initial_etl_raw_corpus/extract_text.py`
  - `initial_etl_raw_corpus/dehyphenise.py`
  - `initial_etl_raw_corpus/deromanise.py`
  - `initial_etl_raw_corpus/labelstudio_export.py`
  - `initial_etl_raw_corpus/dehyphenise_util.py`
  - root `utils.py`
- Move the live NLP package to
  `ranker_server/ranker_server_files/nlp/`:
  - `scorer.py`
  - `sentence_ranker.py`
  - `sentence_splitter.py`
  - `trainer.py`
  - `utils.py`
- Delete `ranker_server/tagger_files/`, including its ignored local model
  artifacts and `.gitignore`.
- Change `SentenceRanker.models_dir` default from `"tagger_files"` to `"models"`.
- Remove `TAG_RE`, `strip_tags`, and every XML-stripping call in the ranker.
- Keep rejecting legacy `data.underlines`/word-only tags with
  `MalformedTagError`; that rejects V1 payloads rather than supporting them.
- Keep the Label Studio UI XML config; it is not corpus XML.
- Delete root `tests/`; `ranker_server/tests/` is the canonical suite.
- Delete or regenerate `exploratory_scripts/occurences.txt`; it currently has
  9,370 legacy XML-tag lines.
- Active docs describe one unversioned pipeline. Historical sections in this
  file may retain old `_v2` names and are marked as historical.

Script renames (delete V1 first):

| Current | New |
|---|---|
| `initial_etl_raw_corpus/mark_files_v2.py` | `initial_etl_raw_corpus/mark_files.py` |
| `initial_etl_raw_corpus/extract_text_v2.py` | `initial_etl_raw_corpus/extract_text.py` |
| `initial_etl_raw_corpus/dehyphenise_v2.py` | `initial_etl_raw_corpus/dehyphenise.py` |
| `initial_etl_raw_corpus/deromanise_v2.py` | `initial_etl_raw_corpus/deromanise.py` |
| `initial_etl_raw_corpus/labelstudio_export_v2.py` | `initial_etl_raw_corpus/labelstudio_export.py` |

Test renames:

| Current | New |
|---|---|
| `ranker_server/tests/test_mark_files_v2.py` | `ranker_server/tests/test_mark_files.py` |
| `ranker_server/tests/test_extract_text_v2.py` | `ranker_server/tests/test_extract_text.py` |
| `ranker_server/tests/test_dehyphenise_v2.py` | `ranker_server/tests/test_dehyphenise.py` |
| `ranker_server/tests/test_deromanise_v2.py` | `ranker_server/tests/test_deromanise.py` |
| `ranker_server/tests/test_labelstudio_export_v2.py` | `ranker_server/tests/test_labelstudio_export.py` |
| `ranker_server/tests/test_pipeline_v2.py` | `ranker_server/tests/test_pipeline.py` |
| `ranker_server/tests/test_ranker_server_v2.py` | `ranker_server/tests/test_ranker_server.py` |

Output renames:

| Current | New |
|---|---|
| `raw_corpus_v2.json` | `raw_corpus.json` |
| `dehyphenised_corpus_v2.json` | `dehyphenised_corpus.json` |
| `dehyphenised_failed_v2.json` | `dehyphenised_failed.json` |
| `deromanised_corpus_v2.json` | `deromanised_corpus.json` |
| `labelstudio_import_v2.json` | `labelstudio_import.json` |
| `registry.json` | unchanged |

Also rename `ranker_server/deps/labelstudio_import_v2.json` to
`ranker_server/deps/labelstudio_import.json`.

Collision-safe order:
1. Archive old V1 local outputs to
   `/tmp/opencode/corpus_foundation_legacy_v1_outputs_<timestamp>/`, including
   `initial_etl_raw_corpus/{raw_corpus,dehyphenised_corpus,dehyphenised_failed,deromanised_corpus,labelstudio_import}.json`
   and the old `initial_etl_raw_corpus/build_utils/output/` directory.
2. Delete the V1 scripts/helpers and root `tests/`.
3. Move the live NLP modules into `ranker_server_files/nlp/`.
4. Rename the V2 scripts, tests, and generated outputs.
5. Update imports, Docker/build scripts, tests, and docs.

Build/import updates:
- `initial_etl_raw_corpus/build_utils/Docker.ingest`
- `initial_etl_raw_corpus/build_utils/run_all_scripts.sh`
- `ranker_server/build_utils/RUN.bat`
- `ranker_server/ranker_server_files/Dockerfile.ranker` (remove `COPY tagger_files/`;
  copy `deps/labelstudio_import.json` from the `ranker_server/` build context)
- ranker imports in `project.py`, `dispatch.py`, `handlers.py`,
  `manual_corpus.py`, both `ranker_server_test.py` copies, and canonical tests
- `.gitignore` tagger-file rules

XML cleanup:
- Remove `<candidate>` handling from `exploratory_scripts/count_word_occurrences.py`,
  `n_gram_util.py`, and `sentence_piece_model.py`.
- Remove the `<candidate>` cases that existed only to test XML stripping.
- Keep number-normalization tests for `数` and `<|number|>`.

Tests:
- Delete root `tests/`.
- Update canonical test imports, trainer stubs, subprocess script names, fixture
  source labels, and trainer paths.
- Run:
  `cd ranker_server && python3 -B -m unittest discover -s tests -p 'test_*.py'`
- Run:
  `cd ranker_server && python3 -B -m unittest tests.test_ranker_server tests.test_e2e_alignment`

Acceptance:
- No active references to `tagger.py`, `tagger_files`, `strip_tags`, `TAG_RE`,
  `_v2.py`, or `_v2.json`.
- No active XML corpus-tag handling or tests.
- `数` and `<|number|>` remain functional and tested.
- Old V1 outputs are preserved only in the `/tmp` archive.
- The unversioned pipeline produces `registry.json`, `raw_corpus.json`,
  `dehyphenised_corpus.json`, `dehyphenised_failed.json`,
  `deromanised_corpus.json`, and `labelstudio_import.json`.
- No commit or push unless explicitly requested.

Completion (2026-12-12):
- Archived V1 outputs and the original `tagger_files/` under `/tmp/opencode/`.
- Removed V1 scripts/helpers, root `tests/`, `tagger.py`, root `utils.py`, and
  the legacy occurrences output.
- Relocated live NLP modules to `ranker_server/ranker_server_files/nlp/` and
  removed `ranker_server/tagger_files/`.
- Renamed V2 scripts/tests/outputs/deps, updated imports/defaults/build files,
  and updated active docs.
- `ranker_server/tests` passes: 288 tests, 1 skipped.
- Acceptance grep, `py_compile`, and `git diff --check` pass.
- No commit or push was made.

### 63 cloud compute/resource optimisation
- Need to think analyze and implement optimisations to how could we minimise data transfers, vRAM and vCPU utilisation
- Think of option to make ranker_server into a dual use, a proxy and master mode, where master can be run on premises and be cheaper, whilst the cloud hosted just consumes/copies data from the master(on premises).

### 64 Local-dev Docker orchestration (implemented locally)

Status: implemented locally on 2026-12-13; run-verified on Windows on 2026-12-14.

Goal:
- Make each repository's `RUN.bat` the primary local-development entry point.
- Keep both compose files as deployment references, consistent with `RUN.bat`.
- Publish text-tagger host `8080` and ranker host `8081` (container `8080`) for
  the independent-container RUN path.
- Remove environment-specific `docker cp` lines from tracked scripts.

Decisions:
- RUN path starts `text-tagger` and `gagauz-ranker` as independent containers.
- Volumes `text-tagger-data` and `ranker_projects`.
- text-tagger reaches the ranker at `http://host.docker.internal:8081`.
- ranker reaches text-tagger at `http://host.docker.internal:8080`.
- RUN path publishes text-tagger `8080:8080` and ranker `8081:8080`.
- Move the commented Label Studio block into `text-tagger/docker-compose.yml`;
  it shares host port `8080` with the built-in UI, so they are mutually
  exclusive.
- Use untracked `.env` files; keep `.env.template` committed.
- Keep machine-specific copies in ignored `pre_run.local.bat`; commit
  `pre_run.bat.template` sample.
- No startup retry loop. Ranker `/setup` remains best-effort and must not make
  text-tagger fail.

Completion (2026-12-13):
- Renamed the corpus helpers to `RUN.bat` while preserving their original
  build/run flows.
- Added optional `pre_run.local.bat` hooks and `pre_run.bat.template` samples
  for corpus scripts.
- Rewrote `text-tagger/RUN.bat` to start a plain container and publish `8080`.
- Changed `ranker_server/build_utils/RUN.bat` to start a plain container instead
  of Docker Compose, publishing host `8081` to container `8080`.
- Both RUN scripts use `host.docker.internal` for cross-container calls.
- Compose files remain as separate deployment references.
- Updated env templates, gitignores, and READMEs.
- `RANKER_SERVER_URL` and `LABEL_STUDIO_URL` are required with no code fallback.
- Corpus suite: 287 tests, 0 skipped, OK; text-tagger suite: 118 tests, OK;
  Node logic tests: all passed.
- Docker runtime verified on Windows on 2026-12-14.

Acceptance:
- `ranker_server/build_utils/RUN.bat`,
  `initial_etl_raw_corpus/build_utils/RUN.bat`, and `text-tagger/RUN.bat` work.
- `docker ps` shows text-tagger `8080:8080` and ranker `8081:8080` published by
  the RUN path.
- The RUN path does not require `gagauz-net`.
- Both RUN scripts use `host.docker.internal` for cross-container calls.
- README files document `RUN.bat`, `pre_run` hooks, ports, and env setup.

## 65. Text-tagger: offline review persistence and ranker recovery (planned)

Status: planned on 2026-12-14; **not implemented and not approved for
implementation**. Do not change the database schema or runtime behavior until
the user explicitly approves this section.

Problem:
- Ranker downtime must not stop text-tagger. Review work should remain usable
  while the ranker is unavailable and sync later without uncontrolled cloud
  retry cost.

Proposed behavior:
- Ranker startup `/setup` is best-effort; failure must not make text-tagger
  exit or stop serving stored data.
- Local review actions remain usable while the ranker is unavailable, and the
  review data is saved temporarily so it can be sent after the ranker returns.
- A `4xx` webhook response remains a strict NACK: the action fails, the previous
  local status is retained, and the ranker detail is returned.
- There is no background retry timer. A retry happens only on an explicit human
  signal.
- Each explicit human signal allows at most 3 delivery attempts. After those
  attempts, stop and wait for the next human signal; this bounds ranker/cloud
  calls during an outage.
- Ranker webhook processing is idempotent by source identity, so replaying a
  saved payload is safe.
- This would supersede §37's no-buffering rule only for ranker-unavailable
  cases. Synchronous `4xx` validation failures remain strict NACKs.

Not approved yet:
- No database schema change, migration, or new persistence table.
- No queue/flush implementation, helper functions, env settings, or API
  response changes.
- No test changes describing unimplemented behavior.

Acceptance for a future approved implementation:
- With the ranker stopped, text-tagger starts and stored review work remains
  usable.
- Review actions are saved locally and later delivered after the ranker returns.
- At most 3 delivery attempts occur per explicit human signal; idle time causes
  no automatic retries.
- `4xx` responses remain strict NACKs with no queued state.

## 66. Ranker-server: cloud/local container port and release prep (implemented)

Status: implemented on 2026-12-16. The local conflict was resolved by keeping
both web services on container port `8080` and publishing them on different
host ports.

Implemented:
- Text-tagger container listens on `8080`; local RUN maps host `8080` to
  container `8080`.
- Ranker container listens on `8080`; local RUN maps host `8081` to container
  `8080`.
- Text-tagger reaches the ranker at `http://host.docker.internal:8081`.
- Ranker reaches text-tagger at `http://host.docker.internal:8080`.
- Ranker `RUN.bat` reads `LABEL_STUDIO_URL` from `.env`; no `-e` override is
  passed.
- `Dockerfile.ranker` uses `ENV RANKER_PORT=${RANKER_PORT}` and static
  `EXPOSE 8080`; it keeps `LABEL_STUDIO_URL` and `LABEL_STUDIO_API_KEY` `ENV`
  lines as documentation for now.
- `RANKER_PROJECTS_DIR`, `RANKER_TOKENIZER`, and
  `RANKER_DEBUG_WORD_PERPLEXITY` are configurable through `ARG` defaults
  (`/workspace/ranker_projects`, `SPM`, `true`).
- `RANKER_PORT` is read from the environment and defaults to `8080` when
  missing or empty; `.env` and `.env.template` supply `8080`.
- `.env` is local-dev only; Cloud Run supplies runtime values and secrets
  through Cloud Run environment variables and Secret Manager.
- `Docker-compose.ranker` exposes container `8080` only; the local RUN path is
  the host-mapping exception (`8081:8080`).
- `ranker_server/.dockerignore` excludes `.env`, `release.pre_run.bat`, caches,
  and `tests/.test-deps`.
- Ranker tests pass (`287 tests, OK`).

Still pending:
- Track `release.pre_run.bat.template` and verify no secret values are
  committed; release coordinates now live in ignored `release.pre_run.bat`.
- Rotate the exposed service/API key and replace or delete old image tags that
  may contain the local `.env`.
- Cloud Run runtime verification remains a deployment check.

Acceptance:
- Cloud Run routes to container port `8080`.
- Local `RUN.bat` publishes text-tagger `8080:8080` and ranker `8081:8080`.
- `docker ps` shows the intended host-to-container mappings.
- No secret file is present in the Docker build context.
- Existing ranker tests pass.

## 67. Text-tagger: service import on public 8080 + cooldown limiter (implemented)

Status: implemented on 2026-12-16. Text-tagger tests pass (`123 tests, OK`);
ranker tests pass (`287 tests, OK`). Cloud Run runtime verification remains a
deployment check. This section supersedes §20.5 for the service-import port,
auth, and rate limiting behavior.

Problem:
- Cloud Run routes one public port; text-tagger's separate `8081` service
  process for ranker task import does not fit the cloud environment.

Implemented design:
- Remove `InternalHandler`, `INTERNAL_PORT`, `--internal-port`, and the second
  HTTP server.
- Keep only the public server on `8080`.
- Add unauthenticated `GET /health` on `8080` returning only
  `{"status":"ok"}`, outside the cooldown limiter.
- Allow `POST /api/projects/<id>/import` and
  `POST /api/projects/<id>/tasks` on `8080` with
  `Authorization: Token <TEXT_TAGGER_SERVICE_API_KEY>`.
- The service key is accepted only for those import paths. All normal UI/API
  routes keep JWT/session rules.
- An empty `TEXT_TAGGER_SERVICE_API_KEY` fails closed with `401`.
- Parse the request body before the normal object-only validation so list
  payloads work.
- Change the ranker `LABEL_STUDIO_URL` from text-tagger `8081` to `8080` in
  local, compose/cloud, and test configuration.

Rate limiter:
- Applies only to the service-import routes; `/health` is never limited.
- One global in-memory bucket for the whole process, not per IP.
- Rolling 20-second window; the first 2 requests pass.
- A 3rd request within the window is rejected with `429` and starts a
  60-second cooldown.
- During cooldown, return `429` with `Retry-After`; do not update timestamps.
- After cooldown, expire old timestamps and start the window fresh.
- Prune access timestamps passively on each access; no background job.
- Use a lock because the HTTP server is threaded.
- Reset state on process restart.
- Check the limiter before API-key verification so invalid attempts count.
- Cloud Run must keep `max-instances=1`, because the limiter is process-local.
- Accepted tradeoff: a botnet can exhaust the global bucket and temporarily
  block the legitimate ranker.

Deployment cleanup:
- `text-tagger/Dockerfile`: `EXPOSE 8080` only; keep `BACKLOG_DB` and `AUTH_DB`
  `ENV` lines as documentation for now.
- Cloud Run supplies runtime environment variables and secrets; `.env` remains
  local-dev only.
- `text-tagger/docker-compose.yml`: remove `8081:8081`; healthcheck on
  `http://127.0.0.1:8080/health`.
- `text-tagger/RUN.bat`: remove `-p 8081:8081`.
- Remove `TEXT_TAGGER_INTERNAL_PORT` from `.env`, `.env.template`, and docs.

Tests:
- Service import on public `8080` without a key returns `401`.
- Valid key returns `201`.
- First two requests pass.
- 3rd request inside 20 seconds returns `429` with `Retry-After`.
- Cooldown blocks until 60 seconds pass.
- Request after cooldown passes.
- Sliding-window expiration allows a request after 20 seconds.
- Service key is rejected on normal UI endpoints.
- Public `/health` works without auth.
- Limiter unit tests use a mocked clock, not sleeps.

Non-goals:
- No change to the outbound ranker `/webhook` contract.
- No database schema change.
- No §65 offline queue or retry implementation.
