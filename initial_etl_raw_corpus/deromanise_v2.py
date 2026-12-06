#!/usr/bin/env python3
import argparse
import json
import re


ROMANIAN_TO_GAGAUZ = {
    'ș': 'ş',
    'ț': 'ţ',
    'Ș': 'Ş',
    'Ț': 'Ţ',
}

_ROMANIAN_TO_GAGAUZ_TABLE = str.maketrans(ROMANIAN_TO_GAGAUZ)
_ROMANIAN_DIACRITICS_RE = re.compile(r'[șțȘȚ]')

_MAX_EXAMPLES = 10

_KNOWN_FALSE_ROMANIANISMS_PATH = (
    'deromanise_files/known_false_romanianisms.txt'
)

_INFO_TAG_TYPES = {'url', 'email', 'phone', 'deromanised-auto'}


def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(data, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def split_word_and_punct(token):
    """Return (word, leading punctuation, trailing punctuation), keeping hyphens."""
    leading_match = re.match(r'[^\w\s-]*', token)
    trailing_match = re.search(r'[^\w\s-]*$', token)
    leading = leading_match.group() if leading_match else ''
    trailing = trailing_match.group() if trailing_match else ''
    end = len(token) - len(trailing) if trailing else len(token)
    return token[len(leading):end], leading, trailing


def build_known_words(corpus):
    """Build a lowercase vocabulary from all corpus words, keeping hyphens/numbers."""
    known_words = set()
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            for token in page.get('text', '').split():
                word, _, _ = split_word_and_punct(token)
                if word:
                    known_words.add(word.lower())
    return known_words


def iter_words_with_diacritics(text):
    """Yield (word, prefix, suffix) for tokens containing Romanian diacritics."""
    for token in text.split():
        word, prefix, suffix = split_word_and_punct(token)
        if word and _ROMANIAN_DIACRITICS_RE.search(word):
            yield word, prefix, suffix


def map_romanisms(word):
    return word.translate(_ROMANIAN_TO_GAGAUZ_TABLE)


def load_false_romanianisms(path=_KNOWN_FALSE_ROMANIANISMS_PATH):
    """Load normalized confirmed Gagauz forms; a missing bank is empty."""
    bank = set()
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                term = raw_line.strip()
                if term:
                    bank.add(map_romanisms(term).casefold())
    except FileNotFoundError:
        return set()
    return bank


def _word_token_pattern(word):
    """Match a token's word core, allowing only punctuation around it."""
    return (r'(?<!\S)[^\w\s-]*' + re.escape(word)
            + r'[^\w\s-]*(?=\s|$)')


def word_exists(text, word):
    if not word:
        return False
    return re.search(_word_token_pattern(word), text) is not None


def replace_word(text, old, new):
    """Replace whole-word occurrences, leaving surrounding punctuation intact."""
    if old == new:
        return text
    pattern = re.compile(
        r'(?<!\S)([^\w\s-]*)' + re.escape(old) + r'([^\w\s-]*)(?=\s|$)'
    )
    return pattern.sub(lambda match: match.group(1) + new + match.group(2), text)


def classify_case(word):
    if word.isupper():
        return 'upper'
    if word.istitle():
        return 'title'
    if word.islower():
        return 'lower'
    return 'mixed'


def add_tag(page, word, tag_type):
    tags = page.setdefault('tags', [])
    for tag in tags:
        if tag.get('word') == word and tag.get('type') == tag_type:
            return
    tags.append({'word': word, 'type': tag_type})


def remove_tag(page, word, tag_type):
    tags = page.get('tags')
    if not tags:
        return
    page['tags'] = [
        tag for tag in tags
        if not (tag.get('word') == word and tag.get('type') == tag_type)
    ]


def retarget_tags(page, old_word, new_word):
    for tag in page.get('tags', []):
        if tag.get('word') == old_word:
            tag['word'] = new_word


def dedupe_tags(page):
    tags = page.get('tags')
    if not tags:
        return
    by_key = {}
    order = []
    for tag in tags:
        if tag.get('type') == 'romanism':
            tag.pop('candidate', None)
        key = (tag.get('word'), tag.get('type'))
        if key not in by_key:
            by_key[key] = tag
            order.append(key)
        elif tag.get('candidate') and not by_key[key].get('candidate'):
            by_key[key]['candidate'] = tag['candidate']
    page['tags'] = [by_key[key] for key in order]


def drop_stale_tags(page):
    tags = page.get('tags')
    if not tags:
        return
    text = page.get('text', '')
    page['tags'] = [
        tag for tag in tags
        if (tag.get('type') in _INFO_TAG_TYPES
            or word_exists(text, tag.get('word', '')))
    ]


def gather_candidates(page):
    """Return distinct words to check: text words plus existing romanism tags."""
    text = page.get('text', '')
    tags = page.get('tags', [])
    info_tagged = {
        tag.get('word') for tag in tags
        if tag.get('type') in _INFO_TAG_TYPES
    }
    candidates = []
    seen = set()

    for word, _, _ in iter_words_with_diacritics(text):
        if word in info_tagged or word in seen:
            continue
        seen.add(word)
        candidates.append(word)

    for tag in tags:
        if tag.get('type') != 'romanism':
            continue
        word = tag.get('word', '')
        if not word or word in info_tagged or word in seen:
            continue
        if not word_exists(text, word):
            continue
        seen.add(word)
        candidates.append(word)

    return candidates


def count_romanism_tags(corpus):
    count = 0
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            for tag in page.get('tags', []):
                if tag.get('type') == 'romanism':
                    count += 1
    return count


def process_page(page, file_name, known_words, stats, false_romanianisms=None):
    candidates = gather_candidates(page)
    if false_romanianisms is None:
        false_romanianisms = set()

    for word in candidates:
        if not word_exists(page.get('text', ''), word):
            continue

        corrected = map_romanisms(word)
        stats['checked'] += 1
        stats['case_stats'][classify_case(word)] += 1

        if corrected.casefold() in false_romanianisms:
            page['text'] = replace_word(page.get('text', ''), word, corrected)
            retarget_tags(page, word, corrected)
            remove_tag(page, corrected, 'romanism')
            add_tag(page, corrected, 'deromanised-auto')
            stats['false_romanism_found'] += 1
            continue

        if corrected.lower() in known_words:
            page['text'] = replace_word(page.get('text', ''), word, corrected)
            retarget_tags(page, word, corrected)
            remove_tag(page, corrected, 'romanism')
            stats['found'] += 1
            if len(stats['found_examples']) < _MAX_EXAMPLES:
                stats['found_examples'].append({
                    'original': word,
                    'corrected': corrected,
                    'file_name': file_name,
                    'page_nr': page.get('page_nr'),
                })
        else:
            add_tag(page, word, 'romanism')
            stats['not_found'] += 1
            if len(stats['not_found_examples']) < _MAX_EXAMPLES:
                stats['not_found_examples'].append({
                    'original': word,
                    'corrected': corrected,
                    'file_name': file_name,
                    'page_nr': page.get('page_nr'),
                })

    dedupe_tags(page)
    drop_stale_tags(page)
    if not page.get('tags'):
        page.pop('tags', None)


def new_stats():
    return {
        'checked': 0,
        'found': 0,
        'not_found': 0,
        'romanism_tags': 0,
        'false_romanism_found': 0,
        'case_stats': {
            'lower': 0,
            'upper': 0,
            'title': 0,
            'mixed': 0,
        },
        'found_examples': [],
        'not_found_examples': [],
    }


def print_summary(stats):
    print("\n" + "=" * 70)
    print("DEROMANISATION REPORT")
    print("=" * 70)
    print(f"Total checked:                 {stats['checked']}")
    print(f"Found (corrected):             {stats['found']}")
    print(f"False-romanism bank hits:      "
          f"{stats['false_romanism_found']}")
    print(f"Not found (tagged romanism):   {stats['not_found']}")
    print(f"romanism tags:                 {stats['romanism_tags']}")

    print("\nCASE")
    for key in ('lower', 'upper', 'title', 'mixed'):
        print(f"  {key:<10} {stats['case_stats'].get(key, 0)}")

    found_examples = stats['found_examples']
    if found_examples:
        print("\nFound examples (up to 10):")
        for item in found_examples[:_MAX_EXAMPLES]:
            print(f"  - '{item['original']}' -> '{item['corrected']}' "
                  f"(file: {item['file_name']}, page: {item['page_nr']})")

    not_found_examples = stats['not_found_examples']
    if not_found_examples:
        print("\nNot found examples (up to 10):")
        for item in not_found_examples[:_MAX_EXAMPLES]:
            print(f"  - '{item['original']}' -> '{item['corrected']}' "
                  f"(file: {item['file_name']}, page: {item['page_nr']})")
    print("=" * 70)


def deromanise(input_path='dehyphenised_corpus_v2.json',
               output_path='deromanised_corpus_v2.json',
               quiet=False,
               bank_path=_KNOWN_FALSE_ROMANIANISMS_PATH):
    corpus = load_json(input_path)
    known_words = build_known_words(corpus)
    false_romanianisms = load_false_romanianisms(bank_path)

    metadata = corpus.setdefault('metadata', {})
    metadata_stats = metadata.setdefault('stats', {})
    previous_stats = metadata_stats.get('deromanise')

    stats = new_stats()

    if not quiet:
        print(f"Known words: {len(known_words)}")
        print(f"False-romanism bank: {len(false_romanianisms)} terms")
        print("Processing corpus...")

    for file_entry in corpus.get('files', []):
        file_name = file_entry.get('file_name', '')
        for page in file_entry.get('pages', []):
            process_page(
                page, file_name, known_words, stats, false_romanianisms,
            )

    stats['romanism_tags'] = count_romanism_tags(corpus)

    # Keep cumulative stats when a rerun over already processed output has
    # nothing new to correct, so rerunning the stage is idempotent.
    has_new_work = (
        stats['found'] > 0
        or stats['false_romanism_found'] > 0
        or previous_stats is None
        or stats['not_found'] != previous_stats.get('not_found')
        or stats['romanism_tags'] != previous_stats.get('romanism_tags')
    )
    if has_new_work:
        metadata_stats['deromanise'] = stats
    else:
        stats = previous_stats

    save_json(corpus, output_path)

    if not quiet:
        print_summary(stats)
        print(f"Saved {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description='Replace Romanian diacritics with Gagauz equivalents (v2)'
    )
    parser.add_argument('--input', default='dehyphenised_corpus_v2.json',
                        help='Input corpus JSON file')
    parser.add_argument('--output', default='deromanised_corpus_v2.json',
                        help='Output corpus JSON file')
    parser.add_argument('--quiet', action='store_true',
                        help='Suppress progress and report')
    args = parser.parse_args()

    deromanise(
        input_path=args.input,
        output_path=args.output,
        quiet=args.quiet,
    )


if __name__ == '__main__':
    main()
