# PDF Text Extraction Scanner

## Usage

```bash
python mark_files.py [OPTIONS] --directory <pdf_directory>
```

`mark_files.py` is the Stage 1 scanner. It scans PDFs, marks low-text pages, and writes `registry.json` for `extract_text.py`.

**Default paths** (relative to the working directory):
- Registry: `./registry.json`
- Skip file: `./skip.json`

## Parameters

| Parameter | Short | Required | Default | Description |
|----------|--|-------|----------|------------|
| `--directory` | `-d` | No | `./raw_pdfs` | Directory containing PDF files (recursive search) |
| `--registry` | `-r` | No | `./registry.json` | Output JSON registry file path |
| `--threshold` | `-t` | No | `300` | Max characters per page to mark as unprocessed |
| `--skip` | `-s` | No | `./skip.json` | Optional path to skip.json file |

**Note:** The script runs without arguments using all defaults. Pages with `len(text) <= threshold` are marked unprocessed; pages listed in `skip.json` are excluded from that check.

## Skip JSON Schema

```json
{
  "filename_with_spaces.pdf": [0, 1, 2],
  "2014/Another_Doc.pdf": [5, 10, 15]
}
```

**Rules:**
- Keys are full POSIX paths relative to the scanned directory. For a flat directory this is just the basename; for nested files include the subdirectory (e.g. `2014/Another_Doc.pdf`).
- Values are arrays of 0-based page indices to **force-skip** for that PDF.

**Behavior:** Skipped pages are excluded from `unprocessed_pages`, but the file still appears in the registry with those pages not marked unprocessed. An empty page list `[]` for a file means either all pages pass the threshold or all are skipped.

**Note:** If `skip.json` is missing, no pages are skipped and all pages with `<= threshold` characters are marked `unprocessed`. An empty object `{}` has the same effect.

## Registry Schema

```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "relative_path": "",
      "directory": "./raw_pdfs",
      "unprocessed_pages": []
    },
    {
      "file_name": "short.pdf",
      "relative_path": "2014",
      "directory": "./raw_pdfs",
      "unprocessed_pages": [0, 1, 2, 3, 4]
    }
  ]
}
```

**Fields:**
- `files`: Array of all PDF processing entries
- `file_name`: PDF filename (basename only)
- `relative_path`: POSIX directory prefix only (`""` for a flat file, `"2014"` for `raw_pdfs/2014/example.pdf`); never contains the file name
- `directory`: Source directory path (used to reconstruct the full path)
- `unprocessed_pages`: Array of page indices where `len(text) <= threshold`
  - Empty `[]` = all pages successfully processed (above threshold) or all skipped
  - Contains page indices where extracted text was insufficient

**Path construction:** Join `directory` + `relative_path` + `file_name`, e.g. `"./raw_pdfs"` + `"2014"` + `"example.pdf"` = `"./raw_pdfs/2014/example.pdf"`.

## Files

- `registry.json` - Stores unprocessed pages per PDF (schema: `{"files": [...]}`)
- `skip.json` - Optional: defines pages to force-exclude per PDF
