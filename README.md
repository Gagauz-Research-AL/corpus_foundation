# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. Extracts verified text from PDFs while separating hyphenated word candidates for downstream validation.

---

## Pipeline Context

This is a **4-stage pipeline**:

1. **Stage 1** (`mark_files.py`): Scans PDFs, identifies low-text pages, writes `registry.json`
2. **Stage 2** (`extract_text.py`): Reads registry.json as sole source of truth, extracts/cleans text from listed files, outputs corpus with optional page `status` field; supports `rejected_pages.json` for marking pages as rejected
3. **Stage 3** (`dehyphenise.py`): Detects hyphenated word patterns, wraps them as `<candidate>` XML tags, validates candidates (exact case → lowercase), outputs dehyphenised corpus
4. **Stage 4** (`deromanise.py`): Replaces Romanian diacritics (șțȘȚ) with Gagauz equivalents (şţŞŢ) where verified in corpus; tags unverified words with `<romanism>` tags

---

## Configuration Files

| File | Purpose |
|------|---------|
| `allowed_chars.txt` | Defines valid character set for Gagauz alphabet (including diacritics) |
| `allowed_patterns.txt` | Regex patterns for valid word structures (e.g., numbered suffixes) |
| `not_allowed_patterns.txt` | Regex patterns to remove (URLs, emails, etc.) |
| `transformations.txt` | String replacement rules for OCR error correction |
| `known_hyphenated_word_patterns.txt` | Regex patterns for known hyphenated words (e.g., "Premyer-ministru") |
| `registry.json` | Input: lists all processed files + pages that couldn't be ingested |
| `skip.json` | Input (Stage 1): pages to exclude from quality checks (e.g., covers, ads) |
| `rejected_pages.json` | Input (Stage 2): pages to mark with status "Rejected" (human-in-the-loop rejection) |
| `raw_corpus.json` | Stage 2: extracted + cleaned text corpus (no XML tags; pages have optional `status` field) |
| `dehyphenised_corpus.json` | Stage 3: corpus with `<candidate>` XML tags, dehyphenised_auto + dehyphenised_from_hyphenised fields |
| `failed_dehyphenised.json` | Stage 3: candidates not found in corpus |
| `gagauz_slm_root.model` | SentencePiece model for tokenization |
| `gagauz_slm_root.vocab` | Model vocabulary (~8000 pieces) |
| `statistical_tools.py` | Token probability analysis tool |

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
- **Detection:** Words ending with `-` followed by another word trigger hyphenated pair detection
- **Wrapping:** Detected pairs are wrapped in `<candidate>` XML tags in the text
- **Format:** `<candidate><left>left_part</left><right>right_part</right></candidate>`
- **Frequency:** Each occurrence is stored as a separate XML tag in the text
- **Validation:** Detected candidates are validated against corpus words (exact case → lowercase)
- **Known patterns:** Non-matching candidates checked against `known_hyphenated_word_patterns.txt` regex list

### 7. Deromanisation (Stage 4 — deromanise.py)
- **Detection:** Words containing Romanian diacritics (șțȘȚ) are identified
- **Replacement:** If the Gagauz-corrected word exists in the corpus, it's replaced
- **Tagging:** Unverified words are wrapped in `<romanism>original_text</romanism>` tags for later review
- **Skip:** Tokens already within `<candidate>` or `<romanism>` tags are not reprocessed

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
          "text": "cleaned text with <candidate> tags for unconfirmed words",
          "page_nr": 0,
          "dehyphenised_auto": [{"word": "combined_word", "case_type": "exact_case"}],
          "dehyphenised_from_hyphenised": [{"word": "known-hyphenated", "match_type": "known_hyphenated"}]
        }
      ]
    }
  ]
}
```
- Hyphenated candidates are **detected and wrapped** in this stage (Stage 3)
- `<candidate>` XML tags are embedded in the `text` field
- Same structure as `raw_corpus.json` but with dehyphenised fields:
- **dehyphenised_auto**: Words matched in corpus (exact case or lowercase)
  - `word`: The combined word (without hyphen)
  - `case_type`: Either "exact_case" or "lowercase"
- **dehyphenised_from_hyphenised** (optional): Words confirmed by known hyphenated patterns
  - `word`: The combined word with hyphen (e.g., "Premyer-ministru")
  - `match_type`: Always "known_hyphenated"
- **text**: Updated text with known hyphenated XML tags replaced; unconfirmed `<candidate>` tags remain

### `failed_dehyphenised.json`
```json
{
  "terms": [
    {
      "left": "exam",
      "right": "ple",
      "file_name": "example.pdf",
      "page": 0
    }
  ]
}
```
- `terms`: Array of hyphenated candidates not found in corpus
- `left`: First part of word (before `-`)
- `right`: Second part (word after hyphen)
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

---

## Statistical Analysis Tools

### `statistical_tools.py`
Analyze token probability distribution in Gagauz sentences using pre-trained SentencePiece model.

**Input Parameters:**
- `sentence` (str): Gagauz text sentence to analyze (provided via CLI input)
- `filename` (str, optional): JSON output file path (None for dict only)

**Optional Parameters:**
- `show_json_output`: Show JSON format (default: False)
- `show_summary`: Show human-readable summary (default: False)

**Behavior:**
- Prompts user to enter a Gagauz sentence via terminal
- If user presses Enter (empty input), defaults to: `'dilindä konyuş Moldova'`
- Can analyze any Gagauz text in native format (with diacritics)

**Usage Examples:**
```bash
# Interactive mode (waits for user input)
python3 statistical_tools.py

# Press Enter for default sentence
# Or paste your own: python3 statistical_tools.py <<< "bu dilindä dilim"
```

**Output Structure:**
```json
{
  "tokens": [
    {
      "piece": "▁dilindä",
      "id": 427,
      "score": -0.0008,
      "prob": 0.999161,
      "freq": 1,
      "type": "individual_token"
    },
    ...
  ],
  "aggregated": {
    "mean_probability": 0.987788,
    "min_probability": 0.963428,
    "max_probability": 1.0,
    "true_sequence_probability": 0.939952,
    "total_token_count": 5,
    "chain_rule_formula": "P(seq) product from 5 tokens: P('▁dilindä') × P('▁kon') × P('yu') × P('ş') × P('▁Moldova')"
  }
}
```

**Output Schemas:**
- `tokens`: Array of token objects
  - `piece`: Token string from model vocabulary
  - `id`: Internal model token ID (integer)
  - `score`: Log probability score from model
  - `prob`: Probability value (0-1 range)
  - `freq`: Frequency weight (MVP: placeholder 1)
  - `type`: Token type indicator

- `aggregated`: Dictionary with statistical aggregations
  - `mean_probability`: Mean probability across tokens
  - `min_probability`: Minimum probability
  - `max_probability`: Maximum probability
  - `true_sequence_probability`: P(sequence) using chain rule formula
  - `total_log_prob`: Sum of log probabilities
  - `total_token_count`: Number of tokens analyzed
  - `chain_rule_formula`: Human-readable formula string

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

## Key Design Decisions

1. **Single responsibility:** `extract_text.py` handles extraction and cleanup only; hyphenated candidate detection is delegated to `dehyphenise.py` (Stage 3)

2. **XML-embedded output:** Hyphenated candidates stored as `<candidate><left>...</left><right>...</right></candidate>` tags within corpus text fields, created by Stage 3

3. **Frequency preservation:** Each hyphenated candidate occurrence is stored as a separate XML tag in the text

4. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws exception immediately (no silent failures)

5. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that couldn't be read (low text quality), reserved for manual review or future OCR

6. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates)

7. **Gagauz-specific filtering:** Character/pattern validation tailored for Gagauz language (Turkic language with Latin script + diacritics)

8. **Registry-as-source-of-truth:** Stage 2 (`extract_text.py`) reads files exclusively from `registry.json` — no automatic directory scanning, ensuring reproducible extraction runs

9. **Rejected pages:** Human-in-the-loop rejection supported via `rejected_pages.json`; rejected pages retain their extracted text but marked with `status: "Rejected"` for downstream filtering

10. **Romanism tagging:** Unverified Romanian-diacritic words wrapped in `<romanism>` tags by Stage 4 for later re-evaluation as the corpus grows

---

## SentencePiece Model Training (sentence-piece.py)

Trains a SentencePiece Unigram model on the Gagauz corpus for subword tokenization.

### Usage
```bash
python3 sentence_piece.py
```

### Input
- `deromanised_corpus.json` - The corpus after Romanian diacritic replacement

### Output
- `gagauz_slm_root.model` - Trained SentencePiece model (Unigram)
- `gagauz_slm_root.vocab` - Vocabulary (8000 pieces)

### Processing Steps
1. Reads `deromanised_corpus.json`
2. **Filters out** `<candidate>...</candidate>` XML tags from text
3. **Splits text into sentences** using rule: ends with dot (`.`) + next starts with capital letter
4. Trains Unigram model with:
   - `vocab_size=8000`
   - `model_type='unigram'` (good for linguistic roots)
   - `byte_fallback=True` (handles special characters)
   - `split_by_whitespace=True` (prevents cross-word merging)
   - Custom quote symbols: `„`, `"`, `«`, `»`

### Notes
- Sentence splitting creates ~41K sentences from 1122 pages
- All XML tags are removed before training (only clean text used)
- Model can encode/decode Gagauz text with high fidelity

---

## Common Pitfalls

- **Hyphenated candidates are intentional:** Not bugs — they're features stored as XML tags in corpus text
- **Corpus is conservative:** Only 100% verified words included; uncertain cases embedded as `<candidate>` tags (Stage 3)
- **Registry lists all files:** Every processed PDF appears in registry.json — empty `unprocessed_pages` means success, not omission
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that couldn't be read (low text), reserved for manual review or future OCR — not content filtering
- **Counting candidates:** Count `<candidate>` XML tags in `dehyphenised_corpus.json` text fields

- **Registry dependency:** `extract_text.py` depends entirely on `registry.json` — it does not scan directories for PDFs. Run `mark_files.py` first to generate registry.
- **Status field:** Omitted for "New" pages; only written as `"status": "Rejected"` for pages in `rejected_pages.json`
- **Romanism tags:** `<romanism>` tags in Stage 4 output mark words with Romanian diacritics that failed corpus verification; revisit these as the corpus grows
