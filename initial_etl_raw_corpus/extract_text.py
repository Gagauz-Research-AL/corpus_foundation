import json
import os
import re
import sys

try:
    from fitz import client as pyMupdfClient
except ImportError:
    import fitz as pyMupdfClient

from utils import load_patterns_file, load_chars_whitelist, _read_file_lines
from enum import Enum
class Filter_word_result_enum(Enum):
    YES = "Yes"
    NO = "No"
    PARTIAL = "Partial"


_illegal_chars = {}
_allowed_chars = None
_allowed_patterns = None
_not_allowed_patterns = None
_transformations = None


def _strip_surrounding_punctuation(word):
    """Strip leading and trailing punctuation using regex, return (clean_word, leading_punct, trailing_punct). Preserve hyphens."""
    leading_match = re.match(r'[^\w\s-]*', word)
    trailing_match = re.search(r'[^\w\s-]*$', word)
    
    leading = leading_match.group() if leading_match else ''
    trailing = trailing_match.group() if trailing_match else ''
    
    clean = word[len(leading):len(word) - len(trailing)] if trailing else word[len(leading):]
    return clean, leading, trailing


def _apply_transformations(text):
    for line in _transformations:
        parts = line.split('->')
        from_str = parts[0].strip()
        to_str = parts[1].strip()
        if to_str == "\s":
            to_str = " "
        text = text.replace(from_str, to_str)
    return text





def _apply_not_allowed_pattern_removals(text):
    """Apply not allowed pattern removals before transformations"""
    if not _not_allowed_patterns:
        return text

    for pattern in _not_allowed_patterns:
        match = pattern.search(text)
        if match:
            # print(f"[Pattern removal]: {match.group()}: Cleaned text preview: {repr(text)}")
            #Todo find wtf is going on ^
            text = pattern.sub('', text)
    return text.strip()


def _filter_word(word):
    if all(c in _allowed_chars for c in word):
        return Filter_word_result_enum.YES
    
    # Collect illegal characters for the report
    for c in word:
        if c not in _allowed_chars:
            if _illegal_chars.get(c) is None:
                _illegal_chars[c] = set()
            _illegal_chars[c].add(word)
    # print(f"Illegal character found: '{word}'")
    return Filter_word_result_enum.NO


def load_all_configs():
    """Load all configuration files and set as module-level globals."""
    global _allowed_chars, _allowed_patterns, _not_allowed_patterns, _transformations
    
    _allowed_chars = load_chars_whitelist('initial_etl_raw_corpus/extract_text_files/allowed_chars.txt')
    _allowed_patterns = load_patterns_file('initial_etl_raw_corpus/extract_text_files/allowed_patterns.txt')
    _not_allowed_patterns = load_patterns_file('initial_etl_raw_corpus/extract_text_files/not_allowed_patterns.txt')
    _transformations = _read_file_lines('initial_etl_raw_corpus/extract_text_files/transformations.txt')


def process_text(text):
    global _illegal_chars

    text = _apply_not_allowed_pattern_removals(text)

    text = _apply_transformations(text)

    words = text.split()
    filtered_words = []

    for word in words:
        word = word.strip()
        word_clean, _, _ = _strip_surrounding_punctuation(word)

        if _filter_word(word_clean) == Filter_word_result_enum.YES:
            filtered_words.append(word)

    return ' '.join(filtered_words)


def get_illegal_chars_report():
    """Return sorted report of illegal characters with their associated words."""
    for char, word_set in sorted(_illegal_chars.items()):
        print("-"*10)
        print(f"illegal group:'{char}':")
        for word in sorted(word_set):
            print(f"  '{word}'")


def load_registry(registry_path: str = './registry.json'):
    """
    Load registry.json and return the full registry data structure.
    Fails fast if the file is missing or invalid.
    """
    with open(registry_path, 'r', encoding='utf-8') as f:
        registry_data = json.load(f)
    return registry_data


def build_skip_map(registry_data):
    """
    Build a mapping of file names to sets of unprocessed pages from registry data.
    Returns None for files with no unprocessed pages.
    """
    registry_map = {}
    for file_entry in registry_data['files']:
        file_name = file_entry['file_name']
        unprocessed_pages = set(file_entry.get('unprocessed_pages', []))
        if unprocessed_pages:
            registry_map[file_name] = unprocessed_pages
    return registry_map


def load_rejected_pages(rejected_pages_path: str) -> dict:
    """
    Load rejected pages from JSON file.
    Format: {"filename.pdf": [0, 1, 2], ...}
    Returns {filename: {page_nums}} mapping.
    Returns empty dict if file doesn't exist.
    """
    try:
        with open(rejected_pages_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return {fname: set(pages) for fname, pages in data.items()}
    except FileNotFoundError:
        return {}


def extract(registry_path: str = './registry.json', corpus_location: str = 'raw_corpus.json', rejected_pages_path: str = 'rejected_pages.json'):
    """
    Extract text from PDF files listed in registry.json, failing fast on any error.
    Uses registry.json as the sole source of truth - no directory scanning.
    Returns the extracted content structure.

    Args:
        registry_path: Path to registry.json file
        corpus_location: Output JSON file path for the extracted text corpus
        rejected_pages_path: Path to rejected_pages.json file

    Returns:
        Extracted text data structure with files and pages
    """
    registry_data = load_registry(registry_path)
    registry_map = build_skip_map(registry_data)
    rejected_map = load_rejected_pages(rejected_pages_path)

    load_all_configs()

    corpus = {'files': []}
    all_words = set()

    for file_entry in registry_data['files']:
        file_name = file_entry['file_name']
        directory = file_entry.get('directory', './raw_pdfs')
        file_path = os.path.join(directory, file_name)

        print(f"\n=== Processing file: {file_name} ===")

        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Registry lists file '{file_name}' but it does not exist at '{file_path}'")

        skip_pages = registry_map.get(file_name)
        file_rejected_pages = rejected_map.get(file_name)

        doc = pyMupdfClient.Document(str(file_path))

        file_entry_out = {
            'file_name': file_name,
            'pages': []
        }
        corpus['files'].append(file_entry_out)

        for page_num in range(len(doc)):
            if skip_pages and page_num in skip_pages:
                print(f"file:{file_name} not processed page {page_num}")
                continue

            page = doc[page_num]
            text = page.get_text()
            cleaned_text = process_text(text)
            if cleaned_text.strip():
                page_entry = {
                    'text': cleaned_text,
                    'page_nr': page_num
                }
                if file_rejected_pages and page_num in file_rejected_pages:
                    page_entry['status'] = 'Rejected'

                file_entry_out['pages'].append(page_entry)
                for word in cleaned_text.split():
                    all_words.add(word)

        doc.close()

    corpus['metadata'] = {
        'unique_words_count': len(all_words)
    }

    with open(corpus_location, 'w', encoding='utf-8') as f:
        json.dump(corpus, f, indent=2, ensure_ascii=False)

    return corpus


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Extract text from PDF files listed in registry.json')
    parser.add_argument('--corpus-location', default='raw_corpus.json', help='Output corpus JSON file')
    parser.add_argument('--registry', default='./registry.json', help='Path to registry.json file')
    parser.add_argument('--rejected-pages', default='rejected_pages.json', help='Path to rejected_pages.json file')
    args = parser.parse_args()

    corpus = extract(registry_path=args.registry, corpus_location=args.corpus_location, rejected_pages_path=args.rejected_pages)
    print("\n=== Illegal characters report ===")
    get_illegal_chars_report()
