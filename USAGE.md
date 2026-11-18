# PDF Text Extraction Scanner (v2)

## Usage

```bash
python mark_files_v2.py [OPTIONS] --directory <pdf_directory>
```

`mark_files_v2.py` is the current (v2) Stage 1 scanner. It scans PDFs, marks
low-text pages, and writes `registry.json` for `extract_text_v2.py`.

**Default paths** (relative to script location):
- Registry: `./registry.json`
- Skip file: `./skip.json`

## Parameters

| Parameter | Short | Required | Default | Description |
|----------|--|-------|----------|------------|
| `--directory` | `-d` | No | `./raw_pdfs` | Directory containing PDF files (recursive search) |
| `--registry` | `-r` | No | `./registry.json` | Output JSON registry file path |
| `--threshold` | `-t` | No | `300` | Max characters per page to mark as unprocessed |
| `--skip` | `-s` | No | `./skip.json` | Optional path to skip.json file |

**Note:** Script runs without arguments using all defaults. Pages with
`len(text) <= threshold` are marked unprocessed; pages listed in `skip.json` are
excluded from that check.

## Skip JSON Schema

```json
{
  "filename_with_spaces.pdf": [0, 1, 2],
  "Another_Doc.pdf": [5, 10, 15]
}
```

**Rules:**
- `filename_with_spaces.pdf`: PDF file basename (no path, just the filename from `os.path.basename()`)
- `[0, 1, 2]`: Array of 0-based page indices to **force-skip** for this PDF

**Behavior:** Skipped pages are excluded from `unprocessed_pages`, but the file still appears in registry with those pages NOT marked unprocessed. Empty page list `[]` for a file means either all pages pass threshold or all are skipped.

**Note:** If skip.json is missing, no pages are skipped and all pages with `<= threshold` characters are marked `unprocessed`. An empty object `{}` has the same effect.

## Registry Schema

```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "directory": "./raw_pdfs",
      "unprocessed_pages": []
    },
    {
      "file_name": "short.pdf",
      "directory": "./raw_pdfs",
      "unprocessed_pages": [0, 1, 2, 3, 4]
    }
  ]
}
```

**Fields:**
- `files`: Array of all PDF processing entries
- `file_name`: PDF filename (basename only)
- `directory`: Source directory path (used to reconstruct the full path)
- `unprocessed_pages`: Array of page indices where `len(text) <= threshold`
  - Empty `[]` = all pages successfully processed (above threshold) or all skipped
  - Contains page indices where extracted text was insufficient

**Limitation:** The registry stores basename + directory, so nested
subdirectories would not round-trip. `raw_pdfs/` is flat today.

## Relationship to legacy scripts

- `mark_files_v2.py` is the current v2 scanner documented here.
- `mark_files.py` is the surviving original (v1) scanner, retained for reference.
- `process_pdfs.py` was a byte-identical duplicate of `mark_files.py` and has been
  removed.

## Files

- `registry.json` - Stores unprocessed pages per PDF (schema: `{"files": [...]}`)
- `skip.json` - Optional: defines pages to force-exclude per PDF
