# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. Extracts verified text from PDFs while separating hyphenated word candidates for downstream validation.

---

## Pipeline Context

This is a **4-stage pipeline**:

1. **Stage 1** (`mark_files.py`): Scans PDFs, identifies low-text pages, writes `registry.json`
2. **Stage 2** (`extract_text.py`): Reads `registry.json` as sole source of truth, extracts/cleans text from listed files, outputs corpus with optional page `status` field; supports `rejected_pages.json` for marking pages as rejected
3. **Stage 3** (`dehyphenise.py`): Detects hyphenated word patterns, validates against corpus words and known word bank, wraps unresolved candidates in `<hyphenated>` XML tags, outputs dehyphenised corpus
4. **Stage 4** (`deromanise.py`): Replaces Romanian diacritics (șțȘȚ) with Gagauz equivalents (şţŞŢ) where verified in corpus; tags unverified words with `<romanism>` tags

---

## Configuration Files

| File | Purpose |
|------|---------|
| `extract_text_files/allowed_chars.txt` | Defines valid character set for Gagauz alphabet (including diacritics) |
| `extract_text_files/allowed_patterns.txt` | Regex patterns for valid word structures (e.g., numbered suffixes) |
| `extract_text_files/not_allowed_patterns.txt` | Regex patterns to remove (URLs, emails, etc.) |
| `extract_text_files/transformations.txt` | String replacement rules for OCR error correction |
| `dehyphenise_files/known_hyphenated_word_patterns.txt` | Regex patterns for known hyphenated words (e.g., "Premyer-ministru") |
| `dehyphenise_files/known_word_bank.txt` | Word bank used as gold truth for hyphenation resolution (Stage 3) |
| `registry.json` | Input: lists all processed files + pages that couldn't be ingested |
| `skip.json` | Input (Stage 1): pages to exclude from quality checks (e.g., covers, ads) |
| `rejected_pages.json` | Input (Stage 2): pages to mark with status "Rejected" (human-in-the-loop rejection) |
| `raw_corpus.json` | Stage 2: extracted + cleaned text corpus (no XML tags; pages have optional `status` field) |
| `dehyphenised_corpus.json` | Stage 3: corpus with `<hyphenated>` XML tags, `dehyphenised_auto` resolved word list |
| `dehyphenised_failed.json` | Stage 3: candidates not found in corpus |
| `deromanised_corpus.json` | Stage 4: corpus with Romanian diacritics replaced + `<romanism>` tags |
| `gagauz_slm_root.model` | SentencePiece model for tokenization |
| `gagauz_slm_root.vocab` | Model vocabulary (~8000 pieces) |
| `statistical_tools.py` | Token probability analysis tool |
| `count_word_occurrences.py` | Word frequency counter across corpus |
| `occurences.txt` | Output of `count_word_occurrences.py` — word frequency table |

---

## Workflow

### 1. Registry Loading
- Reads `registry.json` to identify pages that **couldn't be ingested** in previous runs
- Pages listed in `unprocessed_pages` are **skipped** during extraction
- Registry serves as a **notation system** for manual review or future OCR integration
- **All processed files appear in registry** — even if all pages were successfully ingested (empty `unprocessed_pages` array)
- Fail-fast on missing or invalid registry file

### 2. Rejected Pages Loading
- Reads `rejected_pages.json` (optional) to identify pages rejected by human review
- Pages listed in the reject file have `status: "Rejected"` in the output corpus
- If a page is not in the reject file, the `status` field is omitted (interpreted as "New")
- Rejected pages still have their text extracted — status is for downstream filtering only

### 3. Text Extraction
- Reads file list directly from `registry.json` entries (no directory scanning)
- Uses PyMuPDF (`fitz`) to extract raw text per page
- Skips pages listed in registry's `unprocessed_pages` (marked as low-quality/unreadable)
- Constructs file paths by joining `directory` + `file_name` from each registry entry
- Fails fast if a registry-listed file does not exist

### 4. Text Cleanup
Multi-stage cleaning pipeline:

**Stage 1 — Pattern Removal:** Remove URLs, emails, and other unwanted patterns via regex (`not_allowed_patterns.txt`)

**Stage 2 — Transformations:** Apply string replacements (`transformations.txt`) for OCR corrections and punctuation normalization

**Stage 3 — Word Filtering:** Validate each word against:
- Allowed character set (`allowed_chars.txt`)
- Allowed pattern regexes (`allowed_patterns.txt`)
- Words classified as: `YES` (include), `NO` (reject), `PARTIAL` (log for review)

### 5. Output Generation (Stage 2)
- **Main corpus:** `raw_corpus.json` — verified clean words, no XML tags

### 6. Hyphenated Word Handling (Stage 3 — dehyphenise.py)
- **Detection:** Words containing `-` between letter sequences trigger hyphenated pair detection
- **Normalisation:** Whitespace around hyphens is collapsed (e.g., `word - word` → `word-word`)
- **Layer 1 — Gold Truth:** Matches against `known_word_bank.txt` (exact case → lowercase)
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
- **Output:** `dehyphenised_corpus.json` (main corpus) + `dehyphenised_failed.json` (unresolved candidates)

### 7. Deromanisation (Stage 4 — deromanise.py)
- **Input:** Reads `dehyphenised_corpus.json` by default (`--input` flag to override)
- **Output:** Writes `deromanised_corpus.json` by default (`--output` flag to override)
- **Detection:** Words containing Romanian diacritics (șțȘȚ) are identified
- **Replacement:** If the Gagauz-corrected word exists in the corpus, it's replaced and `dehyphenised_auto` entries are updated
- **Tagging:** Unverified words are wrapped in `<romanism>original_text</romanism>` tags for later review
- **Skip:** Tokens already within `<hyphenated>` or `<romanism>` tags are not reprocessed

---

## Output Schemas

### `raw_corpus.json`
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
- **status** (optional): Omitted for "New" pages; `"Rejected"` if page was listed in `rejected_pages.json`

### `dehyphenised_corpus.json`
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
- Same structure as `raw_corpus.json` but with `dehyphenised_auto` field:
  - **dehyphenised_auto**: Words resolved by gold truth or auto-match
  - `word`: The combined word (without hyphen)
  - `case_type`: Either `"exact_case"` or `"lower_case"`
- **text:** Updated text with known hyphenated words resolved; unresolved sub-words remain in `<hyphenated>` tags with `<unknown>` markers

### `dehyphenised_failed.json`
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

### `registry.json` (Stage 1 Output / Stage 2 Input)
```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "directory": "./raw_pdfs",
      "unprocessed_pages": [0, 1, 2]
    },
    {
      "file_name": "fully_processed.pdf",
      "directory": "./raw_pdfs",
      "unprocessed_pages": []
    }
  ]
}
```
- `files`: Array of **all** PDF processing entries
- `file_name`: PDF basename
- `directory`: Source directory path (relative to script location)
- **Full path construction:** Join `directory` + `file_name` to get complete relative filepath (e.g., `"./raw_pdfs"` + `"example.pdf"` = `"./raw_pdfs/example.pdf"`)
- `unprocessed_pages`: 0-based page indices that **couldn't be ingested** (low text quality)
- **Purpose:** Notation for manual review or future OCR re-ingestion
- **All files listed:** Every processed PDF appears here — empty `unprocessed_pages` = all pages successfully ingested

### `deromanised_corpus.json`
Same structure as `dehyphenised_corpus.json` with:
- Romanian diacritics replaced with Gagauz equivalents
- Unverified words wrapped in `<romanism>original</romanism>` tags
- `dehyphenised_auto` entries updated if their words were corrected

---

## Usage

### Stage 1 — Scan PDFs and generate registry
```bash
python3 mark_files.py
```

### Stage 2 — Extract and clean text
```bash
python3 extract_text.py [--corpus-location raw_corpus.json] [--registry ./registry.json] [--rejected-pages rejected_pages.json]
```

### Stage 3 — Dehyphenate
```bash
python3 dehyphenise.py
```

### Stage 4 — Deromanise
```bash
python3 deromanise.py [--input dehyphenised_corpus.json] [--output deromanised_corpus.json]
```

---

## Statistical Analysis Tools

### `statistical_tools.py`
Analyze token probability distribution in Gagauz sentences using pre-trained SentencePiece model.

**Usage:**
```bash
python3 statistical_tools.py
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

### `count_word_occurrences.py`
Count word frequencies across the dehyphenised corpus.
```bash
python3 count_word_occurrences.py
```
Output: `occurences.txt` — `word | count` sorted by frequency descending.

---

## Stage 1 Scripts

### `mark_files.py`
These scripts perform PDF quality scanning:

1. **Scan all PDFs** in `raw_pdfs/` directory recursively
2. **Check text content per page:** Pages with ≤300 characters are marked as unprocessed
3. **Respect skip.json:** Pages listed in `skip.json` are excluded from quality checks (e.g., covers, ads, blank pages)
4. **Write registry.json:** Records all processed files with their unprocessable pages
5. **Fail-fast:** Any PDF read error throws exception immediately

**Key distinction:** These scripts only **identify** problematic pages — they don't extract text. The registry serves as a quality report for downstream processing.

---

## SentencePiece Model Training (`sentence_piece_model.py`)

Trains a SentencePiece Unigram model on the Gagauz corpus for subword tokenization.

### Usage
```bash
python3 sentence_piece_model.py
```

### Input
- `deromanised_corpus.json` — The corpus after Romanian diacritic replacement

### Output
- `gagauz_slm_root.model` — Trained SentencePiece model (Unigram)
- `gagauz_slm_root.vocab` — Vocabulary (8000 pieces)

### Processing Steps
1. Reads `deromanised_corpus.json`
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

### `n_gram_util.py`
N-gram probability analysis tool. Builds character-level n-gram frequency statistics from the deromanised corpus.

### `lm_validator/`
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

### `dehyphenise_util.py`
Core hyphenation detection and resolution logic (imported by `dehyphenise.py`):
- `dehyphenise_v2()` — Two-pass matching engine (gold truth → auto-match)
- `_HYPHEN_CANDIDATE_RE` — Regex pattern for hyphenated word candidates
- Proper noun detection and preservation

---

## Infrastructure

### Dockerfile
Minimal Python 3.11 container with `PyMuPDF` and `sentencepiece` for running the pipeline in isolated environments.

---

## Key Design Decisions

1. **Single responsibility:** `extract_text.py` handles extraction and cleanup only; hyphenated candidate detection is delegated to `dehyphenise.py` (Stage 3)

2. **XML-embedded output:** Hyphenated candidates stored as `<hyphenated>` tags with typed sub-tags within corpus text fields, created by Stage 3

3. **Frequency preservation:** Each hyphenated candidate occurrence is stored as a separate XML tag in the text

4. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws exception immediately (no silent failures)

5. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that couldn't be read (low text quality), reserved for manual review or future OCR

6. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates)

7. **Gagauz-specific filtering:** Character/pattern validation tailored for Gagauz language (Turkic language with Latin script + diacritics)

8. **Registry-as-source-of-truth:** Stage 2 (`extract_text.py`) reads files exclusively from `registry.json` — no automatic directory scanning, ensuring reproducible extraction runs

9. **Rejected pages:** Human-in-the-loop rejection supported via `rejected_pages.json`; rejected pages retain their extracted text but marked with `status: "Rejected"` for downstream filtering

10. **Romanism tagging:** Unverified Romanian-diacritic words wrapped in `<romanism>` tags by Stage 4 for later re-evaluation as the corpus grows

11. **Two-layer hyphenation resolution:** Stage 3 uses a gold truth layer (`known_word_bank.txt`) before falling back to corpus auto-matching, enabling manual curation of known Gagauz compound words

12. **Typed XML tags:** Resolved hyphenated words preserve their case type (`exact_case` / `lower_case`) and origin (`known-word-bank` / `known-auto-match`) in XML tag names

---

## Common Pitfalls

- **Hyphenated candidates are intentional:** Not bugs — they're features stored as XML tags in corpus text
- **Corpus is conservative:** Only 100% verified words included; uncertain cases embedded as `<hyphenated>` tags (Stage 3)
- **Registry lists all files:** Every processed PDF appears in registry.json — empty `unprocessed_pages` means success, not omission
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that couldn't be read (low text), reserved for manual review or future OCR — not content filtering
- **Counting candidates:** Count `<hyphenated>` XML tags in `dehyphenised_corpus.json` text fields

- **Registry dependency:** `extract_text.py` depends entirely on `registry.json` — it does not scan directories for PDFs. Run `mark_files.py` first to generate registry.
- **Status field:** Omitted for "New" pages; only written as `"status": "Rejected"` for pages in `rejected_pages.json`
- **Romanism tags:** `<romanism>` tags in Stage 4 output mark words with Romanian diacritics that failed corpus verification; revisit these as the corpus grows
- **Known word bank:** Populate `known_word_bank.txt` with known Gagauz compound words to improve Stage 3 gold truth matching
