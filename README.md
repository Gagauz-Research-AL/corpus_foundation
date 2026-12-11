# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. Extracts verified text from PDFs while separating hyphenated word candidates for downstream validation.

## Repository rules for LLM agents

- **NEVER push commits.** Do not run `git push`, update remotes, or publish commits/tags/releases in any way.
- Commits stay local, and only when the human explicitly asks.

---

## Repository layout

- `raw_pdfs/` — source PDFs (read-only input).
- `initial_etl_raw_corpus/` — Stages 1-5 scripts, ETL config, generated corpus artifacts, and ingestion build files under `initial_etl_raw_corpus/build_utils/`.
- `ranker_server/` — Flask ranker entry point, `ranker_server/ranker_server_files/`, `ranker_server/tagger_files/`, `ranker_server/lm_validator/`, and ranker build files under `ranker_server/build_utils/`.
- `exploratory_scripts/` — standalone statistical and model-training tools.
- `ranker_server/tests/` — parent test suite and fixtures.
- `tagger.py`, `utils.py`, `README.md`, `USAGE.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — repository-level tools and documentation.

## V2 Pipeline (current)

**Status:** The `_v2` scripts are the current pipeline. The original scripts
(`initial_etl_raw_corpus/mark_files.py`, `initial_etl_raw_corpus/extract_text.py`, `initial_etl_raw_corpus/dehyphenise.py`, `initial_etl_raw_corpus/deromanise.py`,
`initial_etl_raw_corpus/labelstudio_export.py`) are retained as legacy/reference only and are not part of
a v2 run. See [Legacy v1 Pipeline (XML tags)](#legacy-v1-pipeline-xml-tags) below.

Each stage is self-contained (no shared v2 module) and reads the previous stage's
output file.

### Run order

Run the v2 stages from `initial_etl_raw_corpus/` so the relative config paths and output files resolve correctly:

```bash
cd initial_etl_raw_corpus
python mark_files_v2.py --directory ../raw_pdfs
python extract_text_v2.py
python dehyphenise_v2.py
python deromanise_v2.py
python labelstudio_export_v2.py
```

All v2 artifacts are written under `initial_etl_raw_corpus/`.

### Data model

- **Stage 2 output** (`initial_etl_raw_corpus/raw_corpus_v2.json`) is plain text plus optional
  informational `url`, `email`, and `phone` tags; no page `status`.
- **Stage 3+ pages** keep plain text and add a `tags` array only to pages that
  have entries. Tags are per distinct word per page; `word` is the word with
  surrounding punctuation removed and always exists in `text`.

**Rejection semantics:** legacy `initial_etl_raw_corpus/rejected_pages.json` / page `status: "Rejected"`
is page-level PDF rejection (a whole page excluded or marked), not sentence
rejection. Text-tagger sentence rejection (`skipped`) is separate and remains
supported by the text-tagger.

Tag shape:

```json
{ "word": "...", "type": "...", "candidate": "..." }
```

`candidate` exists **only** on `hyphenated-multi-variant`.

| Tag type | Meaning | Candidate |
|---|---|---|
| `hyphenised` | pending; hyphenation not fully resolved | no |
| `dehyphenised-auto` | informational; automatically dehyphenised | no |
| `deromanised-auto` | informational; confirmed false-romanism bank hit auto-replaced | no |
| `hyphenated-multi-variant` | informational; known term kept, whole-word join also matched | yes |
| `hyphenised-reduplication` | informational; repeated hyphenated word preserved | no |
| `proper-term` | informational; capitalised hyphenated sequence preserved | no |
| `proper-name` | informational; all-caps people/org name preserved | no |
| `romanism` | pending; Romanian diacritics not confirmed | no |
| `url` | informational; URL kept from Stage 2 | no |
| `email` | informational; email address kept from Stage 2 | no |
| `phone` | informational; phone number kept from Stage 2 | no |

Fully resolved words also get a per-page `dehyphenised_auto` entry:

```json
{ "word": "ședința", "case_type": "lower_case", "pass": 1 }
```

Unresolved hyphenated candidates are written to `initial_etl_raw_corpus/dehyphenised_failed_v2.json` as:

```json
{
  "terms": [
    { "candidate": "premyer-minis-tru", "file_name": "x.pdf", "page": 7, "pass": 1 }
  ]
}
```

Stats are nested per stage and each stage preserves earlier stats:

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

### Stage summaries

**Stage 1 — `initial_etl_raw_corpus/mark_files_v2.py` (registry).**
Scans `raw_pdfs/` recursively, marks pages with `len(text) <= threshold`, and
writes `initial_etl_raw_corpus/registry.json` (`file_name`, `relative_path`, `directory`,
`unprocessed_pages`). Run from `initial_etl_raw_corpus/`. CLI: `--directory/-d`
(default `./raw_pdfs`; use `../raw_pdfs` for the repository input),
`--registry/-r` (default `./registry.json`), `--threshold/-t` (default `300`),
`--skip/-s` (default `./skip.json`, stored as `initial_etl_raw_corpus/skip.json`).
The skip map uses the full relative file path
to 0-based page indices to exclude from the low-text check. `relative_path` is
the POSIX directory prefix only: `""` for a flat file, `"2014/books"` for a
nested file; it never contains the file name.

**Stage 2 — `initial_etl_raw_corpus/extract_text_v2.py` (clean text).**
Reads `initial_etl_raw_corpus/registry.json` as the file list, rebuilds each PDF path from `directory` +
`relative_path` + `file_name`, extracts text with PyMuPDF, and writes plain text
plus optional `url`/`email`/`phone` tags (no page status; rejected
pages are disregarded). Cleanup: joins soft hyphens, applies comment-aware
multiline blacklist patterns (boilerplate only; date-header lines are preserved)
with a horizontal-space collapse,
applies `initial_etl_raw_corpus/extract_text_files/transformations.txt` as ordered plain substring replacements, then
detects URL/email/phone tags before token filtering. Same-type absorption drops
a shorter tag when it is a strict substring of a longer same-type tag on the same
page; different-type tags on identical spans are kept, absorbed spans still
bypass the word filter, and stats count surviving tags. Tokens overlapping a tag
span bypass the word filter, so `@`, `#`, and `=` are kept. Remaining tokens use
a two-stage filter: allowed characters first, `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt` as fallback.
Uppercase `Q` is allowed; `q`, `w`, and `x` are kept. Illegal characters are
reported to the console grouped by character. Stats include `url_tags`,
`email_tags`, and `phone_tags`.

**Stage 3 — `initial_etl_raw_corpus/dehyphenise_v2.py` (hyphenation).**
Two passes with a freshly rebuilt vocabulary before each pass. Resolution
precedence is **P → R → B → A → C**: proper terms/names are preserved and tagged;
reduplicated hyphenated words (equal case-insensitive parts whose repeated part is
a known word, e.g. `biri-biri`) are preserved and tagged
`hyphenised-reduplication` without dehyphenisation; known hyphenated terms
(dedicated DB + regex patterns, exact then lowercase) are kept, with
`hyphenated-multi-variant` when the whole-word join is also known; whole-word
joins are committed automatically; otherwise variant matching and greedy partial
joins are tried. Partial joins keep unresolved hyphens and remain `hyphenised`.
Informational `url`, `email`, and `phone` words are skipped and their tags are
preserved through stale checks. Tag retargeting and `(page, word, type)` dedupe
make reruns safe. Also writes `initial_etl_raw_corpus/dehyphenised_failed_v2.json`.

**Stage 4 — `initial_etl_raw_corpus/deromanise_v2.py` (Romanian diacritics).**
Option B whole-word verification: `ș ț Ș Ț` map to `ş ţ Ş Ţ`. A candidate first
consults `initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt`
(a missing file means an empty bank); a normalized bank hit replaces every
whole-word occurrence and adds informational `deromanised-auto`. Otherwise a
correction is committed only when the corrected lowercase word is already known
in the corpus. No hyphenation logic, and `dehyphenised_auto` is **not** updated.
Words carrying `url`, `email`, `phone`, or `deromanised-auto` tags are skipped and
never get `romanism` tags. Unverified words stay in the text and get a `romanism`
tag (no `candidate`).

**Stage 5 — `initial_etl_raw_corpus/labelstudio_export_v2.py` (export).**
Reads Stage 4 output and emits a plain JSON task list for import into
`/workspace/text-tagger`. Uses an inline sentence splitter (sentences never span
pages) and whole-word tag matching (exact case first, then case-insensitive).
`url`, `email`, and `phone` tags use exact substring matching so phone numbers
with spaces are found. Emits all tag types and all overlapping occurrences; tags
that cannot be located are counted in console stats. No `predictions`, no
`status`.

### Config files

| File | Purpose |
|------|---------|
| `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt` | Valid Gagauz character set; includes uppercase `Q` and keeps `q`/`w`/`x` |
| `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt` | Fallback regex patterns when the character check fails |
| `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt` | Comment-aware regex blacklist (boilerplate only; date-header lines preserved; URL/email/phone text is tagged, not removed); compiled with `MULTILINE` |
| `initial_etl_raw_corpus/extract_text_files/transformations.txt` | Ordered plain-substring replacements for OCR/punctuation cleanup |
| `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_words.txt` | Dedicated external known-hyphenated-term DB, one term per line; maintained externally and currently empty |
| `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_word_patterns.txt` | Regex patterns for known hyphenated terms; comment-aware |
| `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` | Gold word bank added to the Stage 3 vocabulary |
| `initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt` | Optional confirmed Gagauz target-form bank for Stage 4, one term per line; a missing file means an empty bank |
| `initial_etl_raw_corpus/registry.json` | Stage 1 output / Stage 2 input |
| `initial_etl_raw_corpus/skip.json` | Optional Stage 1 page-skip map (`{full_relative_path: [page, ...]}`) |

### Output filenames

| Stage | Output |
|---|---|
| 1 | `initial_etl_raw_corpus/registry.json` |
| 2 | `initial_etl_raw_corpus/raw_corpus_v2.json` |
| 3 | `initial_etl_raw_corpus/dehyphenised_corpus_v2.json`, `initial_etl_raw_corpus/dehyphenised_failed_v2.json` |
| 4 | `initial_etl_raw_corpus/deromanised_corpus_v2.json` |
| 5 | `initial_etl_raw_corpus/labelstudio_import_v2.json` |

### URL/email/phone tagging (implemented)

Stage 2 keeps URL, email, and phone text in the corpus and tags it as
`url`, `email`, or `phone`. Detection runs after transformations and before
token filtering; URLs/emails are trimmed of trailing punctuation and phone
numbers are conservative (8-12 digits, spaces/dashes only). Same-type absorption
drops a tag whose word is a strict substring of a longer same-type tag on the
same page; different-type tags on identical spans are kept, absorbed spans still
bypass the word filter, and the tag stats count survivors. Tagged token spans
bypass the word filter. The matching blacklist patterns (including the
`tel|fax|e-mail|www.` whole-line deletion) are removed. Stages 3-5 preserve,
skip, and export these tags.

---

## Legacy v1 Pipeline (XML tags)

> **Legacy notice:** The v1 pipeline documentation below — Pipeline Context,
> Configuration Files, Workflow, Output Schemas, Usage, and the legacy Stage 5
> XML-export notes — describes the original v1 pipeline (`initial_etl_raw_corpus/mark_files.py`,
> `initial_etl_raw_corpus/extract_text.py`, `initial_etl_raw_corpus/dehyphenise.py`, `initial_etl_raw_corpus/deromanise.py`, `initial_etl_raw_corpus/labelstudio_export.py`).
> It is retained for reference only. V1 embeds `<hyphenated>` / `<romanism>` XML
> tags directly in corpus `text` and produces `initial_etl_raw_corpus/raw_corpus.json`,
> `initial_etl_raw_corpus/dehyphenised_corpus.json`, and `initial_etl_raw_corpus/deromanised_corpus.json`; it also supports
> `initial_etl_raw_corpus/rejected_pages.json` and page `status`. Do **not** use these instructions for
> new runs — use the v2 pipeline above. Any later mention of XML tags, those
> corpus filenames, or page `status` refers to this legacy behavior. Standalone
> helper tools (statistical analysis, SentencePiece training, ranker server)
> remain separate from both pipelines. After the directory refactor, the v1
> scripts live under `initial_etl_raw_corpus/`; the legacy commands below are
> retained as historical reference and may require `PYTHONPATH`/working-directory
> adjustments.

---

## Legacy v1 Pipeline Context

This is a **4-stage pipeline**:

1. **Stage 1** (`initial_etl_raw_corpus/mark_files.py`): Scans PDFs, identifies low-text pages, writes `initial_etl_raw_corpus/registry.json`
2. **Stage 2** (`initial_etl_raw_corpus/extract_text.py`): Reads `initial_etl_raw_corpus/registry.json` as sole source of truth, extracts/cleans text from listed files, outputs corpus with optional page `status` field; supports `initial_etl_raw_corpus/rejected_pages.json` for marking pages as rejected
3. **Stage 3** (`initial_etl_raw_corpus/dehyphenise.py`): Detects hyphenated word patterns, validates against corpus words and known word bank, wraps unresolved candidates in `<hyphenated>` XML tags, outputs dehyphenised corpus
4. **Stage 4** (`initial_etl_raw_corpus/deromanise.py`): Replaces Romanian diacritics (șțȘȚ) with Gagauz equivalents (şţŞŢ) where verified in corpus; tags unverified words with `<romanism>` tags

---

## Configuration Files

| File | Purpose |
|------|---------|
| `initial_etl_raw_corpus/extract_text_files/allowed_chars.txt` | Defines valid character set for Gagauz alphabet (including diacritics) |
| `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt` | Regex patterns for valid word structures (e.g., numbered suffixes) |
| `initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt` | Regex patterns to remove (URLs, emails, etc.) |
| `initial_etl_raw_corpus/extract_text_files/transformations.txt` | String replacement rules for OCR error correction |
| `initial_etl_raw_corpus/dehyphenise_files/known_hyphenated_word_patterns.txt` | Regex patterns for known hyphenated words (e.g., "Premyer-ministru") |
| `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` | Word bank used as gold truth for hyphenation resolution (Stage 3) |
| `initial_etl_raw_corpus/registry.json` | Input: lists all processed files + pages that couldn't be ingested |
| `initial_etl_raw_corpus/skip.json` | Input (Stage 1): full-relative-path page skip map (e.g., covers, ads) |
| `initial_etl_raw_corpus/rejected_pages.json` | Input (Stage 2): pages to mark with status "Rejected" (human-in-the-loop rejection) |
| `initial_etl_raw_corpus/raw_corpus.json` | Stage 2: extracted + cleaned text corpus (no XML tags; pages have optional `status` field) |
| `initial_etl_raw_corpus/dehyphenised_corpus.json` | Stage 3: corpus with `<hyphenated>` XML tags, `dehyphenised_auto` resolved word list |
| `initial_etl_raw_corpus/dehyphenised_failed.json` | Stage 3: candidates not found in corpus |
| `initial_etl_raw_corpus/deromanised_corpus.json` | Stage 4: corpus with Romanian diacritics replaced + `<romanism>` tags |
| `exploratory_scripts/gagauz_slm_root.model` | SentencePiece model for tokenization |
| `exploratory_scripts/gagauz_slm_root.vocab` | Model vocabulary (~8000 pieces) |
| `exploratory_scripts/statistical_tools.py` | Token probability analysis tool |
| `exploratory_scripts/count_word_occurrences.py` | Word frequency counter across corpus |
| `exploratory_scripts/occurences.txt` | Output of `exploratory_scripts/count_word_occurrences.py` — word frequency table |
| `initial_etl_raw_corpus/labelstudio_export.py` | Stage 5: exports corpus to Label Studio import JSON format |
| `ranker_server/ranker_server.py` | Stage 5: Flask ML backend server for Label Studio (port 9090) |
| `label_studio_golden_corpus_config.txt` | Stage 5: Label Studio labeling interface config (paste into project settings) |
| `manual_corpus.sqlite3` | Stage 5: canonical SQLite store for manual reviews (approved + rejected) |
| `manual_tagged_corpus.jsonl` | Stage 5: JSONL member of the `manual_corpus_export.zip` bundle; legacy CLI tagger uses `manual_tagged_corpus.json` and is not compatible |
| `known_hyphenated_words.txt` | Stage 5 export member: approved corrected hyphenated terms for Stage 3 |
| `known_false_romanianisms.txt` | Stage 5 export member: approved corrected Gagauz forms for Stage 4 |
| `problems.txt` | Stage 5: sentences that caused scoring errors (auto-generated at runtime) |
| `ranker_server/ranker_server_files/Dockerfile.ranker` | Stage 5: Docker build for the ML backend server |

---

## Workflow

### 1. Registry Loading
- Reads `initial_etl_raw_corpus/registry.json` to identify pages that **couldn't be ingested** in previous runs
- Pages listed in `unprocessed_pages` are **skipped** during extraction
- Registry serves as a **notation system** for manual review or future OCR integration
- **All processed files appear in registry** — even if all pages were successfully ingested (empty `unprocessed_pages` array)
- Fail-fast on missing or invalid registry file

### 2. Rejected Pages Loading
- Reads `initial_etl_raw_corpus/rejected_pages.json` (optional) to identify pages rejected by human review
- Pages listed in the reject file have `status: "Rejected"` in the output corpus
- If a page is not in the reject file, the `status` field is omitted (interpreted as "New")
- Rejected pages still have their text extracted — status is for downstream filtering only

### 3. Text Extraction
- Reads file list directly from `initial_etl_raw_corpus/registry.json` entries (no directory scanning)
- Uses PyMuPDF (`fitz`) to extract raw text per page
- Skips pages listed in registry's `unprocessed_pages` (marked as low-quality/unreadable)
- Constructs file paths by joining `directory` + `file_name` from each registry entry
- Fails fast if a registry-listed file does not exist

### 4. Text Cleanup
Multi-stage cleaning pipeline:

**Stage 1 — Pattern Removal:** Remove URLs, emails, and other unwanted patterns via regex (`initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt`)

**Stage 2 — Transformations:** Apply string replacements (`initial_etl_raw_corpus/extract_text_files/transformations.txt`) for OCR corrections and punctuation normalization

**Stage 3 — Word Filtering:** Validate each word against:
- Allowed character set (`initial_etl_raw_corpus/extract_text_files/allowed_chars.txt`)
- Allowed pattern regexes (`initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt`)
- Words classified as: `YES` (include), `NO` (reject), `PARTIAL` (log for review)

### 5. Output Generation (Stage 2)
- **Main corpus:** `initial_etl_raw_corpus/raw_corpus.json` — verified clean words, no XML tags

### 6. Hyphenated Word Handling (Stage 3 — initial_etl_raw_corpus/dehyphenise.py)
- **Detection:** Words containing `-` between letter sequences trigger hyphenated pair detection
- **Normalisation:** Whitespace around hyphens is collapsed (e.g., `word - word` → `word-word`)
- **Layer 1 — Gold Truth:** Matches against `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` (exact case → lowercase)
- **Layer 2 — Auto-Match:** Matches against all unique words from the corpus (exact case → lowercase)
- **XML Format:** Resolved words are wrapped in typed tags:
  - `<known-word-bank_exact_case>word</known-word-bank_exact_case>`
  - `<known-word-bank_lower_case>word</known-word-bank_lower_case>`
  - `<known-auto-match_exact_case>word</known-auto-match_exact_case>`
  - `<known-auto-match_lower_case>word</known-auto-match_lower_case>`
- **Unresolved:** Sub-words not found in either bank are wrapped in `<unknown>` tags
- **Container:** All parts are wrapped in an outer `<hyphenated>...</hyphenated>` tag
- **Statistics:** Per-page `dehyphenised_auto` array lists resolved words with `case_type`
- **Known patterns:** Proper nouns (capitalised multi-word sequences) are preserved as-is
- **Output:** `initial_etl_raw_corpus/dehyphenised_corpus.json` (main corpus) + `initial_etl_raw_corpus/dehyphenised_failed.json` (unresolved candidates)

### 7. Deromanisation (Stage 4 — initial_etl_raw_corpus/deromanise.py)
- **Input:** Reads `initial_etl_raw_corpus/dehyphenised_corpus.json` by default (`--input` flag to override)
- **Output:** Writes `initial_etl_raw_corpus/deromanised_corpus.json` by default (`--output` flag to override)
- **Detection:** Words containing Romanian diacritics (șțȘȚ) are identified
- **Replacement:** If the Gagauz-corrected word exists in the corpus, it's replaced and `dehyphenised_auto` entries are updated
- **Tagging:** Unverified words are wrapped in `<romanism>original_text</romanism>` tags for later review
- **Skip:** Tokens already within `<hyphenated>` or `<romanism>` tags are not reprocessed

---

## Output Schemas

### `initial_etl_raw_corpus/raw_corpus.json`
```json
{
  "metadata": {
    "unique_words_count": 12345
  },
  "files": [
    {
      "file_name": "example.pdf",
      "pages": [
        {
          "text": "cleaned text with no XML tags",
          "page_nr": 0
        },
        {
          "text": "rejected page text",
          "page_nr": 1,
          "status": "Rejected"
        }
      ]
    }
  ]
}
```
- `metadata`: Corpus-level statistics
- `unique_words_count`: Count of unique words
- `files`: Array of processed PDF entries
- `file_name`: PDF basename
- `pages`: Array of page objects with cleaned text
- `text`: Space-separated verified words; no XML tags (hyphenated candidates not yet processed)
- `page_nr`: 0-based page index
- **status** (optional): Omitted for "New" pages; `"Rejected"` if page was listed in `initial_etl_raw_corpus/rejected_pages.json`

### `initial_etl_raw_corpus/dehyphenised_corpus.json`
```json
{
  "metadata": {
    "unique_words_count": 12345,
    "hyphenated_candidates_count": 567
  },
  "files": [
    {
      "file_name": "example.pdf",
      "pages": [
        {
          "text": "cleaned text with <hyphenated> tags for unconfirmed words",
          "page_nr": 0,
          "dehyphenised_auto": [
            {"word": "combined_word", "case_type": "exact_case"}
          ]
        }
      ]
    }
  ]
}
```
- Hyphenated candidates are **detected and wrapped** in this stage (Stage 3)
- `<hyphenated>` XML tags are embedded in the `text` field
- Same structure as `initial_etl_raw_corpus/raw_corpus.json` but with `dehyphenised_auto` field:
  - **dehyphenised_auto**: Words resolved by gold truth or auto-match
  - `word`: The combined word (without hyphen)
  - `case_type`: Either `"exact_case"` or `"lower_case"`
- **text:** Updated text with known hyphenated words resolved; unresolved sub-words remain in `<hyphenated>` tags with `<unknown>` markers

### `initial_etl_raw_corpus/dehyphenised_failed.json`
```json
{
  "terms": [
    {
      "candidate": "<hyphenated><unknown>exam</unknown><unknown>ple</unknown></hyphenated>",
      "file_name": "example.pdf",
      "page": 0
    }
  ]
}
```
- `terms`: Array of hyphenated candidates not fully resolved
- `candidate`: The raw `<hyphenated>` block (may contain partial matches + unknowns)
- `file_name`: Source PDF basename
- `page`: 0-based page index where found

### `initial_etl_raw_corpus/registry.json` (Stage 1 Output / Stage 2 Input)
```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "relative_path": "2014",
      "directory": "./raw_pdfs",
      "unprocessed_pages": [0, 1, 2]
    },
    {
      "file_name": "fully_processed.pdf",
      "relative_path": "",
      "directory": "./raw_pdfs",
      "unprocessed_pages": []
    }
  ]
}
```
- `files`: Array of **all** PDF processing entries
- `file_name`: PDF basename
- `relative_path`: POSIX directory prefix only (`""` for a flat file, `"2014"` for `raw_pdfs/2014/example.pdf`)
- `directory`: Source directory path (relative to script location)
- **Full path construction:** Join `directory` + `relative_path` + `file_name` (e.g., `"./raw_pdfs"` + `"2014"` + `"example.pdf"` = `"./raw_pdfs/2014/example.pdf"`)
- `unprocessed_pages`: 0-based page indices that **couldn't be ingested** (low text quality)
- **Purpose:** Notation for manual review or future OCR re-ingestion
- **All files listed:** Every processed PDF appears here — empty `unprocessed_pages` = all pages successfully ingested

### `initial_etl_raw_corpus/deromanised_corpus.json`
Same structure as `initial_etl_raw_corpus/dehyphenised_corpus.json` with:
- Romanian diacritics replaced with Gagauz equivalents
- Unverified words wrapped in `<romanism>original</romanism>` tags
- `dehyphenised_auto` entries updated if their words were corrected

---

## Usage

### Stage 1 — Scan PDFs and generate registry
```bash
python3 initial_etl_raw_corpus/mark_files.py
```

### Stage 2 — Extract and clean text
```bash
python3 initial_etl_raw_corpus/extract_text.py [--corpus-location initial_etl_raw_corpus/raw_corpus.json] [--registry ./initial_etl_raw_corpus/registry.json] [--rejected-pages initial_etl_raw_corpus/rejected_pages.json]
```

### Stage 3 — Dehyphenate
```bash
python3 initial_etl_raw_corpus/dehyphenise.py
```

### Stage 4 — Deromanise
```bash
python3 initial_etl_raw_corpus/deromanise.py [--input initial_etl_raw_corpus/dehyphenised_corpus.json] [--output initial_etl_raw_corpus/deromanised_corpus.json]
```

---

## Stage 5 — Human-in-the-Loop Curation (Label Studio)

Two parallel paths for manual sentence-level curation of the derived corpus:

### Terminal CLI Tagger (`tagger.py`)

Interactive terminal tool that presents sentences ranked by novelty/perplexity using the `SentenceRanker` engine:

```bash
PYTHONPATH=ranker_server python3 tagger.py
```
- Legacy CLI only: loads `initial_etl_raw_corpus/deromanised_corpus.json` and `manual_tagged_corpus.json`
- Displays each sentence with colorized XML tags (ANSI)
- **A**ccept / **E**dit / **R**eject / **Q**uit workflow
- Accepted text is fed back to `SentenceRanker.add_tagged()` for incremental model retraining (morfessor + KenLM)
- Saves to `manual_tagged_corpus.json`; it is not compatible with the v2 JSONL export

### Label Studio GUI Pipeline

For visual split-view curation with a web interface.

#### `initial_etl_raw_corpus/labelstudio_export.py`

Converts the derived corpus into Label Studio's import JSON format:

```bash
PYTHONPATH=ranker_server python3 initial_etl_raw_corpus/labelstudio_export.py [--input initial_etl_raw_corpus/deromanised_corpus.json] [--output initial_etl_raw_corpus/labelstudio_import.json]
```

- Reads corpus JSON, splits text into sentences (same regex as `SentenceRanker`)
- Converts custom XML tags (`<romanism>`, `<hyphenated>`, `<candidate>`, etc.) to inline HTML `<span style="...">` for color rendering
- Each task includes `file_line` and `page_line` metadata for the UI
- Output: `initial_etl_raw_corpus/labelstudio_import.json` — array of Label Studio tasks

**Tag color mapping:**

| Tag | Color |
|-----|-------|
| `<romanism>` | Red, bold |
| `<hyphenated>` / `<candidate>` | Yellow background |
| `<unknown>` | Purple, bold |
| `<left>` / `<right>` | Blue, bold |
| `<known-auto-match_*>` | Cyan |
| `<known-word-bank_*>` | Green |

#### `label_studio_golden_corpus_config.txt`

Label Studio labeling configuration. Paste this into **Settings → Labeling Interface**:

```xml
<View>
  <View style="display: flex;">
    <View style="flex: 50%; padding: 10px; border-right: 1px solid #ccc;">
      <HyperText name="original" value="$original"/>
    </View>
    <View style="flex: 50%; padding: 10px;">
      <TextArea name="curated" toName="original"
                value="$raw_text"
                placeholder="Cleaned text..."
                rows="15" />
    </View>
  </View>
  <View style="padding: 6px 10px; background: #f8f9fa; border-radius: 4px; margin-top: 8px;">
    <Text name="file_line" value="$file_line"/>
    <Text name="page_line" value="$page_line"/>
  </View>
  <Choices name="status" toName="original" choice="single" required="false">
    <Choice value="Rejected"/>
  </Choices>
</View>
```

- **Left pane:** Original text
- **Right pane:** Editable text area pre-filled with clean text
- **Choices:** Reject (optional)
- **Metadata bar:** File name, page number, sentence progress

#### Label Studio Workflow

```bash
# 1. Generate import file
python3 initial_etl_raw_corpus/labelstudio_export.py

# 2. In Label Studio web UI (http://localhost:8080):
#    - Create project → paste config from label_studio_golden_corpus_config.txt
#    - Import → initial_etl_raw_corpus/labelstudio_import.json
#    - Label sentences (left: colored original, right: edit cleaned text)
#    - Export annotations as JSON
```

### ML Backend Server (`ranker_server/ranker_server.py`)

Flask server implementing the Label Studio Machine Learning backend. Provides real-time scoring for task sorting and full-corpus model retraining.

**Async full-corpus ranking:** After each background training rebuild, every undispatched sentence is scored once with `score_sentence()`, sorted by descending score, and cached. Batch dispatch and `/push` consume that cache in order. Novelty ordering is only a startup/pre-training fallback when no cached ranking exists; there is no separate novelty-first/top-2000 re-scoring pass. With a trained LM the score is `(0.7 * log(max(perplexity, 1.0)) + 0.3 * novelty_count) / 100.0`; without one it is `novelty_count / (1.0 + novelty_count)`. Per-sentence scoring breakdowns are logged. Each `/predict` also logs `predict diagnostics` with `score`, score `mode`, `model_phase`, `known_words`, `unique_words`, `novelty`, `novelty_ratio`, and sentence-level `sentence_perplexity`; the per-word perplexity log is diagnostic only and is not the value used by the score. If a sentence causes a scoring error (e.g., KenLM numerical overflow), it's logged to `problems.txt` and skipped — the server continues.

**Durable dispatch state:** Each project keeps its dispatch registry in `<project>/dispatch.sqlite3` (SQLite, WAL mode). One transaction represents one dispatched batch; item identities are `(file_name, relative_path, page_nr, sentence_index)`. `in_progress` and `fail` are unprocessed, `success` is processed, and pending work is derived from `import.json` minus every claimed identity. Failed transactions retry every 5 seconds with the same transaction ID, including interrupted `in_progress` work after restart. The ranker no longer reconciles dispatch state by listing Label Studio tasks.

Training uses one selected tokenizer per server process. Set `RANKER_TOKENIZER` to `morph` (default) or `spm` before starting the server; changing it requires a restart and a retrain. On every rebuild, the selected tokenizer learns from non-empty `import.json` sentences; approved corrections replace matching identities, identities with rejected/skipped manual records are excluded, and unreviewed identities stay in. KenLM learns only from approved sentences. Once every import identity has a manual record (approved or rejected/skipped) and approved text exists, the server runs the final approved-only retrain and sets `model_phase` to `approved_only` in `config.json`. Later corrections use the same tokenizer corpus and approved-only KenLM rules. `model_phase` is lifecycle metadata and does not select the tokenizer corpus. If approved data becomes empty, no stale KenLM is kept: the old LM is removed and the tokenizer is rebuilt from remaining unreviewed imports. If no tokenizer sentences remain, the model artifacts are cleared and scoring uses the novelty fallback.

LM tokenization strips outer ASCII punctuation from each whitespace token before number normalization, tokenizer training, and LM training. Internal marks such as `19-da`, `2024-cı`, apostrophes, and URL/email punctuation are retained. The original sentence text is never modified. Scoring and training use the same normalization, so changing it requires a fresh retrain.

**Canonical import tags:** Ranker `import.json` tasks use offset tags only: `{"left_pos": 0, "right_pos": 14, "type": "hyphenised", "candidates": []}`. `candidates` is optional and must be a list of strings when present. Word-only tags and legacy `data.underlines` are rejected at project load and dispatch with `MalformedTagError`, including project/file/page/sentence/tag context in the log. At dispatch the server copies each task's `data`, validates its tags, and appends naive candidates to the copy: `romanism` gets Romanian-to-Gagauz replacements, `hyphenised`/`hyphenated-multi-variant` get dehyphenated forms, exact same-span romanism/hyphen pairs get the combined form, and `proper-name`/`proper-term` tags get both deromanised and dehyphenated candidates plus the combined form when applicable. URL, email, phone, and reduplication tags are not transformed. The stored `import.json` task data is not mutated.

**Approved-form and known-word auto-resolution:** Dispatch groups `romanism`, `hyphenised`, and `hyphenated-multi-variant` tags by exact span. For groups with a hyphen kind it first consults `project.approved_forms`, an in-memory `source_word.lower() -> {approved corrected spans}` map rebuilt from approved manual-corpus tags (`hyphenised`, `hyphenated-multi-variant`, eligible `proper-name`/`proper-term`, both `-validated` types, and unedited `*-auto-ranker` tags). Exactly one approved target rewrites `raw_text`, removes the whole source action group, and replaces it with auto tags: `deromanised-auto-ranker` for romanism and `hyphenised-auto-ranker` or `dehyphenised-auto-ranker` depending on whether the target keeps `-`. If the approved target equals the source, the text is unchanged but the source group is still replaced. Multiple approved targets keep the source group, prepend all distinct targets as candidates, add no auto tag, and do not fall back to `known_words`. With no approved target, dispatch uses the existing `known_words` candidate resolution; that path also replaces the whole source group, including combined romanism+hyphen groups. `autocorrected_by_ranker: true` is set only when the text changes. Matching is case-insensitive but approved/known casing is preserved, and stored import task data is never mutated.

**Edited auto-tag normalization:** Text-tagger only edits spans/manual tags and transports tags with their `original` displayed span; it never converts tag types. At manual-corpus write, ranker-server detects an edited auto tag when the current corrected span differs from `original`, then applies the explicit allowlist: `hyphenised-auto-ranker`/`dehyphenised-auto-ranker` -> `hyphenised`, `deromanised-auto-ranker` -> `romanism`, and combined auto tags -> both manual tags. `source_word`, candidates, and the current span are preserved; `original` is stripped before storage. Unedited auto tags remain auto tags. Text-tagger's own backlog may still retain the auto tag after approval.

**Validated proper names:** Approvals of `proper-name` / `proper-name-validated` / `proper-term` / `proper-term-validated` spans that contain `-` or whose deromanised form differs are stored exactly (case-sensitive) in `<project>/validated_proper_names.sqlite3` (WAL, `synchronous=NORMAL`, busy timeout). Re-approval replaces that sentence identity's names, while rejection and unapprove delete them. Before candidate enrichment, an exact-case match is retagged as `proper-name-validated` or `proper-term-validated` according to the incoming tag type, its candidates are cleared, and the text is left untouched; casing variants and newly seen names still receive normal candidates. The bank starts empty and is loaded into memory at project startup.

**Turkism capture:** `/webhook` accepts the status choice `Turkism` in addition to `Rejected`. A Turkism record is stored as rejected with a full-span `turkism` tag taken from `task.data.tags`, then `annotation.tags`, or created server-side when neither contains one; ordinary `Rejected` records remain tagless. `ProjectState.turkism_texts()` returns deduplicated non-empty originals as audit/evaluation data; Turkish hard-negative retraining is deferred. Turkism records remain excluded from `approved_texts()` and `tokenizer_texts()` exactly like other rejected records.

On restart, the server loads the persisted tokenizer and KenLM pair for the selected `RANKER_TOKENIZER` before starting the background retrain, so `/predict` keeps working while new models train. Persisted models are accepted only when `models/tokenization_version.txt` matches the current tokenization version; missing or mismatched markers force a retrain. Retraining writes to a staging directory and publishes the artifacts only after successful training. The new tokenizer/KenLM scoring bundle is swapped atomically; failed training leaves the previous bundle active.

Tokenizer artifacts are written under `<project>/models/`: SentencePiece uses `sp.model` / `sp.vocab` and `klm.bin`, Morfessor uses `morfessor.pickle` and `klm_morph.bin`. Only the selected tokenizer bundle is trained and scored; the other bundle is not produced. Every rebuild trains the selected tokenizer on the current tokenizer corpus and its KenLM on approved text only. When approved text is empty, the KenLM artifact is removed; when the tokenizer corpus is also empty, the selected model artifacts are cleared.

```bash
python3 ranker_server/ranker_server.py
# Listening on http://0.0.0.0:9090
```

**Endpoints:**

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/health` | GET | Label Studio connectivity check |
| `/setup` | POST | Load project and start initial dispatch; dispatch state comes from per-project SQLite |
| `/webhook` | POST | Persist LS annotations, return 201, then schedule dispatch/training asynchronously |
| `/push` | POST | Claim and dispatch the configured `batch_size`; initializes project setup from `{"project": ...}` when no LS project ID is configured |
| `/<int:project_id>/export` | POST | Write and return the ZIP bundle: raw manual corpus JSONL plus the approved hyphenated and false-romanism banks |
| `/predict` | POST | Return prediction scores for a batch of tasks (LS ML backend) |
| `/debug/<int:project_id>` | GET | Debug endpoint to test LS SDK connectivity and task CRUD |

**Configuration via environment variables:**

| Variable | Default | Description |
|----------|---------|-------------|
| `LABEL_STUDIO_URL` | `http://localhost:8080` | Label Studio instance URL |
| `LABEL_STUDIO_API_KEY` | `""` | Label Studio API key for SDK authentication |
| `RANKER_PORT` | `9090` | Server listen port |
| `RANKER_PROJECTS_DIR` | `ranker_projects` | Directory containing per-project config and data |
| `RANKER_TOKENIZER` | `morph` | Scoring/training tokenizer: `morph` or `spm`; restart and retrain after changing |
| `RANKER_MANUAL_CORPUS_BUFFERED_MODE` | `false` | Buffer manual-corpus writes in memory and flush on a fixed interval; intended for development only |
| `RANKER_MANUAL_CORPUS_FLUSH_SECONDS` | `60` | Positive flush interval for buffered mode; invalid values fail startup |

**Setup in Label Studio:**
- Settings → Machine Learning → Add Model → `http://localhost:9090`
- Captures project ID automatically from `/setup` and `/webhook` requests

### Docker Container (`ranker_server/ranker_server_files/Dockerfile.ranker`)

Self-contained container for the ML backend server:

```bash
# Build
docker build -f ranker_server/ranker_server_files/Dockerfile.ranker -t gagauz-ranker ranker_server

# Run with persisted state
docker run -d \
  --name ranker \
  -v ./ranker_data:/workspace/data \
  -p 9090:9090 \
  gagauz-ranker

# Or with custom Label Studio URL
docker run -d \
  --name ranker \
  -v ./ranker_data:/workspace/data \
  -p 9090:9090 \
  -e LABEL_STUDIO_URL=http://host.docker.internal:8080 \
  gagauz-ranker
```

Container contents:
- Python 3.11-slim base with kenlm, sentencepiece, morfessor, Flask
- `ranker_server/ranker_server.py`, `ranker_server/ranker_server_files/`, `ranker_server/tagger_files/` (sentence_ranker.py + models), `ranker_server/lm_validator/`
- Mount `/workspace/data` as a volume to persist `manual_corpus.sqlite3` and the JSON export
- Communicates with Label Studio via `LABEL_STUDIO_URL`

### Shared State

The ranker server stores both approved and rejected reviews in the per-project
`manual_corpus.sqlite3` database. `manual_tagged_corpus.jsonl` is an output-only
JSONL artifact produced while building the `POST /<project_id>/export` ZIP; the
server never reads either export at startup and does not migrate old JSON into
SQLite. The ZIP also contains `known_hyphenated_words.txt` and
`known_false_romanianisms.txt`, built only from approved records. Records use
plain text plus explicit `tags` and a `source` block for traceability; there is
no legacy `before`/`tagged` schema support. The JSONL member is one compact JSON
object per line, with no enclosing array and a trailing newline after the final
record:

```jsonl
{"original":"vakținasını vermäk ...","corrected":"vakținasını vermäk ...","rejected":false,"author":"user","source":{"file_name":"book.pdf","relative_path":"2014","page_nr":2,"sentence_index":3,"total_sentences":12},"tags":[{"left_pos":0,"right_pos":11,"type":"romanism","candidates":[],"original":"vakținasını"}]}
{"original":"Broken sentence.","corrected":null,"rejected":true,"author":"user","source":{"file_name":"book.pdf","relative_path":"2014","page_nr":2,"sentence_index":4,"total_sentences":12}}
```

Records are identified by `(source.file_name, source.relative_path,
source.page_nr, source.sentence_index)`. The SQLite primary key prevents duplicate
identities; a repeated approval or rejection replaces the row, preserving
`created_at` and refreshing `updated_at`, and moves it to the end of export order.
The latest submission wins regardless of approved/rejected state. Incoming records
with a missing/empty `file_name` or invalid numeric coordinates are rejected with
HTTP 400 before memory, disk, or training caches are changed. An empty
`relative_path` is valid for flat files.

Immediate mode is the default: the webhook acknowledges success only after the
SQLite upsert commits. Buffered development mode commits to memory first,
acknowledges immediately, and writes only dirty identities on the configured
tick; shutdown also flushes. A failed buffered write keeps those identities
pending for retry. Export flushes pending writes first, reads rows in insertion
order, atomically writes `manual_tagged_corpus.jsonl`, and packages that JSONL
with the two approved term banks into `manual_corpus_export.zip`.
An approved record whose identity has no matching `import.json` sentence is a
hard anomaly: the server logs it, rejects the upsert with HTTP 400, and fails
project load or training until the data is corrected. Rejected records may refer
to missing imports but still count toward import-review coverage.

After each upsert, `known_words` and the corrected-text cache
`ranker._tagged_texts` are rebuilt from approved records so approve→reject and
reject→approve transitions stay consistent. Every rebuild uses
`ProjectState.tokenizer_texts()` for the selected tokenizer and
`ProjectState.approved_texts()` for its KenLM. `tokenizer_texts()` keeps
unreviewed imports, replaces approved identities with their corrected text, and
excludes rejected/skipped identities. When approved text is empty, the old LM is
removed; when no tokenizer text remains, the model artifacts are cleared.

The SQLite row stores internal `created_at` and `updated_at` timestamps for
debugging; neither is included in the JSONL export. The legacy CLI `tagger.py`
still writes the old `before`/`tagged` JSON shape. Those records are ignored by
the ranker server; the CLI is no longer interoperable.

---

## Statistical Analysis Tools

### `exploratory_scripts/statistical_tools.py`
Analyze token probability distribution in Gagauz sentences using pre-trained SentencePiece model.

**Usage:**
```bash
python3 exploratory_scripts/statistical_tools.py
```
- Prompts user to enter a Gagauz sentence via terminal
- Press Enter for default sentence: `'dilindä konyuş Moldova'`

**Output Structure:**
```json
{
  "tokens": [
    {
      "piece": "▁dilindä",
      "id": 427,
      "score": -0.0008,
      "prob": 0.999161,
      "type": "independent_token_prob"
    }
  ],
  "aggregated": {
    "mean_independent_prob": 0.987788,
    "min_independent_prob": 0.963428,
    "max_independent_prob": 1.0,
    "true_sequence_probability": 0.939952,
    "total_log_prob": -0.0619,
    "total_token_count": 5,
    "composition": "▁dilindä + ▁kon + yu + ş + ▁Moldova"
  }
}
```

**Token fields:**
- `piece`: Token string from model vocabulary
- `id`: Internal model token ID (integer)
- `score`: Log probability score from model
- `prob`: Independent token probability P(token)
- `type`: Always `"independent_token_prob"`

**Aggregated fields:**
- `mean_independent_prob`: Mean of independent token probabilities
- `min_independent_prob`: Minimum independent probability
- `max_independent_prob`: Maximum independent probability
- `true_sequence_probability`: P(sequence) using chain rule
- `total_log_prob`: Sum of log probabilities
- `total_token_count`: Number of tokens analyzed
- `composition`: Human-readable composition string

### `exploratory_scripts/count_word_occurrences.py`
Count word frequencies across the dehyphenised corpus.
```bash
python3 exploratory_scripts/count_word_occurrences.py
```
Output: `exploratory_scripts/occurences.txt` — `word | count` sorted by frequency descending.

---

## Stage 1 Scripts

### `initial_etl_raw_corpus/mark_files.py`
These scripts perform PDF quality scanning:

1. **Scan all PDFs** in `raw_pdfs/` directory recursively
2. **Check text content per page:** Pages with ≤300 characters are marked as unprocessed
3. **Respect `initial_etl_raw_corpus/skip.json`:** Pages listed there are excluded from quality checks (e.g., covers, ads, blank pages)
4. **Write initial_etl_raw_corpus/registry.json:** Records all processed files with their unprocessable pages
5. **Fail-fast:** Any PDF read error throws exception immediately

**Key distinction:** These scripts only **identify** problematic pages — they don't extract text. The registry serves as a quality report for downstream processing.

---

## SentencePiece Model Training (`exploratory_scripts/sentence_piece_model.py`)

Trains a SentencePiece Unigram model on the Gagauz corpus for subword tokenization.

### Usage
```bash
python3 exploratory_scripts/sentence_piece_model.py
```

### Input
- `initial_etl_raw_corpus/deromanised_corpus.json` — The corpus after Romanian diacritic replacement

### Output
- `exploratory_scripts/gagauz_slm_root.model` — Trained SentencePiece model (Unigram)
- `exploratory_scripts/gagauz_slm_root.vocab` — Vocabulary (8000 pieces)

### Processing Steps
1. Reads `initial_etl_raw_corpus/deromanised_corpus.json`
2. **Filters out** `<candidate>` and `<hyphenated>` XML tags from text
3. **Splits text into sentences** using rule: ends with `.`, `?`, or `!` + next starts with capital letter
4. Trains Unigram model with:
   - `vocab_size=8000`
   - `model_type='unigram'` (good for linguistic roots)
   - `character_coverage=1.0`
   - `byte_fallback=True` (handles special characters)
   - `split_by_whitespace=True` (prevents cross-word merging)
   - Custom user-defined symbols: `„`, `"`, `«`, `»`, `-`

### Notes
- Sentence splitting creates ~41K sentences from 1122 pages
- All XML tags are removed before training (only clean text used)
- Model can encode/decode Gagauz text with high fidelity

---

## Additional Tools

### `exploratory_scripts/n_gram_util.py`
N-gram probability analysis tool. Builds character-level n-gram frequency statistics from the deromanised corpus.

### `ranker_server/lm_validator/`
KenLM-based language model validation:
- `ken_lm_test.py` — Tokenizes corpus with SentencePiece, trains a 3-gram KenLM model, computes perplexity scores
- `model.arpa` / `model.bin` — Pre-trained KenLM model files
- `tokenizer/` — SentencePiece tokenizer files
- `install_steps.txt` — Build instructions for KenLM

### `utils.py`
Shared utilities used across pipeline scripts:
- `load_patterns_file()` — Load and compile regex patterns from text files
- `load_chars_whitelist()` — Load allowed character set
- `load_optional_patterns_file()` — Load optional pattern files with graceful fallback

### `initial_etl_raw_corpus/dehyphenise_util.py`
Core hyphenation detection and resolution logic (imported by `initial_etl_raw_corpus/dehyphenise.py`):
- `dehyphenise_v2()` — Two-pass matching engine (gold truth → auto-match)
- `_HYPHEN_CANDIDATE_RE` — Regex pattern for hyphenated word candidates
- Proper noun detection and preservation

---

## Infrastructure

### `initial_etl_raw_corpus/build_utils/Docker.ingest`
Minimal Python 3.11 container with `PyMuPDF` and `sentencepiece` for running the ETL pipeline (Stages 1-5) in isolated environments. The root `Dockerfile` was removed in the directory refactor.

### `ranker_server/ranker_server_files/Dockerfile.ranker`
Python 3.11-slim container with Flask, kenlm, sentencepiece, and morfessor for the Label Studio ML backend server (Stage 5). See the Stage 5 section for build and run instructions.

---

## Key Design Decisions

1. **Single responsibility:** `initial_etl_raw_corpus/extract_text.py` handles extraction and cleanup only; hyphenated candidate detection is delegated to `initial_etl_raw_corpus/dehyphenise.py` (Stage 3)

2. **XML-embedded output:** Hyphenated candidates stored as `<hyphenated>` tags with typed sub-tags within corpus text fields, created by Stage 3

3. **Frequency preservation:** Each hyphenated candidate occurrence is stored as a separate XML tag in the text

4. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws exception immediately (no silent failures)

5. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that couldn't be read (low text quality), reserved for manual review or future OCR

6. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates)

7. **Gagauz-specific filtering:** Character/pattern validation tailored for Gagauz language (Turkic language with Latin script + diacritics)

8. **Registry-as-source-of-truth:** Stage 2 (`initial_etl_raw_corpus/extract_text.py`) reads files exclusively from `initial_etl_raw_corpus/registry.json` — no automatic directory scanning, ensuring reproducible extraction runs

9. **Rejected pages:** Human-in-the-loop rejection supported via `initial_etl_raw_corpus/rejected_pages.json`; rejected pages retain their extracted text but marked with `status: "Rejected"` for downstream filtering

10. **Romanism tagging:** Unverified Romanian-diacritic words wrapped in `<romanism>` tags by Stage 4 for later re-evaluation as the corpus grows

11. **Two-layer hyphenation resolution:** Stage 3 uses a gold truth layer (`initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt`) before falling back to corpus auto-matching, enabling manual curation of known Gagauz compound words

12. **Typed XML tags:** Resolved hyphenated words preserve their case type (`exact_case` / `lower_case`) and origin (`known-word-bank` / `known-auto-match`) in XML tag names

---

## Code Style

Conventions used throughout this project:

- **Main workflow functions** (API handlers, dispatch, retry): no `_` prefix — `handle_setup()`, `dispatch_batch()`, `retry_active_transactions()`
- **Internal/helper functions** (file I/O, formatting, scoring): `_` prefix — `_load_config()`, `_compute_score()`, `_tags_to_html()`
- **Variables**: self-descriptive names. Avoid cryptic abbreviations — use `label_studio_client` over `ls_client`, `project_name` over `pn`
- **Globals and env vars**: `ALL_CAPS` — `RANKER_PROJECTS_DIR`, `LABEL_STUDIO_API_KEY`
- **Imports**: stdlib first, then third-party, then local
- **No bare tuples for data**: use dicts with named keys instead of bare tuples for all structured data (e.g. `{"idx": i, "score": s}` over `(i, s)`)

## Common Pitfalls

- **Hyphenated candidates are intentional:** Not bugs — they're features stored as XML tags in corpus text
- **Corpus is conservative:** Only 100% verified words included; uncertain cases embedded as `<hyphenated>` tags (Stage 3)
- **Registry lists all files:** Every processed PDF appears in initial_etl_raw_corpus/registry.json — empty `unprocessed_pages` means success, not omission
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that couldn't be read (low text), reserved for manual review or future OCR — not content filtering
- **Counting candidates:** Count `<hyphenated>` XML tags in `initial_etl_raw_corpus/dehyphenised_corpus.json` text fields

- **Registry dependency:** `initial_etl_raw_corpus/extract_text.py` depends entirely on `initial_etl_raw_corpus/registry.json` — it does not scan directories for PDFs. Run `initial_etl_raw_corpus/mark_files.py` first to generate registry.
- **Status field:** Omitted for "New" pages; only written as `"status": "Rejected"` for pages in `initial_etl_raw_corpus/rejected_pages.json`
- **Romanism tags:** `<romanism>` tags in Stage 4 output mark words with Romanian diacritics that failed corpus verification; revisit these as the corpus grows
- **Known word bank:** Populate `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` with known Gagauz compound words to improve Stage 3 gold truth matching
