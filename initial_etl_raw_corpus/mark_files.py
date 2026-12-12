import argparse
import json
import os
import posixpath

import fitz

try:
    from fitz import client as pyMupdfClient
except ImportError:
    import fitz as pyMupdfClient


def normalize_directory(path: str):
    """
    Normalize directory spelling so raw_pdfs, ./raw_pdfs and raw_pdfs/
    are treated identically. Keeps the familiar ./raw_pdfs style.
    """
    path = os.path.normpath(path)
    if not os.path.isabs(path) and not path.startswith('.'):
        path = './' + path
    return path


def find_all_pdfs(directory: str):
    """
    Simple, side-effect free function that finds all PDFs.

    Returns (file_path, relative_path) pairs sorted by relative_path.
    relative_path is the full POSIX-style path relative to directory. The
    registry stores only its dirname; skip.json is keyed by this full path.
    Does NOT know about skip registry or registry file.
    """
    pdf_files = []
    for root, dirs, files in os.walk(directory):
        dirs.sort()
        for file in sorted(files):
            if file.lower().endswith('.pdf'):
                file_path = os.path.join(root, file)
                relative_path = os.path.relpath(file_path, directory)
                relative_path = relative_path.replace(os.sep, '/')
                pdf_files.append((file_path, relative_path))
    pdf_files.sort(key=lambda item: item[1])
    return pdf_files


def load_skip_registry(skip_file_path: str):
    """
    Load skip registry from JSON file.
    Returns {relative_path: set(page_numbers)}.
    Keys are POSIX paths relative to the scanned directory; for flat
    layouts this is just the basename. A missing skip file means no
    skipped pages.
    """
    if skip_file_path is None or not os.path.exists(skip_file_path):
        return {}

    with open(skip_file_path, 'r', encoding='utf-8') as f:
        skip_data = json.load(f)

    return {file_name: set(pages) for file_name, pages in skip_data.items()}


def get_unprocessed_pages(file_path: str, text_threshold: int = 300,
                          skip_pages: set = None):
    """
    Find pages that need processing on this specific file.
    Uses skip_pages set to exclude certain pages from being marked unprocessed.
    Fails fast - will raise an exception on any PDF reading error instead of returning empty array.
    """
    if skip_pages is None:
        skip_pages = set()

    unprocessed_pages = []

    doc = pyMupdfClient.Document(str(file_path))

    # enumerate gives us page numbers starting at 0
    for page_num, page in enumerate(doc):
        text = page.get_text()
        text_count = len(text)
        # If page is in skip_pages, skip it entirely
        if page_num in skip_pages:
            continue
        # text_count == 0 or text_count <= threshold -> mark as unprocessed
        if text_count <= text_threshold:
            unprocessed_pages.append(page_num)

    doc.close()

    return unprocessed_pages


def main():
    """
    Scan PDF files and write registry.json with pages that need processing.
    Registry file is READ-ONLY output - doesn't influence execution.
    """
    parser = argparse.ArgumentParser(
        description='Scan PDFs and write a registry of low-text pages.'
    )
    parser.add_argument('-d', '--directory', default='./raw_pdfs',
                        help='Directory containing PDF files (recursive search)')
    parser.add_argument('-r', '--registry', default='./registry.json',
                        help='Output JSON registry file path')
    parser.add_argument('-t', '--threshold', type=int, default=300,
                        help='Max characters per page to mark as unprocessed')
    parser.add_argument('-s', '--skip', default='./skip.json',
                        help='Optional path to skip.json file')
    args = parser.parse_args()

    directory = normalize_directory(args.directory)

    # Find PDFs (side-effect free, doesn't know about registry)
    pdf_files = find_all_pdfs(directory)

    # Get skip registry (side-effect free)
    skip_registry = load_skip_registry(args.skip)

    if not pdf_files:
        return []

    # Process each PDF
    registry = {'files': []}

    for file_path, relative_path in pdf_files:
        file_name = os.path.basename(file_path)
        entry = {
            'file_name': file_name,
            'relative_path': posixpath.dirname(relative_path),
            'directory': directory,
            'unprocessed_pages': []
        }
        registry['files'].append(entry)

        # Get pages to skip for this file (keyed by the full relative path)
        file_skip_pages = skip_registry.get(relative_path, set())

        # Find unprocessed pages for this file
        unprocessed_list = get_unprocessed_pages(file_path, args.threshold, file_skip_pages)
        entry['unprocessed_pages'] = unprocessed_list

    # Save registry (write-only operation)
    with open(args.registry, 'w', encoding='utf-8') as f:
        json.dump(registry, f, indent=4)

    return registry


if __name__ == '__main__':
    main()
