# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. Extracts verified text from PDFs while separating hyphenated word candidates for downstream validation.

---

## Pipeline Context

This is a **3-stage pipeline**:

1. **Stage 1** (`mark_files.py`): Scans PDFs, identifies low-text pages, writes `registry.json`
2. **Stage 2** (`extract_text.py`): Reads registry.json as sole source of truth, extracts/cleans text from listed files, outputs corpus with XML-embedded hyphenated candidates
3. **Stage 3** (`dehyphenise.py`): Validates hyphenated candidates (exact case → lowercase), outputs dehyphenised corpus
4. **Stage 4** (`deromanise.py`): Replaces Romanian diacritics (șțȘȚ) with Gagauz equivalents (şţŞŢ) where verified in corpus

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
| `raw_corpus.json` | Stage 2: corpus with XML-embedded hyphenated candidates |
| `dehyphenised_corpus.json` | Stage 3: corpus with dehyphenised_auto + dehyphenised_from_hyphenised fields |
| `failed_dehyphenised.json` | Stage 3: candidates not found in corpus |

---

## Workflow

### 1. Registry Loading
- Reads `registry.json` to identify pages that **couldn't be ingested** in previous runs
- Pages listed in `unprocessed_pages` are **skipped** during extraction
- Registry serves as a **notation system** for manual review or future OCR integration
- **All processed files appear in registry** — even if all pages were successfully ingested (empty `unprocessed_pages` array)
- Fail-fast on missing or invalid registry file

### 2. Text Extraction
- Reads file list directly from `registry.json` entries (no directory scanning)
- Uses PyMuPDF (`fitz`) to extract raw text per page
- Skips pages listed in registry's `unprocessed_pages` (marked as low-quality/unreadable)
- Constructs file paths by joining `directory` + `file_name` from each registry entry
- Fails fast if a registry-listed file does not exist

### 3. Text Cleanup
Multi-stage cleaning pipeline:

**Stage 1 — Pattern Removal:** Remove URLs, emails, and other unwanted patterns via regex (`not_allowed_patterns.txt`)

**Stage 2 — Transformations:** Apply string replacements (`transformations.txt`) for OCR corrections and punctuation normalization

**Stage 3 — Word Filtering:** Validate each word against:
- Allowed character set (`allowed_chars.txt`)
- Allowed pattern regexes (`allowed_patterns.txt`)
- Words classified as: `YES` (include), `NO` (reject), `PARTIAL` (log for review)

### 4. Hyphenated Word Handling
- **Detection:** Words ending with `-` that contain illegal characters trigger hyphenated pair detection
- **Storage:** Left/right parts embedded in corpus `text` fields as XML tags
- **Format:** `<candidate><left>left_part</left><right>right_part</right></candidate>`
- **Frequency:** Each occurrence is stored as a separate XML tag in the text

### 5. Output Generation
- **Main corpus:** `raw_corpus.json` — verified clean words + XML-embedded hyphenated candidates
- **Corpus with dehyphenisations:** `dehyphenised_corpus.json` — pages with dehyphenised_auto field  
- **Failed candidates:** `failed_dehyphenised.json` — candidates not found in corpus  
- **Console report:** Illegal characters + malformed XML errors

---

## Output Schemas

### `raw_corpus.json`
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
          "text": "cleaned text with <candidate><left>exam</left><right>ple</right></candidate> embedded",
          "page_nr": 0,
          "dehyphenised_auto": [{"word": "combined_word", "case_type": "exact_case"}]
        }
      ]
    }
  ]
}
```
- `metadata`: Corpus-level statistics
- `unique_words_count`: Count of unique non-candidate words
- `hyphenated_candidates_count`: Total hyphenated candidate occurrences
- `files`: Array of processed PDF entries
- `file_name`: PDF basename
- `pages`: Array of page objects with cleaned text
- `text`: Space-separated verified words; hyphenated candidates embedded as `<candidate><left>...</left><right>...</right></candidate>` XML tags
- `page_nr`: 0-based page index
- **dehyphenised_auto** (optional): Array of dehyphenised matches found on this page (exact/lowercase matches)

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

1. **XML-embedded output:** Hyphenated candidates stored as `<candidate><left>...</left><right>...</right></candidate>` tags within corpus text fields

2. **Frequency preservation:** Each hyphenated candidate occurrence is stored as a separate XML tag in the text

3. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws exception immediately (no silent failures)

4. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that couldn't be read (low text quality), reserved for manual review or future OCR

5. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates)

6. **Gagauz-specific filtering:** Character/pattern validation tailored for Gagauz language (Turkic language with Latin script + diacritics)

7. **Registry-as-source-of-truth:** Stage 2 (`extract_text.py`) reads files exclusively from `registry.json` — no automatic directory scanning, ensuring reproducible extraction runs

---

## SentencePiece Model Training (sentence-piece.py)

Trains a SentencePiece Unigram model on the Gagauz corpus for subword tokenization.

### Usage
```bash
python3 sentence_piece_model.py
```

### Input
- `deromanised_corpus.json` - The corpus after Romanian diacritic replacement

### Output
- `gagauz_slm_root.model` - Trained SentencePiece model (Unigram)
- `gagauz_slm_root.vocab` - Vocabular (8000 pieces)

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
- **Corpus is conservative:** Only 100% verified words included; uncertain cases embedded as `<candidate>` tags
- **Registry lists all files:** Every processed PDF appears in registry.json — empty `unprocessed_pages` means success, not omission
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that couldn't be read (low text), reserved for manual review or future OCR — not content filtering
- **Counting candidates:** Use `hyphenated_candidates_count` in metadata, or count XML tags in text fields

- **Registry dependency:** `extract_text.py` depends entirely on `registry.json` — it does not scan directories for PDFs. Run `mark_files.py` first to generate registry.
