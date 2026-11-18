#!/usr/bin/env python3
import argparse
import json
import re
from collections import Counter


_KNOWN_HYPHENATED_PATH = 'dehyphenise_files/known_hyphenated_words.txt'
_KNOWN_HYPHENATED_PATTERNS_PATH = 'dehyphenise_files/known_hyphenated_word_patterns.txt'
_KNOWN_WORD_BANK_PATH = 'dehyphenise_files/known_word_bank.txt'

_PEOPLE_ORG_NAMES_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+(\s*-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+)+')
_PROPER_TERM_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]*\s*(\-\s*[A-ZÄÊÇIİÖŞŢÜȘȚ]+[a-zäçêıöşţü]+)+')
_HYPHEN_CANDIDATE_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+\s*(-\s*[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+)+')
MAX_HYPHENS = 6

_INFO_TAG_TYPES = {
    'dehyphenised-auto',
    'hyphenated-multi-variant',
    'hyphenised-reduplication',
    'proper-term',
    'proper-name',
    'url',
    'email',
    'phone',
}

_PRESERVED_INFO_TAG_TYPES = {'url', 'email', 'phone'}


def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(data, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_known_words(path):
    """Load a one-term-per-line word list; missing files are treated as empty."""
    exact = set()
    lower = set()
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                word = raw_line.strip()
                if word:
                    exact.add(word)
                    lower.add(word.lower())
    except FileNotFoundError:
        return set(), set()
    return exact, lower


def load_known_hyphenated(path):
    """Load the known hyphenated-term database; missing file means no terms."""
    exact = set()
    lower = set()
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for raw_line in f:
                term = raw_line.strip()
                if term:
                    exact.add(term)
                    lower.add(term.lower())
    except FileNotFoundError:
        return set(), set()
    return exact, lower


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


def split_word_and_punct(token):
    """Return (word, leading punctuation, trailing punctuation), keeping hyphens."""
    leading_match = re.match(r'[^\w\s-]*', token)
    trailing_match = re.search(r'[^\w\s-]*$', token)
    leading = leading_match.group() if leading_match else ''
    trailing = trailing_match.group() if trailing_match else ''
    end = len(token) - len(trailing) if trailing else len(token)
    return token[len(leading):end], leading, trailing


def normalize_hyphenation(text):
    """Collapse spaces around hyphens in candidate sequences."""
    return _HYPHEN_CANDIDATE_RE.sub(
        lambda match: re.sub(r'\s*-\s*', '-', match.group(0)),
        text,
    )


def word_exists(text, word):
    if not word:
        return False
    pattern = r'(?<![\w-])' + re.escape(word) + r'(?![\w-])'
    return re.search(pattern, text) is not None


def replace_word(text, old, new):
    """Replace whole-word occurrences, leaving surrounding punctuation intact."""
    if old == new:
        return text
    pattern = re.compile(r'(?<![\w-])' + re.escape(old) + r'(?![\w-])')
    return pattern.sub(lambda match: new, text)


def build_vocabulary(corpus, bank_exact=None, bank_lower=None):
    """Build exact and lowercase vocabularies from page text, excluding candidates."""
    exact = set()
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            for token in page.get('text', '').split():
                word, _, _ = split_word_and_punct(token)
                if not word:
                    continue
                if _HYPHEN_CANDIDATE_RE.fullmatch(word):
                    continue
                exact.add(word)
    lower = {word.lower() for word in exact}
    if bank_exact:
        exact.update(bank_exact)
        lower.update(bank_lower or set())
    return exact, lower


def is_known_word(word, vocab):
    exact, lower = vocab
    return word in exact or word.lower() in lower


def is_reduplication(word, vocab):
    """Return True for equal case-insensitive hyphenated parts that are known words."""
    parts = word.split('-')
    if len(parts) < 2:
        return False
    if any(not part for part in parts):
        return False
    if len({part.lower() for part in parts}) != 1:
        return False
    repeated = parts[0]
    if not any(char.isalpha() for char in repeated):
        return False
    return is_known_word(repeated, vocab)


def is_known_hyphenated(word, known_hyph, known_hyph_lower, patterns):
    if word in known_hyph or word.lower() in known_hyph_lower:
        return True
    return any(pattern.search(word) for pattern in patterns)


def classify_case(word, exact_set):
    if word in exact_set:
        return 'exact'
    if word.isupper():
        return 'upper'
    if word.istitle():
        return 'title'
    if word.islower():
        return 'lower'
    return 'mixed'


def case_type_from_case(case):
    return f'{case}_case'


def generate_variants(word):
    """Generate all non-identity keep/remove hyphen combinations."""
    parts = word.split('-')
    hyphen_count = len(parts) - 1
    if hyphen_count <= 0 or hyphen_count > MAX_HYPHENS:
        return []

    variants = []
    identity = (1 << hyphen_count) - 1
    for mask in range(1 << hyphen_count):
        if mask == identity:
            continue
        variant = parts[0]
        for index, part in enumerate(parts[1:]):
            if mask & (1 << index):
                variant += '-' + part
            else:
                variant += part
        variants.append(variant)
    return variants


def greedy_partial(parts, vocab):
    """Greedily join the longest known chunks, keeping unresolved hyphens."""
    chunks = []
    index = 0
    while index < len(parts):
        cache = ''
        best_word = None
        best_end = index + 1
        for end in range(index + 1, len(parts) + 1):
            cache += parts[end - 1]
            if is_known_word(cache, vocab):
                best_word = cache
                best_end = end
        if best_word is not None:
            chunks.append(best_word)
            index = best_end
        else:
            chunks.append(parts[index])
            index += 1
    return chunks


def resolve_word(word, pass_no, vocab, known_hyph, known_hyph_lower, patterns):
    """Resolve a candidate with precedence P -> R -> B -> A -> C."""
    parts = word.split('-')
    hyphen_count = len(parts) - 1
    base = {
        'phase': None,
        'action': None,
        'resolved': False,
        'new_word': None,
        'tag_type': None,
        'auto': False,
        'case': None,
        'candidate': None,
        'hyphens_before': hyphen_count,
        'hyphens_after': hyphen_count,
        'capped': False,
    }

    if _PEOPLE_ORG_NAMES_RE.search(word):
        result = dict(base)
        result.update(phase='P', action='proper_name', resolved=True, tag_type='proper-name')
        return result

    if _PROPER_TERM_RE.search(word):
        result = dict(base)
        result.update(phase='P', action='proper_term', resolved=True, tag_type='proper-term')
        return result

    if is_reduplication(word, vocab):
        result = dict(base)
        result.update(phase='R', action='reduplication', resolved=True,
                      tag_type='hyphenised-reduplication')
        return result

    if is_known_hyphenated(word, known_hyph, known_hyph_lower, patterns):
        joined = ''.join(parts)
        result = dict(base)
        result.update(phase='B', action='known_hyphenated', resolved=True)
        if is_known_word(joined, vocab):
            result.update(action='multi_variant', tag_type='hyphenated-multi-variant',
                          candidate=joined)
        return result

    joined = ''.join(parts)
    if is_known_word(joined, vocab):
        case = classify_case(joined, vocab[0])
        result = dict(base)
        result.update(phase='A', action='whole_word', resolved=True, new_word=joined,
                      tag_type='dehyphenised-auto', auto=True, case=case,
                      hyphens_after=0)
        return result

    capped = hyphen_count > MAX_HYPHENS
    if not capped:
        variants = generate_variants(word)
        term_variants = [
            variant for variant in variants
            if is_known_hyphenated(variant, known_hyph, known_hyph_lower, patterns)
        ]
        if term_variants:
            term_variants.sort(key=lambda variant: (-variant.count('-'), variant))
            variant = term_variants[0]
            case = classify_case(variant, known_hyph)
            result = dict(base)
            result.update(phase='C', action='term_variant', resolved=True,
                          new_word=variant, tag_type='dehyphenised-auto',
                          auto=True, case=case, hyphens_after=variant.count('-'))
            return result

    partial = '-'.join(greedy_partial(parts, vocab))
    result = dict(base)
    result.update(phase='C', capped=capped)
    if partial != word:
        result.update(action='partial', new_word=partial,
                      tag_type='hyphenised', hyphens_after=partial.count('-'))
    else:
        result.update(action='unresolved', tag_type='hyphenised')
    return result


def add_tag(page, word, tag_type, candidate=None):
    tags = page.setdefault('tags', [])
    for tag in tags:
        if tag.get('word') == word and tag.get('type') == tag_type:
            if candidate is not None and not tag.get('candidate'):
                tag['candidate'] = candidate
            return
    new_tag = {'word': word, 'type': tag_type}
    if candidate is not None:
        new_tag['candidate'] = candidate
    tags.append(new_tag)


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


def has_info_tag(page, word):
    return any(
        tag.get('word') == word and tag.get('type') in _INFO_TAG_TYPES
        for tag in page.get('tags', [])
    )


def dedupe_tags(page):
    tags = page.get('tags')
    if not tags:
        return
    by_key = {}
    order = []
    for tag in tags:
        key = (tag.get('word'), tag.get('type'))
        if key not in by_key:
            by_key[key] = tag
            order.append(key)
        elif tag.get('candidate') and not by_key[key].get('candidate'):
            by_key[key]['candidate'] = tag['candidate']
    page['tags'] = [by_key[key] for key in order]


def drop_stale_tags(page, stats):
    tags = page.get('tags')
    if not tags:
        return
    text = page.get('text', '')
    kept = []
    for tag in tags:
        if (tag.get('type') in _PRESERVED_INFO_TAG_TYPES
                or word_exists(text, tag.get('word', ''))):
            kept.append(tag)
        else:
            stats['stale_tags_dropped'] += 1
    page['tags'] = kept


def add_auto_entry(page, word, case_type, pass_no):
    entries = page.setdefault('dehyphenised_auto', [])
    for entry in entries:
        if entry.get('word') == word:
            return
    entries.append({'word': word, 'case_type': case_type, 'pass': pass_no})


def drop_stale_auto_entries(page):
    entries = page.get('dehyphenised_auto')
    if not entries:
        return
    text = page.get('text', '')
    page['dehyphenised_auto'] = [
        entry for entry in entries
        if word_exists(text, entry.get('word', ''))
    ]


def detect_candidates(page):
    """Detect text candidates plus pending tags, skipping informational tags."""
    text = page.get('text', '')
    tags = page.get('tags', [])
    blocked = {
        tag.get('word') for tag in tags
        if tag.get('type') in _INFO_TAG_TYPES
    }

    candidates = []
    seen = set()
    for token in text.split():
        word, _, _ = split_word_and_punct(token)
        if not word or word in seen or word in blocked:
            continue
        if not _HYPHEN_CANDIDATE_RE.fullmatch(word):
            continue
        seen.add(word)
        candidates.append(word)

    for tag in tags:
        if tag.get('type') != 'hyphenised':
            continue
        word = tag.get('word', '')
        if not word or word in seen or word in blocked:
            continue
        if not word_exists(text, word):
            continue
        seen.add(word)
        candidates.append(word)

    return candidates


def apply_result(page, old_word, result, pass_no, pass_stats, stats):
    new_word = result['new_word']
    current_word = old_word
    if new_word and new_word != old_word:
        page['text'] = replace_word(page['text'], old_word, new_word)
        retarget_tags(page, old_word, new_word)
        current_word = new_word

    if result['resolved']:
        remove_tag(page, current_word, 'hyphenised')
    else:
        add_tag(page, current_word, 'hyphenised')

    if result['tag_type'] and result['tag_type'] != 'hyphenised':
        add_tag(page, current_word, result['tag_type'], result.get('candidate'))

    if has_info_tag(page, current_word):
        remove_tag(page, current_word, 'hyphenised')
        result['resolved'] = True

    if result['auto']:
        add_auto_entry(page, current_word, case_type_from_case(result['case']), pass_no)

    pass_stats['detected'] += 1
    if result['resolved']:
        pass_stats['resolved'] += 1
    else:
        pass_stats['unresolved'] += 1
    phase = result['phase']
    pass_stats['phases'][phase] = pass_stats['phases'].get(phase, 0) + 1

    action = result['action']
    if action == 'proper_name':
        stats['preserved']['proper_name'] += 1
    elif action == 'proper_term':
        stats['preserved']['proper_term'] += 1
    elif action == 'known_hyphenated':
        stats['preserved']['known_hyphenated'] += 1
    elif action == 'reduplication':
        stats['preserved']['reduplication'] += 1
    elif action == 'multi_variant':
        stats['preserved']['known_hyphenated'] += 1
        stats['multi_variant']['count'] += 1
        if len(stats['multi_variant']['samples']) < 40:
            stats['multi_variant']['samples'].append({
                'word': old_word,
                'candidate': result['candidate'],
            })
    elif action in ('whole_word', 'term_variant'):
        stats['case'][result['case']] += 1

    hyphens_before = result['hyphens_before']
    if hyphens_before >= 2:
        stats['multi_hyphen']['candidates'] += 1
        stats['multi_hyphen']['hyphens_seen'] += hyphens_before
        if result['capped']:
            stats['multi_hyphen']['capped'] += 1
        if result['hyphens_after'] > 0:
            stats['multi_hyphen']['kept'] += 1
        else:
            stats['multi_hyphen']['removed'] += 1


def process_page(page, file_name, pass_no, pass_stats, stats, vocab,
                 known_hyph, known_hyph_lower, patterns, failed_pass_map):
    page['text'] = normalize_hyphenation(page.get('text', ''))
    drop_stale_tags(page, stats)

    for word in detect_candidates(page):
        if not word_exists(page['text'], word):
            continue
        result = resolve_word(word, pass_no, vocab, known_hyph, known_hyph_lower, patterns)
        apply_result(page, word, result, pass_no, pass_stats, stats)

        failed_key = (file_name, page.get('page_nr'), word)
        failed_pass_map.pop(failed_key, None)
        if not result['resolved']:
            final_word = result['new_word'] or word
            failed_pass_map[(file_name, page.get('page_nr'), final_word)] = pass_no

    dedupe_tags(page)
    drop_stale_tags(page, stats)
    drop_stale_auto_entries(page)
    if not page.get('tags'):
        page.pop('tags', None)
    if not page.get('dehyphenised_auto'):
        page.pop('dehyphenised_auto', None)


def process_pass(corpus, pass_no, bank_exact, bank_lower, known_hyph,
                 known_hyph_lower, patterns, stats, failed_pass_map, quiet):
    vocab = build_vocabulary(corpus, bank_exact, bank_lower)
    pass_stats = {
        'detected': 0,
        'resolved': 0,
        'unresolved': 0,
        'phases': {},
    }

    if not quiet:
        print(f"\nPass {pass_no}: vocabulary size {len(vocab[0])} words")

    for file_entry in corpus.get('files', []):
        file_name = file_entry.get('file_name', '')
        pages = file_entry.get('pages', [])
        for page in pages:
            process_page(page, file_name, pass_no, pass_stats, stats, vocab,
                         known_hyph, known_hyph_lower, patterns, failed_pass_map)
        if not quiet:
            print(f"Pass {pass_no}: processed {file_name} ({len(pages)} pages)")

    return pass_stats


def collect_failed_terms(corpus, failed_pass_map):
    failed_terms = []
    for file_entry in corpus.get('files', []):
        file_name = file_entry.get('file_name', '')
        for page in file_entry.get('pages', []):
            page_nr = page.get('page_nr')
            for tag in page.get('tags', []):
                if tag.get('type') != 'hyphenised':
                    continue
                candidate = tag.get('word', '')
                key = (file_name, page_nr, candidate)
                failed_terms.append({
                    'candidate': candidate,
                    'file_name': file_name,
                    'page': page_nr,
                    'pass': failed_pass_map.get(key, 2),
                })
    return failed_terms


def count_unique_tokens(corpus):
    words = set()
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            words.update(page.get('text', '').split())
    return len(words)


def collect_tag_counts(corpus):
    tag_counts = Counter()
    auto_count = 0
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            for tag in page.get('tags', []):
                tag_counts[tag.get('type')] += 1
            auto_count += len(page.get('dehyphenised_auto', []))
    return tag_counts, auto_count


def print_summary(stats, tag_counts, auto_count):
    pass1 = stats['pass1']
    pass2 = stats['pass2']
    totals = stats['totals']
    total = totals['detected']
    resolved = totals['resolved']
    unresolved = totals['unresolved']

    print("\n" + "=" * 70)
    print("DEHYPHENISATION REPORT")
    print("=" * 70)
    print(f"Total candidates processed:    {total}")
    if total:
        print(f"Successfully resolved:         {resolved}  ({resolved / total * 100:.1f}%)")
        print(f"Unresolved:                    {unresolved}  ({unresolved / total * 100:.1f}%)")
    else:
        print(f"Successfully resolved:         {resolved}")
        print(f"Unresolved:                    {unresolved}")

    print(f"\nPass 1: detected {pass1['detected']}, resolved {pass1['resolved']}, "
          f"unresolved {pass1['unresolved']}")
    print(f"Pass 2: detected {pass2['detected']}, resolved {pass2['resolved']}, "
          f"unresolved {pass2['unresolved']}")

    print("\nCASE")
    for key in ('exact', 'lower', 'upper', 'title', 'mixed'):
        print(f"  {key:<10} {stats['case'][key]}")

    print("\nPRESERVED")
    print(f"  known_hyphenated  {stats['preserved']['known_hyphenated']}")
    print(f"  proper_term       {stats['preserved']['proper_term']}")
    print(f"  proper_name       {stats['preserved']['proper_name']}")
    print(f"  reduplication     {stats['preserved']['reduplication']}")

    print("\nTAGS BY TYPE")
    if tag_counts:
        for tag_type, count in tag_counts.most_common():
            print(f"  {tag_type:<28} {count}")
    else:
        print("  (none)")

    multi_hyphen = stats['multi_hyphen']
    print("\nMULTI-HYPHEN")
    print(f"  candidates {multi_hyphen['candidates']}, hyphens {multi_hyphen['hyphens_seen']}, "
          f"capped {multi_hyphen['capped']}, kept {multi_hyphen['kept']}, "
          f"removed {multi_hyphen['removed']}")

    print(f"\nMulti-variant tags:            {stats['multi_variant']['count']}")
    print(f"Dehyphenised auto entries:     {auto_count}")
    print(f"Stale tags dropped:            {stats['stale_tags_dropped']}")
    print("-" * 70)
    print(f"{'Category':<25} {'Unique':>10} {'Total':>15}")
    print("-" * 70)
    print(f"{'Not found':<25} {stats['failures']['unique']:>10,} "
          f"{stats['failures']['total']:>15,}")
    print("=" * 70)

    max_show = 40

    samples = stats['multi_variant']['samples']
    if samples:
        print(f"\nMULTI-VARIANT SAMPLES ({stats['multi_variant']['count']} total):")
        for sample in samples[:max_show]:
            print(f"  \"{sample['word']}\" -> \"{sample['candidate']}\"")

    failures = stats['failures']['samples']
    if failures:
        print(f"\nFAILURES ({stats['failures']['unique']} unique):")
        for word in failures[:max_show]:
            print(f"  \"{word}\"")
        remaining = stats['failures']['unique'] - len(failures[:max_show])
        if remaining > 0:
            print(f"  ... and {remaining} more")


def dehyphenise(input_path='raw_corpus_v2.json',
                output_path='dehyphenised_corpus_v2.json',
                failed_path='dehyphenised_failed_v2.json',
                quiet=False):
    corpus = load_json(input_path)

    bank_exact, bank_lower = load_known_words(_KNOWN_WORD_BANK_PATH)
    known_hyph, known_hyph_lower = load_known_hyphenated(_KNOWN_HYPHENATED_PATH)
    patterns = load_patterns(_KNOWN_HYPHENATED_PATTERNS_PATH, multiline=True)

    if not quiet:
        print("Step 1: Loading corpus and known dictionaries...")
        print(f"Known hyphenated terms: {len(known_hyph)} "
              f"(patterns: {len(patterns)})")
        print(f"Word bank size: {len(bank_exact)} words")

    stats = {
        'pass1': None,
        'pass2': None,
        'totals': {'detected': 0, 'resolved': 0, 'unresolved': 0},
        'case': {'exact': 0, 'lower': 0, 'upper': 0, 'title': 0, 'mixed': 0},
        'preserved': {'known_hyphenated': 0, 'proper_term': 0, 'proper_name': 0,
                      'reduplication': 0},
        'multi_variant': {'count': 0, 'samples': []},
        'multi_hyphen': {
            'candidates': 0,
            'hyphens_seen': 0,
            'capped': 0,
            'kept': 0,
            'removed': 0,
        },
        'failures': {'unique': 0, 'total': 0, 'samples': []},
        'stale_tags_dropped': 0,
    }
    failed_pass_map = {}

    if not quiet:
        print("\nStep 2: Resolving hyphenated words (pass 1)...")
    pass1_stats = process_pass(
        corpus, 1, bank_exact, bank_lower, known_hyph, known_hyph_lower,
        patterns, stats, failed_pass_map, quiet,
    )

    if not quiet:
        print("\nStep 3: Resolving remaining candidates (pass 2)...")
    pass2_stats = process_pass(
        corpus, 2, bank_exact, bank_lower, known_hyph, known_hyph_lower,
        patterns, stats, failed_pass_map, quiet,
    )

    failed_terms = collect_failed_terms(corpus, failed_pass_map)
    failed_candidates = [term['candidate'] for term in failed_terms]

    stats['pass1'] = pass1_stats
    stats['pass2'] = pass2_stats
    stats['totals']['resolved'] = pass1_stats['resolved'] + pass2_stats['resolved']
    stats['totals']['unresolved'] = len(failed_terms)
    stats['totals']['detected'] = (
        stats['totals']['resolved'] + stats['totals']['unresolved']
    )
    stats['failures']['unique'] = len(set(failed_candidates))
    stats['failures']['total'] = len(failed_terms)
    stats['failures']['samples'] = sorted(set(failed_candidates))[:40]

    metadata = corpus.setdefault('metadata', {})
    metadata_stats = metadata.setdefault('stats', {})
    metadata_stats['dehyphenise'] = stats
    metadata['unique_words_count'] = count_unique_tokens(corpus)
    metadata['hyphenated_candidates_count'] = stats['totals']['detected']

    save_json(corpus, output_path)
    save_json({'terms': failed_terms}, failed_path)

    if not quiet:
        tag_counts, auto_count = collect_tag_counts(corpus)
        print_summary(stats, tag_counts, auto_count)
        print(f"\nSaved {output_path}")
        print(f"Saved {failed_path}")


def main():
    parser = argparse.ArgumentParser(
        description='Resolve hyphenated words and write a tagged corpus (v2)'
    )
    parser.add_argument('--input', default='raw_corpus_v2.json',
                        help='Input corpus JSON file')
    parser.add_argument('--output', default='dehyphenised_corpus_v2.json',
                        help='Output corpus JSON file')
    parser.add_argument('--failed', default='dehyphenised_failed_v2.json',
                        help='Output failed-terms JSON file')
    parser.add_argument('--quiet', action='store_true',
                        help='Suppress progress and report')
    args = parser.parse_args()

    dehyphenise(
        input_path=args.input,
        output_path=args.output,
        failed_path=args.failed,
        quiet=args.quiet,
    )


if __name__ == '__main__':
    main()
