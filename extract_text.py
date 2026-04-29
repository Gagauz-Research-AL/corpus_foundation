import json
import os
import re
import sys

try:
    from fitz import client as pyMupdfClient
except ImportError:
    import fitz as pyMupdfClient

from enum import Enum
class Filter_word_result_enum(Enum):
    YES = "Yes"
    NO = "No"
    PARTIAL = "Partial"


_illegal_chars = {}


def _apply_transformations(text, transformations):
    for line in transformations:
        parts = line.split('->')
        from_str = parts[0].strip()
        to_str = parts[1].strip()
        if to_str == "\s":
            to_str = " "
        text = text.replace(from_str, to_str)
    return text


def _load_allowed_chars():
    with open('allowed_chars.txt', 'r', encoding='utf-8') as f:
        content = f.read().strip()
        allowed_chars = set(''.join(content.split('\n')))
    return allowed_chars


def _load_allowed_patterns():
    allowed_patterns = []
    with open('allowed_patterns.txt', 'r', encoding='utf-8') as f:
        for line in f:
            pattern_str = line.strip()
            try:
                allowed_patterns.append(re.compile(pattern_str))
            except re.error:
                pass
    return allowed_patterns


def _apply_not_allowed_pattern_removals(text, not_allowed_patterns):
    """Apply not allowed pattern removals before transformations"""
    if not not_allowed_patterns:
        return text
    
    for pattern in not_allowed_patterns:
        match = pattern.search(text)
        if match:
            # print(f"[Pattern removal]: {match.group()}: Cleaned text preview: {repr(text)}")
            #Todo find wtf is going on ^
            text = pattern.sub('', text)
    return text.strip()


def _load_not_allowed_patterns():
    not_allowed_patterns = []
    with open('not_allowed_patterns.txt', 'r', encoding='utf-8') as f:
        for line in f:
            pattern_str = line.strip()
            try:
                not_allowed_patterns.append(re.compile(pattern_str))
            except re.error:
                pass
    return not_allowed_patterns


def _load_transformations():
    with open('transformations.txt', 'r', encoding='utf-8') as f:
        transformations = f.read().strip().split('\n')
    return transformations


def _filter_word(word, allowed_chars, allowed_patterns):
    forbidden_chars = [c for c in word if c not in allowed_chars]
    
    if allowed_patterns:
        for pattern in allowed_patterns:
            if pattern.fullmatch(word):
                return Filter_word_result_enum.YES

    if len(forbidden_chars) == 0:
        return Filter_word_result_enum.YES
    elif len(forbidden_chars) == len(word):
        print(f"not allowed: '{word}'")
        return Filter_word_result_enum.NO
    else:
        for c in forbidden_chars:
            if _illegal_chars.get(c) is None:
                _illegal_chars[c] = set()
            _illegal_chars[c].add(word)
        print(f"Illegal character found: '{word}'")
        return Filter_word_result_enum.PARTIAL


def _fix_hyphenated_words(hyphenated_words, filtered_words_list):
    result = []
    for candidate in hyphenated_words:
        if candidate in filtered_words_list:
            result.append(candidate)
            print(f"found hyphenated word: {candidate}")
    return result


def process_text(text):
    global _illegal_chars
    
    # Load allowed characters
    allowed_chars = _load_allowed_chars()
    
    # Load and compile allowed patterns
    allowed_patterns = _load_allowed_patterns()
    
    # Load not allowed patterns (runs before transformations)
    not_allowed_patterns = _load_not_allowed_patterns()
    
    # Apply not allowed pattern removals first
    text = _apply_not_allowed_pattern_removals(text, not_allowed_patterns)
    
    # Load transformations
    transformations = _load_transformations()
    
    # Apply text-level transformations (URLs already removed)
    text = _apply_transformations(text, transformations)
    
    # Process word by word
    words = text.split()
    filtered_words = [] 
    hyphenated_pairs = []  # Store (left, right) tuples
    
    i = 0
    while i < len(words):
        word = words[i]
        is_allowed = _filter_word(word, allowed_chars, allowed_patterns)
        if is_allowed == Filter_word_result_enum.YES:
            filtered_words.append(word)
            i += 1
        elif word.endswith("-") and len(word) > 1:

            if is_allowed == Filter_word_result_enum.PARTIAL:
                hyphenated_pairs.append((word[:-1], words[i + 1]))
                i += 2
            else:
                i += 1
        else:
            i += 1


    # Dehyphenise: only output candidates that failed dehyphenisation
    hyphenated_candidates = []
    for left_part, right_part in hyphenated_pairs:
        combined = left_part + right_part
        if combined in filtered_words:
            print(f"successfully dehyphenised: {combined}")
        else:
            hyphenated_candidates.append({
                'left': left_part,
                'right': right_part
            })
    
    final_text = ' '.join(filtered_words)
    print(f"final: {final_text}")
    return final_text, hyphenated_candidates


def get_illegal_chars_report():
    """Return sorted report of illegal characters with their associated words."""
    for char, word_set in sorted(_illegal_chars.items()):
        print(f"'{char}':")
        for word in sorted(word_set):
            print(f"  '{word}'")


def load_registry(registry_path: str = './registry.json'):
    """
    Load registry.json and return a mapping of file names to sets of unprocessed pages.
    Fails fast if the file is missing or invalid.
    Returns None for files with no unprocessed pages.
    """
    with open(registry_path, 'r', encoding='utf-8') as f:
        registry_data = json.load(f)
    registry_map = {}
    for file_entry in registry_data['files']:
        file_name = file_entry['file_name']
        unprocessed_pages = set(file_entry.get('unprocessed_pages', []))
        if unprocessed_pages:
            registry_map[file_name] = unprocessed_pages
    return registry_map


def extract(pdf_root_dir: str = 'raw_pdfs', corpus_location: str = 'raw_corpus.json'):
    """
    Extract text from PDF files, failing fast on any error.
    Processes only the first PDF file in the directory tree.
    Returns the extracted content structure.

    Args:
        pdf_root_dir: Directory containing PDF files to extract text from
        corpus_location: Output JSON file path for the extracted text corpus

    Returns:
        Extracted text data structure with files and pages
    """
    registry_map = load_registry()

    pdf_files = []
    for root, dirs, files in os.walk(pdf_root_dir):
        for file in files:
            if file.lower().endswith('.pdf'):
                pdf_files.append(os.path.join(root, file))
                break
        if pdf_files:
            break

    corpus = {'files': []}
    hyphenated_candidates = []

    for file_path in pdf_files:
        file_name = os.path.basename(file_path)
        print(f"\n=== Processing file: {file_name} ===")
        skip_pages = registry_map.get(file_name)

        doc = pyMupdfClient.Document(str(file_path))

        file_entry = {
            'file_name': file_name,
            'pages': []
        }
        corpus['files'].append(file_entry)

        for page_num in range(len(doc)):
            if skip_pages and page_num in skip_pages:
                print(f"file:{file_name} not processed page {page_num}")
                continue

            page = doc[page_num]
            text = page.get_text()
            cleaned_text, page_candidates = process_text(text)
            if cleaned_text.strip():
                file_entry['pages'].append({
                    'text': cleaned_text,
                    'page_nr': page_num
                })
            
            # Add file_name and page info to candidates
            for candidate in page_candidates:
                candidate['file_name'] = file_name
                candidate['page'] = page_num
                hyphenated_candidates.append(candidate)

        doc.close()

        with open(corpus_location, 'w', encoding='utf-8') as f:
            json.dump(corpus, f, indent=2, ensure_ascii=False)

        # Write hyphenated candidates to file
        candidates_output = {'terms': hyphenated_candidates}
        with open('hyphenated_candidates.json', 'w', encoding='utf-8') as f:
            json.dump(candidates_output, f, indent=2, ensure_ascii=False)
        print(f"Wrote {len(hyphenated_candidates)} hyphenated candidates to hyphenated_candidates.json")

        return corpus


def verify_hyphenated_in_corpus(corpus, candidates_location: str = 'hyphenated_candidates.json'):
    """
    Check how many hyphenated candidates exist in the extracted word corpus.
    Combines left+right for each candidate and checks against all words in the provided corpus.
    Reuses in-memory corpus to minimize IO.
    """
    # Extract all words from the in-memory corpus
    all_words = set()
    for file_entry in corpus['files']:
        for page in file_entry['pages']:
            words = page['text'].split()
            all_words.update(words)

    # Load hyphenated candidates
    with open(candidates_location, 'r', encoding='utf-8') as f:
        candidates_data = json.load(f)

    found_count = 0
    total_count = len(candidates_data['terms'])

    for candidate in candidates_data['terms']:
        combined = candidate['left'] + candidate['right']
        if combined in all_words:
            found_count += 1

    print(f"Found {found_count} out of {total_count} hyphenated candidates in the word corpus")

    return found_count, total_count


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Extract text from PDF files')
    parser.add_argument('--pdf-root', default='raw_pdfs', help='Directory containing PDF files')
    parser.add_argument('--corpus-location', default='raw_corpus.json', help='Output corpus JSON file')
    args = parser.parse_args()

    corpus = extract(pdf_root_dir=args.pdf_root, corpus_location=args.corpus_location)
    
    print("\n=== Illegal characters report ===")
    get_illegal_chars_report()

    print("\n=== Verifying hyphenated candidates in corpus ===")
    verify_hyphenated_in_corpus(corpus)
