# PDF Text Extraction Script

## Usage

```bash
python process_pdfs.py [OPTIONS] --directory <pdf_directory>
```

**Default paths** (relative to script location):
- Registry: `./registry.json`
- Skip file: `./skip.json`

## Parameters

| Parameter | Short | Required | Default | Description |
|----------|--|-------|----------|------------|
| `--directory` | `-d` | Yes | `./raw_pdfs` | Directory containing PDF files (recursive search) |
| `--registry` | `-r` | No | `./registry.json` | Output JSON registry file path |
| `--threshold` | `-t` | No | `300` | Max characters per page to mark as unprocessed |
| `--skip` | `-s` | No | `./skip.json` | Optional path to skip.json file |

**Note:** Script runs without arguments using all defaults.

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

**Note:** If skip.json doesn't exist or is empty `{}`, no pages are skipped and all pages with `< threshold` characters are marked `unprocessed`.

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
- `files`: Array of PDF processing entries
- `file_name`: PDF filename (basename only)
- `directory`: Directory path (used for grouping entries)
- `unprocessed_pages`: Array of page indices where `text_count <= threshold`
  - Empty `[]` = all pages successfully processed (≥ threshold) or all skipped
  - Contains page indices where text extraction was insufficient

## Registry Schema

```json
{
  "files": [
    {
      "file_name": "example.pdf",
      "unprocessed_pages": []
    }
  ]
}
```

- `file_name`: PDF filename
- `unprocessed_pages`: Array of page indices with insufficient text (< threshold characters)
- Empty array `[]` means all pages were successfully processed (or skipped via skip.json)

## Skip Functionality

Create a `skip.json` file to force-exclude specific pages from being marked as unprocessed:

```json
{
  "example.pdf": [0, 1, 5]
}
```

This tells the script to ignore pages 0, 1, and 5 for `example.pdf`, even if they have low text content.

## Files

- `registry.json` - Stores unprocessed pages per PDF (schema: `{"files": [...]}`)
- `skip.json` - Optional: defines pages to force-exclude per PDF

