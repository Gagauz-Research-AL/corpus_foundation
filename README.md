# PDF Text Extraction Pipeline for Gagauz Language Corpus

## Purpose

PDF text extraction and cleanup pipeline for building a Gagauz language word bank corpus. Extracts verified text from PDFs while separating hyphenated word candidates for downstream validation.

---

## Pipeline Context

This is a **3-stage pipeline**:

1. **Stage 1** (`mark_files.py`): Scans PDFs, identifies low-text pages, writes `registry.json`
2. **Stage 2** (`extract_text.py`): Reads registry.json as sole source of truth, extracts/cleans text from listed files, outputs corpus + hyphenated candidates
3. **Stage 3** (`dehyphenise.py`): Validates hyphenated candidates (exact case → lowercase), outputs dehyphenised corpus

---

## Configuration Files

| File | Purpose |
|------|---------|
| `allowed_chars.txt` | Defines valid character set for Gagauz alphabet (including diacritics) |
| `allowed_patterns.txt` | Regex patterns for valid word structures (e.g., numbered suffixes) |
| `not_allowed_patterns.txt` | Regex patterns to remove (URLs, emails, etc.) |
| `transformations.txt` | String replacement rules for OCR error correction |
| `registry.json` | Input: lists all processed files + pages that couldn't be ingested |
| `skip.json` | Input (Stage 1): pages to exclude from quality checks (e.g., covers, ads) |
| `dehyphenised_corpus.json` | Stage 3: corpus with dehyphenised_auto field |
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
- **Storage:** Left/right parts saved as `{left, right}` tuples with file/page metadata
- **Output:** Written to `hyphenated_candidates.json` (excluded from main corpus)
- **Frequency:** Each occurrence creates a separate entry (frequency = count of matching entries)

### 5. Output Generation
- **Main corpus:** `raw_corpus.json` — verified clean words only
- **Corpus with dehyphenisations:** `dehyphenised_corpus.json` — pages with dehyphenised_auto field  
- **Failed candidates:** `failed_dehyphenised.json` — candidates not found in corpus  
- **Candidates:** `hyphenated_candidates.json` — words requiring separate validation
- **Console report:** Illegal characters + dehyphenation statistics

---

## Output Schemas

### `raw_corpus.json`
```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "pages": [
        {
          "text": "cleaned text content with verified words only",
          "page_nr": 0,
          "dehyphenised_auto": [{"word": "combined_word", "case_type": "exact_case"}]
        }
      ]
    }
  ]
}
```
- `files`: Array of processed PDF entries
- `file_name`: PDF basename
- `pages`: Array of page objects with cleaned text
- `text`: Space-separated verified words
- `page_nr`: 0-based page index
- **dehyphenised_auto** (optional): Array of dehyphenised matches found on this page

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
- **Note:** Uses same schema as `hyphenated_candidates.json`

### `hyphenated_candidates.json`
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
- `terms`: Array of hyphenated word candidates
- `left`: First part of hyphenated word (before `-`)
- `right`: Second part (word following the hyphenated part)
- `file_name`: Source PDF basename
- `page`: 0-based page index where candidate was found
- **Frequency counting:** Each occurrence is a separate entry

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

1. **Two-track output:** Main corpus contains only 100% verified words; hyphenated candidates reserved for separate validation pipeline

2. **Frequency preservation:** Hyphenated candidates maintain occurrence count via separate list entries (not aggregated)

3. **Fail-fast error handling:** Any PDF read error, missing config, or invalid registry throws exception immediately (no silent failures)

4. **Registry as comprehensive log:** Lists **all** processed files — `unprocessed_pages` marks pages that couldn't be read (low text quality), reserved for manual review or future OCR

5. **0-based page numbering:** Consistent throughout all outputs (registry, corpus, candidates)

6. **Gagauz-specific filtering:** Character/pattern validation tailored for Gagauz language (Turkic language with Latin script + diacritics)

7. **Registry-as-source-of-truth:** Stage 2 (`extract_text.py`) reads files exclusively from `registry.json` — no automatic directory scanning, ensuring reproducible extraction runs

---

## Common Pitfalls

- **Hyphenated candidates are intentional:** Not bugs — they're features for downstream validation
- **Corpus is conservative:** Only 100% verified words included; uncertain cases separated
- **Registry lists all files:** Every processed PDF appears in registry.json — empty `unprocessed_pages` means success, not omission
- **Registry `unprocessed_pages` = ingestion failures:** Marks pages that couldn't be read (low text), reserved for manual review or future OCR — not content filtering
- **Frequency = list length:** Count hyphenated occurrences by filtering `terms` array, not via explicit count field

- **Registry dependency:** `extract_text.py` depends entirely on `registry.json` — it does not scan directories for PDFs. Run `process_pdfs.py` first to generate registry.
