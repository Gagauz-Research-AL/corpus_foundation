import argparse
import json
import os
import posixpath
import re

try:
    from fitz import client as pyMupdfClient
except ImportError:
    import fitz as pyMupdfClient


_ALLOWED_CHARS_PATH = 'extract_text_files/allowed_chars.txt'
_ALLOWED_PATTERNS_PATH = 'extract_text_files/allowed_patterns.txt'
_NOT_ALLOWED_PATTERNS_PATH = 'extract_text_files/not_allowed_patterns.txt'
_TRANSFORMATIONS_PATH = 'extract_text_files/transformations.txt'

_URL_RE = re.compile(r'(?:https?://|ftp://|file://|www\.)[^\s<>"]+')
_EMAIL_RE = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
_PHONE_RE = re.compile(
    r'(?<![\w+\-])(?!0\d-\d{2}(?:\s|$))(?:\+373|0)(?:[\s\-]*\d){7,11}(?!\w)'
)
_TAG_TRAILING_PUNCT = '.,;:!?)]}\'"'

_allowed_chars = set()
_allowed_patterns = []
_not_allowed_patterns = []
_transformations = []
_illegal_chars = {}


def load_chars_whitelist(path):
    """Load the allowed character set from a config file."""
    with open(path, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]
    return set(''.join(lines))


def load_patterns(path, multiline=False, skip_comments=True):
    """Load and compile regex patterns, optionally skipping comment lines."""
    flags = re.MULTILINE if multiline else 0
    patterns = []
    with open(path, 'r', encoding='utf-8') as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue
            if skip_comments and (line.startswith('//') or line.startswith('#')):
                continue
            patterns.append(re.compile(line, flags))
    return patterns


def load_transformations(path):
    """Load ordered (from, to) replacement pairs from a config file."""
    transformations = []
    with open(path, 'r', encoding='utf-8') as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or '->' not in line:
                continue
            from_str, to_str = line.split('->', 1)
            from_str = from_str.strip()
            to_str = to_str.strip()
            if to_str == r'\s':
                to_str = ' '
            transformations.append((from_str, to_str))
    return transformations


def load_all_configs():
    """Load all extraction config files."""
    global _allowed_chars, _allowed_patterns, _not_allowed_patterns, _transformations

    _allowed_chars = load_chars_whitelist(_ALLOWED_CHARS_PATH)
    _allowed_patterns = load_patterns(_ALLOWED_PATTERNS_PATH)
    _not_allowed_patterns = load_patterns(_NOT_ALLOWED_PATTERNS_PATH, multiline=True)
    _transformations = load_transformations(_TRANSFORMATIONS_PATH)


def strip_surrounding_punctuation(word):
    """Strip leading and trailing punctuation, preserving hyphens."""
    leading_match = re.match(r'[^\w\s-]*', word)
    trailing_match = re.search(r'[^\w\s-]*$', word)

    leading = leading_match.group() if leading_match else ''
    trailing = trailing_match.group() if trailing_match else ''

    clean = word[len(leading):len(word) - len(trailing)] if trailing else word[len(leading):]
    return clean, leading, trailing


def passes_filter(word):
    """Two-stage word filter: allowed chars first, allowed patterns as fallback."""
    if all(c in _allowed_chars for c in word):
        return True
    return any(pattern.fullmatch(word) for pattern in _allowed_patterns)


def overlaps_span(start, end, spans):
    """Return True when [start, end) overlaps any (span_start, span_end)."""
    return any(start < span_end and span_start < end
               for span_start, span_end in spans)


def absorb_same_type_tags(tags):
    """Drop tags whose word is a strict substring of a longer same-type tag."""
    survivors = []
    for tag in tags:
        absorbed = any(
            other is not tag
            and other['type'] == tag['type']
            and len(other['word']) > len(tag['word'])
            and tag['word'] in other['word']
            for other in tags
        )
        if not absorbed:
            survivors.append(tag)
    return survivors


def detect_tags(text, stats):
    """Detect URL/email/phone tags and the spans they occupy in text."""
    tags = []
    spans = []
    seen = set()

    def emit(word, tag_type, start, end):
        key = (word, tag_type)
        if key not in seen:
            seen.add(key)
            tags.append({'word': word, 'type': tag_type})
        spans.append((start, end))

    for match in _URL_RE.finditer(text):
        word = match.group().rstrip(_TAG_TRAILING_PUNCT)
        if word:
            emit(word, 'url', match.start(), match.start() + len(word))

    for match in _EMAIL_RE.finditer(text):
        word = match.group().rstrip(_TAG_TRAILING_PUNCT)
        if word:
            emit(word, 'email', match.start(), match.start() + len(word))

    for match in _PHONE_RE.finditer(text):
        if overlaps_span(match.start(), match.end(), spans):
            continue
        raw = match.group()
        if not 8 <= sum(char.isdigit() for char in raw) <= 12:
            continue
        word = re.sub(r'\s+', ' ', raw).strip()
        if word:
            emit(word, 'phone', match.start(), match.end())

    tags = absorb_same_type_tags(tags)
    for tag in tags:
        stats[f"{tag['type']}_tags"] += 1

    return tags, spans


def process_text(text, stats):
    """Run the extraction pipeline for one page; return (text, tags)."""
    text, joins = re.subn(r'\u00ad\s*', '', text)
    stats['soft_hyphen_joins'] += joins

    for pattern in _not_allowed_patterns:
        text, removals = pattern.subn(' ', text)
        if removals:
            key = pattern.pattern
            stats['blacklist_removals'][key] = stats['blacklist_removals'].get(key, 0) + removals

    text = re.sub(r'[ \t]+', ' ', text)

    for from_str, to_str in _transformations:
        if not from_str:
            continue
        count = text.count(from_str)
        if not count:
            continue
        text = text.replace(from_str, to_str)
        key = f'{from_str} -> {to_str}'
        stats['transformations_applied'][key] = stats['transformations_applied'].get(key, 0) + count

    tags, tag_spans = detect_tags(text, stats)
    kept_tokens = []

    for match in re.finditer(r'\S+', text):
        token = match.group()
        word, _, _ = strip_surrounding_punctuation(token)
        tagged = overlaps_span(match.start(), match.end(), tag_spans)

        if tagged or passes_filter(word):
            kept_tokens.append(token)
            stats['tokens_kept'] += 1
        else:
            stats['tokens_dropped'] += 1
            for char in word:
                if char not in _allowed_chars:
                    _illegal_chars.setdefault(char, set()).add(word)

    return ' '.join(kept_tokens), tags


def get_illegal_chars_report():
    """Print dropped words grouped by offending character."""
    for char, word_set in sorted(_illegal_chars.items()):
        print('-' * 10)
        print(f"illegal group:'{char}':")
        for word in sorted(word_set):
            print(f"  '{word}'")


def load_registry(registry_path):
    """Load registry.json."""
    with open(registry_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def full_relative_path(file_entry):
    """Return the full relative file path for a registry entry."""
    if 'relative_path' not in file_entry:
        raise KeyError(
            f"Registry entry is missing 'relative_path': {file_entry!r}"
        )
    return posixpath.join(
        file_entry['relative_path'], file_entry['file_name'],
    )


def build_skip_map(registry_data):
    """Build {full_relative_path: set(unprocessed_pages)} from registry data."""
    registry_map = {}
    for file_entry in registry_data['files']:
        relative_path = full_relative_path(file_entry)
        unprocessed_pages = set(file_entry.get('unprocessed_pages', []))
        if unprocessed_pages:
            registry_map[relative_path] = unprocessed_pages
    return registry_map


def extract(registry_path='registry.json', corpus_location='raw_corpus_v2.json', quiet=False):
    """Extract text from registry PDFs and write raw_corpus_v2.json."""
    global _illegal_chars

    registry_data = load_registry(registry_path)
    registry_map = build_skip_map(registry_data)

    load_all_configs()
    _illegal_chars = {}

    stats = {
        'files': 0,
        'pages': 0,
        'skipped_pages': 0,
        'tokens_kept': 0,
        'tokens_dropped': 0,
        'unique_words': 0,
        'blacklist_removals': {},
        'transformations_applied': {},
        'soft_hyphen_joins': 0,
        'illegal_chars': {},
        'url_tags': 0,
        'email_tags': 0,
        'phone_tags': 0,
    }

    files = []
    all_words = set()

    for file_entry in registry_data['files']:
        file_name = file_entry['file_name']
        relative_path = file_entry['relative_path']
        full_relative_path_value = full_relative_path(file_entry)
        directory = file_entry.get('directory', './raw_pdfs')
        file_path = os.path.join(
            directory, relative_path.replace('/', os.sep), file_name
        )

        if not os.path.exists(file_path):
            raise FileNotFoundError(
                f"Registry lists file '{full_relative_path_value}' but it does not exist at '{file_path}'"
            )

        if not quiet:
            print(f"\n=== Processing file: {file_name} ===")

        skip_pages = registry_map.get(full_relative_path_value)

        try:
            doc = pyMupdfClient.Document(str(file_path))
        except Exception as exc:
            raise RuntimeError(f"Failed to open PDF '{file_path}': {exc}") from exc

        file_entry_out = {
            'file_name': file_name,
            'relative_path': relative_path,
            'pages': [],
        }
        files.append(file_entry_out)
        stats['files'] += 1

        for page_num in range(len(doc)):
            if skip_pages and page_num in skip_pages:
                stats['skipped_pages'] += 1
                if not quiet:
                    print(f"file:{file_name} not processed page {page_num}")
                continue

            page = doc[page_num]
            text = page.get_text()
            cleaned_text, tags = process_text(text, stats)

            if cleaned_text.strip():
                page_entry = {
                    'page_nr': page_num,
                    'text': cleaned_text,
                }
                if tags:
                    page_entry['tags'] = tags
                file_entry_out['pages'].append(page_entry)
                stats['pages'] += 1
                for word in cleaned_text.split():
                    all_words.add(word)

        doc.close()

    stats['unique_words'] = len(all_words)
    stats['illegal_chars'] = {
        char: sorted(word_set) for char, word_set in sorted(_illegal_chars.items())
    }

    corpus = {
        'metadata': {
            'unique_words_count': len(all_words),
            'stats': {
                'extract': stats,
            },
        },
        'files': files,
    }

    with open(corpus_location, 'w', encoding='utf-8') as f:
        json.dump(corpus, f, indent=2, ensure_ascii=False)

    return corpus


def main():
    parser = argparse.ArgumentParser(
        description='Extract and clean text from PDFs listed in registry.json'
    )
    parser.add_argument('--registry', default='registry.json',
                        help='Path to registry.json file')
    parser.add_argument('--corpus-location', default='raw_corpus_v2.json',
                        help='Output corpus JSON file')
    parser.add_argument('--quiet', action='store_true',
                        help='Suppress progress and illegal-character report')
    args = parser.parse_args()

    extract(
        registry_path=args.registry,
        corpus_location=args.corpus_location,
        quiet=args.quiet,
    )

    if not args.quiet:
        print("\n=== Illegal characters report ===")
        get_illegal_chars_report()


if __name__ == '__main__':
    main()
