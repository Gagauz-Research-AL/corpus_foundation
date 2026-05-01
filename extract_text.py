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
_hyphenated_count = 0
_hyphenated_candidate_template = "<candidate><left>{left}</left><right>{right}</right></candidate>"

# Regex to match punctuation (non-word, non-space characters)
import re
_PUNCTUATION_PATTERN = re.compile(r'^[^\w\s]+|[^\w\s]+$')

def _strip_punctuation(word):
    """Strip punctuation (non-word, non-space, non-hyphen chars) from both ends of word using regex."""
    # Remove leading punctuation (preserve hyphens for hyphenated word detection)
    word = re.sub(r'^[^\w\s-]+', '', word)
    # Remove trailing punctuation (preserve hyphens for hyphenated word detection)
    word = re.sub(r'[^\w\s-]+$', '', word)
    return word


def _split_leading_punctuation(word):
    """Split word into (leading_punctuation, rest) using regex. Preserve hyphens."""
    match = re.match(r'[^\w\s-]*', word)
    if match:
        leading = match.group()
        return leading, word[len(leading):]
    return '', word


def _split_trailing_punctuation(word):
    """Split word into (rest, trailing_punctuation) using regex. Preserve hyphens."""
    match = re.search(r'[^\w\s-]*$', word)
    if match:
        trailing = match.group()
        return word[:len(word) - len(trailing)], trailing
    return word, ''


def _strip_surrounding_punctuation(word):
    """Strip leading and trailing punctuation using regex, return (clean_word, leading_punct, trailing_punct). Preserve hyphens."""
    leading_match = re.match(r'[^\w\s-]*', word)
    trailing_match = re.search(r'[^\w\s-]*$', word)
    
    leading = leading_match.group() if leading_match else ''
    trailing = trailing_match.group() if trailing_match else ''
    
    clean = word[len(leading):len(word) - len(trailing)] if trailing else word[len(leading):]
    return clean, leading, trailing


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
    elif len(forbidden_chars) == len(word) or len(forbidden_chars) > 1 and word.endswith("-"):
        print(f"not allowed: '{word}'")
        return Filter_word_result_enum.NO
    else:
        for c in forbidden_chars:
            if _illegal_chars.get(c) is None:
                _illegal_chars[c] = set()
            _illegal_chars[c].add(word)
        #print(f"Illegal character found: '{word}'")
        return Filter_word_result_enum.PARTIAL


def process_text(text):
    global _illegal_chars, _hyphenated_count
    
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
    
    i = 0
    while i < len(words):
        word = words[i].strip()
        
        # Strip leading/trailing punctuation for validation, but keep original for output
        word_clean, leading_punct, trailing_punct = _strip_surrounding_punctuation(word)
        
        # Check for hyphenated words first (before pattern matching overrides)
        # A hyphenated word ends with '-' and has content before the hyphen
        is_hyphenated = word_clean.endswith("-") and len(word_clean) > 1 and any(c in allowed_chars for c in word_clean[:-1])
        
        if is_hyphenated and i + 1 < len(words):
            # This is a potential hyphenated word - handle separately
            # Left part is the word without the trailing '-'
            left_word = word_clean[:-1]
            
            # Split punctuation from left part
            left_prefix, left_clean = _split_leading_punctuation(left_word)
            
            # Get the right word (next word)
            right_word = words[i + 1]
            right_clean, right_suffix = _split_trailing_punctuation(right_word)
            
            # Validate both clean parts
            left_allowed = _filter_word(left_clean, allowed_chars, allowed_patterns)
            right_allowed = _filter_word(right_clean, allowed_chars, allowed_patterns)
            
            if left_allowed == Filter_word_result_enum.YES and right_allowed == Filter_word_result_enum.YES:
                # Both parts valid: create candidate with punctuation preserved outside
                candidate_str = (leading_punct +
                               _hyphenated_candidate_template.format(left=left_clean, right=right_clean) +
                               right_suffix)
                filtered_words.append(candidate_str)
                _hyphenated_count += 1
                i += 2
            else:
                # Invalid pair: treat as illegal word
                for char in word:
                    if char not in allowed_chars:
                        if _illegal_chars.get(char) is None:
                            _illegal_chars[char] = set()
                        _illegal_chars[char].add(word)
                i += 2
        elif is_hyphenated:
            # Word ends with hyphen but no next word
            i += 1
        else:
            # Normal word (not ending with hyphen)
            is_allowed = _filter_word(word_clean, allowed_chars, allowed_patterns)
            if is_allowed == Filter_word_result_enum.YES:
                # Save original word with punctuation preserved
                filtered_words.append(word)
                i += 1
            else:
                # Check for hyphen on right word (e.g., "exam -ple")
                if i + 1 < len(words) and words[i + 1].startswith('-') and len(words[i + 1]) > 1:
                    print(f"Hyphen on right word: '{word}' + '{words[i + 1]}'")
                i += 1
    
    final_text = ' '.join(filtered_words)
    return final_text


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


def extract(registry_path: str = './registry.json', corpus_location: str = 'raw_corpus.json'):
    """
    Extract text from PDF files listed in registry.json, failing fast on any error.
    Uses registry.json as the sole source of truth - no directory scanning.
    Returns the extracted content structure.

    Args:
        registry_path: Path to registry.json file
        corpus_location: Output JSON file path for the extracted text corpus

    Returns:
        Extracted text data structure with files and pages
    """
    global _hyphenated_count
    _hyphenated_count = 0
    
    registry_data = load_registry(registry_path)
    registry_map = build_skip_map(registry_data)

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
            cleaned_text = process_text(text)
            if cleaned_text.strip():
                file_entry['pages'].append({
                    'text': cleaned_text,
                    'page_nr': page_num
                })
                words = cleaned_text.split()
                for word in words:
                    if not word.startswith('<candidate>'):
                        all_words.add(word)

        doc.close()
        #break  # Debug: stop after first file

    corpus['metadata'] = {
        'unique_words_count': len(all_words),
        'hyphenated_candidates_count': _hyphenated_count
    }

    # Write corpus after all files are processed
    with open(corpus_location, 'w', encoding='utf-8') as f:
        json.dump(corpus, f, indent=2, ensure_ascii=False)

    print(f"Total hyphenated candidates: {_hyphenated_count}")

    return corpus


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Extract text from PDF files listed in registry.json')
    parser.add_argument('--corpus-location', default='raw_corpus.json', help='Output corpus JSON file')
    parser.add_argument('--registry', default='./registry.json', help='Path to registry.json file')
    args = parser.parse_args()

    corpus = extract(registry_path=args.registry, corpus_location=args.corpus_location)
    
    print("\n=== Illegal characters report ===")
    get_illegal_chars_report()
