# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. The pipeline extracts verified text, records uncertain hyphenation and Romanian-diacritic cases as structured tags, and exports sentence-level tasks for manual curation in Label Studio.

## Repository rules for LLM agents

- **NEVER push commits.** Do not run `git push`, update remotes, or publish commits/tags/releases in any way.
- Commits stay local, and only when the human explicitly asks.

## Line endings and whitespace (required)

Windows-compatible text hygiene is a repository requirement, not a preference.

- Git stores LF internally for text files.
- `.gitattributes` checks Markdown and Windows batch files out as CRLF for Windows users.
- Python, shell, Docker, JSON, and exact character/data files stay LF so Linux/Docker execution and character whitelists are not altered.
- `.editorconfig` enforces UTF-8, final newlines, and trailing-whitespace removal in editors.
- Do not add NBSP, BOM, zero-width, or Unicode line-separator characters. Use plain ASCII spaces and newlines.

---

## Repository layout

- `raw_pdfs/` — source PDFs (read-only input).
- `initial_etl_raw_corpus/` — Stages 1-5 scripts, ETL configuration, generated corpus artifacts, and ingestion build files under `initial_etl_raw_corpus/build_utils/`.
- `ranker_server/` — Flask ranker entry point, `ranker_server/ranker_server_files/` (including `nlp/`), `ranker_server/lm_validator/`, tests, and ranker build files under `ranker_server/build_utils/`.
- `exploratory_scripts/` — standalone statistical and model-training tools.
- `README.md`, `USAGE.md`, `GENERAL-PLAN.md`, `HANDOFF.md` — documentation.

## Pipeline

The pipeline has five unversioned stages. Each stage is self-contained and reads the previous stage's output file.

### Run order

Run the stages from `initial_etl_raw_corpus/` so relative config paths and output files resolve correctly:

```bash
cd initial_etl_raw_corpus
python mark_files.py --directory ../raw_pdfs
python extract_text.py
python dehyphenise.py
python deromanise.py
python labelstudio_export.py
```

All pipeline artifacts are written under `initial_etl_raw_corpus/`.

### Data model

- **Stage 2 output** (`initial_etl_raw_corpus/raw_corpus.json`) is plain text plus optional informational `url`, `email`, and `phone` tags; there is no page `status`.
- **Stage 3+ pages** keep plain text and add a `tags` array only to pages that have entries. Tags are per distinct word per page; `word` is the word with surrounding punctuation removed and always exists in `text`.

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

Unresolved hyphenated candidates are written to `initial_etl_raw_corpus/dehyphenised_failed.json` as:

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

**Stage 1 — `initial_etl_raw_corpus/mark_files.py` (registry).**
Scans `raw_pdfs/` recursively, marks pages with `len(text) <= threshold`, and writes `initial_etl_raw_corpus/registry.json` (`file_name`, `relative_path`, `directory`, `unprocessed_pages`). Run from `initial_etl_raw_corpus/`. CLI: `--directory/-d` (default `./raw_pdfs`; use `../raw_pdfs` for the repository input), `--registry/-r` (default `./registry.json`), `--threshold/-t` (default `300`), `--skip/-s` (default `./skip.json`). The skip map uses the full POSIX relative file path (for flat layouts this is just the basename) to 0-based page indices excluded from the low-text check. `relative_path` is the POSIX directory prefix only: `""` for a flat file, `"2014/books"` for a nested file; it never contains the file name.

**Stage 2 — `initial_etl_raw_corpus/extract_text.py` (clean text).**
Reads `initial_etl_raw_corpus/registry.json` as the file list, rebuilds each PDF path from `directory` + `relative_path` + `file_name`, extracts text with PyMuPDF, and writes plain text plus optional `url`/`email`/`phone` tags. Cleanup: joins soft hyphens, applies comment-aware multiline blacklist patterns (boilerplate only; date-header lines are preserved) with a horizontal-space collapse, applies `initial_etl_raw_corpus/extract_text_files/transformations.txt` as ordered plain substring replacements, then detects URL/email/phone tags before token filtering. Same-type absorption drops a shorter tag when it is a strict substring of a longer same-type tag on the same page; different-type tags on identical spans are kept, absorbed spans still bypass the word filter, and stats count surviving tags. Tokens overlapping a tag span bypass the word filter, so `@`, `#`, and `=` are kept. Remaining tokens use a two-stage filter: allowed characters first, `initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt` as fallback. Uppercase `Q` is allowed; `q`, `w`, and `x` are kept. Illegal characters are reported to the console grouped by character. Stats include `url_tags`, `email_tags`, and `phone_tags`.

**Stage 3 — `initial_etl_raw_corpus/dehyphenise.py` (hyphenation).**
Two passes with a freshly rebuilt vocabulary before each pass. Resolution precedence is **P → R → B → A → C**: proper terms/names are preserved and tagged; reduplicated hyphenated words (equal case-insensitive parts whose repeated part is a known word, e.g. `biri-biri`) are preserved and tagged `hyphenised-reduplication` without dehyphenisation; known hyphenated terms (dedicated DB + regex patterns, exact then lowercase) are kept, with `hyphenated-multi-variant` when the whole-word join is also known; whole-word joins are committed automatically; otherwise variant matching and greedy partial joins are tried. Partial joins keep unresolved hyphens and remain `hyphenised`. Informational `url`, `email`, and `phone` words are skipped and their tags are preserved through stale checks. Tag retargeting and `(page, word, type)` dedupe make reruns safe. Also writes `initial_etl_raw_corpus/dehyphenised_failed.json`.

**Stage 4 — `initial_etl_raw_corpus/deromanise.py` (Romanian diacritics).**
Option B whole-word verification: `ș ț Ș Ț` map to `ş ţ Ş Ţ`. A candidate first consults `initial_etl_raw_corpus/deromanise_files/known_false_romanianisms.txt` (a missing file means an empty bank); a normalized bank hit replaces every whole-word occurrence and adds informational `deromanised-auto`. Otherwise a correction is committed only when the corrected lowercase word is already known in the corpus. No hyphenation logic, and `dehyphenised_auto` is **not** updated. Words carrying `url`, `email`, `phone`, or `deromanised-auto` tags are skipped and never get `romanism` tags. Unverified words stay in the text and get a `romanism` tag (no `candidate`).

**Stage 5 — `initial_etl_raw_corpus/labelstudio_export.py` (export).**
Reads Stage 4 output and emits a plain JSON task list for import into the text-tagger/Label Studio project. Uses an inline sentence splitter (sentences never span pages) and whole-word tag matching (exact case first, then case-insensitive). `url`, `email`, and `phone` tags use exact substring matching so phone numbers with spaces are found. Emits all tag types and all overlapping occurrences as offset tags; tags that cannot be located are counted in console stats. No `predictions`, no `status`.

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
| 2 | `initial_etl_raw_corpus/raw_corpus.json` |
| 3 | `initial_etl_raw_corpus/dehyphenised_corpus.json`, `initial_etl_raw_corpus/dehyphenised_failed.json` |
| 4 | `initial_etl_raw_corpus/deromanised_corpus.json` |
| 5 | `initial_etl_raw_corpus/labelstudio_import.json` |

### URL/email/phone tagging

Stage 2 keeps URL, email, and phone text in the corpus and tags it as `url`, `email`, or `phone`. Detection runs after transformations and before token filtering; URLs/emails are trimmed of trailing punctuation and phone numbers are conservative (8-12 digits, spaces/dashes only). Same-type absorption drops a tag whose word is a strict substring of a longer same-type tag on the same page; different-type tags on identical spans are kept, absorbed spans still bypass the word filter, and the tag stats count survivors. Tagged token spans bypass the word filter. Stages 3-5 preserve, skip, and export these tags.

---

## Label Studio curation export

Generate the import file with the Stage 5 script:

```bash
cd initial_etl_raw_corpus
python labelstudio_export.py
```

Import `initial_etl_raw_corpus/labelstudio_import.json` into Label Studio. Paste the labeling interface from `ranker_server/label_studio_golden_corpus_config.txt` into **Settings → Labeling Interface**. The interface shows the original sentence on the left and an editable corrected-text pane on the right, with file/page metadata and an optional `Rejected` choice.

Each exported task contains `raw_text`, `file_name`, `relative_path`, `page_nr`, `sentence_index`, `total_sentences`, `file_line`, `page_line`, and offset `tags`. Tags use:

```json
{ "left_pos": 0, "right_pos": 14, "type": "hyphenised", "candidates": [] }
```

---

## ML backend server (`ranker_server/ranker_server.py`)

Flask server implementing the Label Studio Machine Learning backend. It provides real-time scoring for task sorting and full-corpus model retraining.

**Async full-corpus ranking:** After each background training rebuild, every undispatched sentence is scored once with `score_sentence()`, sorted by descending score, and cached. Batch dispatch and `/push` consume that cache in order. Novelty ordering is only a startup/pre-training fallback when no cached ranking exists; there is no separate novelty-first/top-2000 re-scoring pass. With a trained LM the score is `(0.7 * log(max(perplexity, 1.0)) + 0.3 * novelty_count) / 100.0`; without one it is `novelty_count / (1.0 + novelty_count)`. Per-sentence scoring breakdowns are logged. Each `/predict` also logs `predict diagnostics` with `score`, score `mode`, `model_phase`, `known_words`, `unique_words`, `novelty`, `novelty_ratio`, and sentence-level `sentence_perplexity`; the per-word perplexity log is diagnostic only and is not the value used by the score. If a sentence causes a scoring error (e.g., KenLM numerical overflow), it is logged to `problems.txt` and skipped; the server continues.

**Durable dispatch state:** Each project keeps its dispatch registry in `<project>/dispatch.sqlite3` (SQLite, WAL mode). One transaction represents one dispatched batch; item identities are `(file_name, relative_path, page_nr, sentence_index)`. `in_progress` and `fail` are unprocessed, `success` is processed, and pending work is derived from `import.json` minus every claimed identity. Failed transactions retry every 5 seconds with the same transaction ID, including interrupted `in_progress` work after restart. The ranker does not reconcile dispatch state by listing Label Studio tasks.

**Training:** One selected tokenizer is used per server process. Set `RANKER_TOKENIZER` to `morph` (default) or `spm` before starting the server; changing it requires a restart and a retrain. On every rebuild, the selected tokenizer learns from non-empty `import.json` sentences; approved corrections replace matching identities, identities with rejected/skipped manual records are excluded, and unreviewed identities stay in. KenLM learns only from approved sentences. Once every import identity has a manual record (approved or rejected/skipped) and approved text exists, the server runs the final approved-only retrain and sets `model_phase` to `approved_only` in `config.json`. Later corrections use the same tokenizer corpus and approved-only KenLM rules. `model_phase` is lifecycle metadata and does not select the tokenizer corpus. If approved data becomes empty, no stale KenLM is kept: the old LM is removed and the tokenizer is rebuilt from remaining unreviewed imports. If no tokenizer sentences remain, the model artifacts are cleared and scoring uses the novelty fallback.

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
# Listening on http://0.0.0.0:8080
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
| `LABEL_STUDIO_URL` | required | Ranker-to-text-tagger URL, normally `http://host.docker.internal:8080`; no default |
| `LABEL_STUDIO_API_KEY` | `""` | Label Studio API key for SDK authentication |
| `RANKER_PORT` | `8080` | Server listen port |
| `RANKER_PROJECTS_DIR` | `ranker_projects` | Directory containing per-project config and data |
| `RANKER_TOKENIZER` | `morph` | Scoring/training tokenizer: `morph` or `spm`; restart and retrain after changing |

**Setup in Label Studio:**
- Settings → Machine Learning → Add Model → `http://host.docker.internal:8081`
  when Label Studio runs in Docker
- Captures project ID automatically from `/setup` and `/webhook` requests

### Local Docker development (`ranker_server/build_utils/RUN.bat`)

`RUN.bat` is the local development entry point:

```bat
copy ranker_server\ranker_server_files\.env.template ranker_server\ranker_server_files\.env
REM fill in LABEL_STUDIO_API_KEY; LABEL_STUDIO_URL already points to text-tagger on 8080
ranker_server\build_utils\RUN.bat
```

It runs an optional `pre_run.local.bat`, refreshes
`labelstudio_import.json`, builds the image, and starts the `gagauz-ranker`
container with host port `8081` mapped to container `8080`. text-tagger
reaches it at `http://host.docker.internal:8081`; the ranker reaches
text-tagger at `http://host.docker.internal:8080`. Copy `pre_run.bat.template` to
`pre_run.local.bat` for machine-specific file copies; the local file is ignored.

### Docker container (`ranker_server/ranker_server_files/Dockerfile.ranker`)

Self-contained container for the ML backend server. Compose is kept as a
deployment reference; local development should use `RUN.bat`.

```bash
# Build
docker build -f ranker_server/ranker_server_files/Dockerfile.ranker -t gagauz-ranker ranker_server

# Run with persisted state and host port 8081
docker run -d \
  --name gagauz-ranker \
  -p 8081:8080 \
  --env-file ranker_server/ranker_server_files/.env \
  -v ranker_projects:/workspace/ranker_projects \
  gagauz-ranker
```

Container contents:
- Python 3.11-slim base with kenlm, sentencepiece, morfessor, Flask
- `ranker_server/ranker_server.py`, `ranker_server/ranker_server_files/` (including `nlp/`), `ranker_server/lm_validator/`
- Mount `ranker_projects` at `/workspace/ranker_projects` to persist project state
- Communicates with text-tagger via `LABEL_STUDIO_URL=http://host.docker.internal:8080`

### Shared state

The ranker server stores both approved and rejected reviews in the per-project `manual_corpus.sqlite3` database. `manual_tagged_corpus.jsonl` is an output-only JSONL artifact produced while building the `POST /<project_id>/export` ZIP; the server never reads either export at startup and does not migrate old JSON into SQLite. The ZIP also contains `known_hyphenated_words.txt` and `known_false_romanianisms.txt`, built only from approved records. Records use plain text plus explicit `tags` and a `source` block for traceability; there is no legacy `before`/`tagged` schema support. The JSONL member is one compact JSON object per line, with no enclosing array and a trailing newline after the final record:

```jsonl
{"original":"vakținasını vermäk ...","corrected":"vakținasını vermäk ...","rejected":false,"author":"user","source":{"file_name":"book.pdf","relative_path":"2014","page_nr":2,"sentence_index":3,"total_sentences":12},"tags":[{"left_pos":0,"right_pos":11,"type":"romanism","candidates":[],"original":"vakținasını"}]}
{"original":"Broken sentence.","corrected":null,"rejected":true,"author":"user","source":{"file_name":"book.pdf","relative_path":"2014","page_nr":2,"sentence_index":4,"total_sentences":12}}
```

Records are identified by `(source.file_name, source.relative_path, source.page_nr, source.sentence_index)`. The SQLite primary key prevents duplicate identities; a repeated approval or rejection replaces the row, preserving `created_at` and refreshing `updated_at`, and moves it to the end of export order. The latest submission wins regardless of approved/rejected state. Incoming records with a missing/empty `file_name` or invalid numeric coordinates are rejected with HTTP 400 before memory, disk, or training caches are changed. An empty `relative_path` is valid for flat files.

The webhook acknowledges success only after the SQLite upsert commits. A failed write returns HTTP 500 and leaves memory, caches, dataset revision, and stored rows unchanged. Export reads committed rows in insertion order, atomically writes `manual_tagged_corpus.jsonl`, and packages that JSONL with the two approved term banks into `manual_corpus_export.zip`. An approved record whose identity has no matching `import.json` sentence is a hard anomaly: the server logs it, rejects the upsert with HTTP 400, and fails project load or training until the data is corrected. Rejected records may refer to missing imports but still count toward import-review coverage.

After each upsert, `known_words` and the corrected-text cache `ranker._tagged_texts` are rebuilt from approved records so approve→reject and reject→approve transitions stay consistent. Every rebuild uses `ProjectState.tokenizer_texts()` for the selected tokenizer and `ProjectState.approved_texts()` for its KenLM. `tokenizer_texts()` keeps unreviewed imports, replaces approved identities with their corrected text, and excludes rejected/skipped identities. When approved text is empty, the old LM is removed; when no tokenizer text remains, the model artifacts are cleared.

The SQLite row stores internal `created_at` and `updated_at` timestamps for debugging; neither is included in the JSONL export.

---

## Statistical and exploratory tools

### `exploratory_scripts/statistical_tools.py`
Analyze token probability distribution in Gagauz sentences using the pre-trained SentencePiece model.

```bash
python3 exploratory_scripts/statistical_tools.py
```

Prompts for a Gagauz sentence via terminal; press Enter for the default sentence. Outputs token pieces, token IDs, log probabilities, independent token probabilities, and aggregated sequence statistics.

### `exploratory_scripts/count_word_occurrences.py`
Count word frequencies across the dehyphenised corpus.

```bash
python3 exploratory_scripts/count_word_occurrences.py
```

Output: `exploratory_scripts/occurences.txt` — `word | count` sorted by frequency descending. The output file is generated and ignored.

### `exploratory_scripts/n_gram_util.py`
N-gram probability analysis tool. Builds character-level n-gram frequency statistics from the deromanised corpus.

### `exploratory_scripts/sentence_piece_model.py`
Trains a SentencePiece Unigram model on the deromanised corpus for subword tokenization.

```bash
python3 exploratory_scripts/sentence_piece_model.py
```

Input: `initial_etl_raw_corpus/deromanised_corpus.json`.
Outputs: `exploratory_scripts/gagauz_slm_root.model` and `exploratory_scripts/gagauz_slm_root.vocab`.

Training uses `vocab_size=8000`, `model_type='unigram'`, `character_coverage=1.0`, `byte_fallback=True`, `split_by_whitespace=True`, and custom user-defined symbols `„`, `"`, `«`, `»`, `-`. Sentence splitting creates sentences from the corpus text; no XML tags exist in the current corpus.

### `ranker_server/lm_validator/`
KenLM-based language model validation:
- `ken_lm_test.py` — Tokenizes corpus with SentencePiece, trains a 3-gram KenLM model, computes perplexity scores
- `model.arpa` / `model.bin` — Pre-trained KenLM model files
- `tokenizer/` — SentencePiece tokenizer files
- `install_steps.txt` — Build instructions for KenLM

---

## Infrastructure

### `initial_etl_raw_corpus/build_utils/Docker.ingest`
Minimal Python 3.11 container with `PyMuPDF` for running the ETL pipeline (Stages 1-5) in isolated environments. `RUN.bat` builds the image, runs it against mounted `raw_pdfs/`, and copies artifacts into `output/`. Machine-specific file refresh belongs in `pre_run.local.bat`, copied from `pre_run.bat.template`.

### `ranker_server/ranker_server_files/Dockerfile.ranker`
Python 3.11-slim container with Flask, kenlm, sentencepiece, and morfessor for the Label Studio ML backend server. See the ML backend section for build and run instructions.

---

## Key design decisions

1. **Single responsibility:** `initial_etl_raw_corpus/extract_text.py` handles extraction and cleanup only; hyphenated candidate detection is delegated to `initial_etl_raw_corpus/dehyphenise.py` (Stage 3).

2. **Plain text plus tag metadata:** Stages 3-4 keep corpus text plain and store uncertain spans in a structured per-page `tags` array; no XML is embedded in text.

3. **Frequency preservation:** Each distinct tagged word per page is stored once in `tags`; Stage 5 expands tags back to all sentence occurrences during export.

4. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws an exception immediately (no silent failures).

5. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that could not be read (low text quality), reserved for manual review or future OCR.

6. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates, tasks).

7. **Gagauz-specific filtering:** Character/pattern validation tailored for the Gagauz language (Turkic language with Latin script + diacritics).

8. **Registry-as-source-of-truth:** Stage 2 reads files exclusively from `initial_etl_raw_corpus/registry.json` — no automatic directory scanning, ensuring reproducible extraction runs.

9. **Romanism tagging:** Unverified Romanian-diacritic words receive `romanism` tags by Stage 4 for later re-evaluation as the corpus grows.

10. **Layered hyphenation resolution:** Stage 3 uses the precedence P → R → B → A → C (proper terms/names, reduplication, known terms, automatic joins, variant/partial joins).

11. **Offset-only ranker tags:** The ranker consumes `left_pos`/`right_pos` spans; word-only tags are rejected as malformed.

---

## Code style

Conventions used throughout this project:

- **Main workflow functions** (API handlers, dispatch, retry): no `_` prefix — `handle_setup()`, `dispatch_batch()`, `retry_active_transactions()`
- **Internal/helper functions** (file I/O, formatting, scoring): `_` prefix — `_load_config()`, `_compute_score()`, `_tags_to_html()`
- **Variables:** self-descriptive names. Avoid cryptic abbreviations — use `label_studio_client` over `ls_client`, `project_name` over `pn`
- **Globals and env vars:** `ALL_CAPS` — `RANKER_PROJECTS_DIR`, `LABEL_STUDIO_API_KEY`
- **Imports:** stdlib first, then third-party, then local
- **No bare tuples for data:** use dicts with named keys instead of bare tuples for all structured data (e.g. `{"idx": i, "score": s}` over `(i, s)`)

## Common pitfalls

- **Tagged candidates are intentional:** Uncertain hyphenated and Romanian-diacritic words are features stored in the per-page `tags` array.
- **Corpus text is plain:** Do not expect XML tags in `text`; read `tags` for uncertain spans.
- **Registry lists all files:** Every processed PDF appears in `initial_etl_raw_corpus/registry.json` — empty `unprocessed_pages` means success, not omission.
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that could not be read (low text), reserved for manual review or future OCR — not content filtering.
- **Registry dependency:** `initial_etl_raw_corpus/extract_text.py` depends entirely on `initial_etl_raw_corpus/registry.json` — it does not scan directories for PDFs. Run `initial_etl_raw_corpus/mark_files.py` first to generate the registry.
- **Known word bank:** Populate `initial_etl_raw_corpus/dehyphenise_files/known_word_bank.txt` with known Gagauz compound words to improve Stage 3 gold-truth matching.

## Tests

Run the canonical ranker and pipeline tests from `ranker_server/`:

```bash
cd ranker_server
python3 -B -m unittest discover -s tests -p 'test_*.py'
```

Or target the largest suites:

```bash
cd ranker_server
python3 -B -m unittest tests.test_ranker_server tests.test_e2e_alignment
```

The strict lorem integration test bootstraps its own dependencies and is included in the normal suite:

```bash
cd ranker_server
python3 -B -m unittest tests.test_ranker_ranking_lorem.StrictLoremRankingTests -v
```

On first run it installs Morfessor into the ignored `ranker_server/tests/.test-deps` folder and uses existing KenLM binaries when found; if they are missing, it builds KenLM there. No environment variables or manual setup are required. Do not commit KenLM binaries or generated models; the repository tracks only the text fixture at `ranker_server/tests/fixtures/lorem_ipsum.txt`.
