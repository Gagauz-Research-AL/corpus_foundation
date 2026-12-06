#!/usr/bin/env python3
import argparse
import json
import re


_SENTENCE_SPLIT_RE = re.compile(
    r"(?<!(?<![A-ZÄÜÖÇŢŞ])[A-ZÄÜÖÇŢŞ]\.)"
    r"(?<=\.|!|\?|;)\s*"
    r"(?=[\"']{0,1}[A-ZÄÜÖÇŢŞ][^.!?]{4})"
)

_LEADING_PUNCT_RE = re.compile(r'[^\w\s-]*')
_TRAILING_PUNCT_RE = re.compile(r'[^\w\s-]*$')

_TAG_TYPES = (
    'hyphenised',
    'romanism',
    'hyphenated-multi-variant',
    'hyphenised-reduplication',
    'proper-term',
    'proper-name',
    'dehyphenised-auto',
    'deromanised-auto',
    'url',
    'email',
    'phone',
)

_SUBSTRING_TAG_TYPES = {'url', 'email', 'phone'}

_MAX_SAMPLES = 40


def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(data, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def split_sentences(text):
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def split_sentences_protected(text, tags):
    """Split sentences without cutting through URL/email/phone tag words."""
    words = sorted(
        {
            tag.get('word', '')
            for tag in tags
            if tag.get('type') in _SUBSTRING_TAG_TYPES and tag.get('word')
        },
        key=len,
        reverse=True,
    )
    protected = {}
    for index, word in enumerate(words):
        placeholder = f'\ue000{index}\ue001'
        if word in text:
            protected[placeholder] = word
            text = text.replace(word, placeholder)

    parts = split_sentences(text)
    if protected:
        for index, part in enumerate(parts):
            for placeholder, word in protected.items():
                part = part.replace(placeholder, word)
            parts[index] = part
    return parts


def build_token_maps(text):
    """Map word cores to (left_pos, right_pos) token offsets, keeping hyphens."""
    exact_map = {}
    lower_map = {}

    for token_match in re.finditer(r'\S+', text):
        token = token_match.group()
        token_start = token_match.start()

        leading_match = _LEADING_PUNCT_RE.match(token)
        trailing_match = _TRAILING_PUNCT_RE.search(token)
        leading_len = leading_match.end() if leading_match else 0
        trailing_len = len(trailing_match.group()) if trailing_match else 0

        core_end = len(token) - trailing_len
        if leading_len >= core_end:
            continue

        core = token[leading_len:core_end]
        left_pos = token_start + leading_len
        right_pos = token_start + core_end

        exact_map.setdefault(core, []).append((left_pos, right_pos))
        lower_map.setdefault(core.lower(), []).append((left_pos, right_pos))

    return exact_map, lower_map


def find_tag_occurrences(word, exact_map, lower_map):
    """Return offsets for exact-case matches, falling back to case-insensitive."""
    if not word:
        return []

    occurrences = exact_map.get(word)
    if occurrences:
        return occurrences
    return lower_map.get(word.lower(), [])


def find_substring_occurrences(text, word):
    """Return every exact substring occurrence of word in text."""
    if not word:
        return []

    occurrences = []
    start = text.find(word)
    while start != -1:
        occurrences.append((start, start + len(word)))
        start = text.find(word, start + 1)
    return occurrences


def build_candidates(tag):
    if tag.get('type') != 'hyphenated-multi-variant':
        return []
    candidate = tag.get('candidate')
    return [candidate] if candidate is not None else []


def new_stats():
    return {
        'files': 0,
        'pages': 0,
        'sentences': 0,
        'tasks': 0,
        'tag_types': {tag_type: 0 for tag_type in _TAG_TYPES},
        'tag_not_found': 0,
        'tag_not_found_samples': [],
        'total_tags': 0,
    }


def build_tasks(corpus, stats):
    tasks = []

    for file_entry in corpus.get('files', []):
        file_name = file_entry['file_name']
        relative_path = file_entry.get('relative_path', '')
        stats['files'] += 1

        for page in file_entry.get('pages', []):
            stats['pages'] += 1
            page_nr = page['page_nr']
            text = page.get('text', '')
            tags = page.get('tags', [])
            sentences = split_sentences_protected(text, tags)
            total_sentences = len(sentences)
            stats['sentences'] += total_sentences

            tag_found = [False] * len(tags)

            for sentence_index, sentence in enumerate(sentences, start=1):
                exact_map, lower_map = build_token_maps(sentence)
                matches = []

                for tag_index, tag in enumerate(tags):
                    word = tag.get('word', '')
                    if tag.get('type') in _SUBSTRING_TAG_TYPES:
                        occurrences = find_substring_occurrences(
                            sentence, word
                        )
                    else:
                        occurrences = find_tag_occurrences(
                            word, exact_map, lower_map
                        )
                    if occurrences:
                        tag_found[tag_index] = True
                    for left_pos, right_pos in occurrences:
                        matches.append((left_pos, right_pos, tag))

                matches.sort(
                    key=lambda item: (
                        item[0],
                        item[1],
                        item[2].get('type', ''),
                    )
                )

                sentence_tags = []
                seen_entries = set()
                for left_pos, right_pos, tag in matches:
                    tag_type = tag.get('type', '')
                    candidates = build_candidates(tag)
                    entry_key = (
                        left_pos, right_pos, tag_type, tuple(candidates),
                    )
                    if entry_key in seen_entries:
                        continue
                    seen_entries.add(entry_key)
                    sentence_tags.append({
                        'left_pos': left_pos,
                        'right_pos': right_pos,
                        'type': tag_type,
                        'candidates': candidates,
                    })
                    stats['tag_types'][tag_type] = (
                        stats['tag_types'].get(tag_type, 0) + 1
                    )
                    stats['total_tags'] += 1

                tasks.append({
                    'data': {
                        'raw_text': sentence,
                        'file_name': file_name,
                        'relative_path': relative_path,
                        'page_nr': page_nr,
                        'sentence_index': sentence_index,
                        'total_sentences': total_sentences,
                        'file_line': f'{file_name} | page {page_nr + 1}',
                        'page_line': (
                            f'sentence {sentence_index}/{total_sentences} '
                            f'({(sentence_index / total_sentences) * 100:.0f}%)'
                        ),
                        'tags': sentence_tags,
                    }
                })
                stats['tasks'] += 1

            for tag, was_found in zip(tags, tag_found):
                if was_found:
                    continue
                stats['tag_not_found'] += 1
                if len(stats['tag_not_found_samples']) < _MAX_SAMPLES:
                    stats['tag_not_found_samples'].append({
                        'word': tag.get('word', ''),
                        'type': tag.get('type', ''),
                        'file_name': file_name,
                        'page_nr': page_nr,
                    })

    return tasks


def print_summary(stats, output_path):
    print("\n" + "=" * 70)
    print("LABEL STUDIO EXPORT REPORT")
    print("=" * 70)
    print(f"Files:                        {stats['files']}")
    print(f"Pages:                        {stats['pages']}")
    print(f"Sentences:                    {stats['sentences']}")
    print(f"Tasks:                        {stats['tasks']}")

    print("\nTAGS PER TYPE")
    for tag_type, count in stats['tag_types'].items():
        print(f"  {tag_type:<28} {count}")

    print(f"\nTag not found:                {stats['tag_not_found']}")
    samples = stats['tag_not_found_samples']
    if samples:
        print(f"Tag not found examples (up to {_MAX_SAMPLES}):")
        for sample in samples:
            print(f"  - '{sample['word']}' [{sample['type']}] "
                  f"(file: {sample['file_name']}, page: {sample['page_nr']})")

    print(f"\nTotal tags:                   {stats['total_tags']}")
    print(f"Saved {output_path}")
    print("=" * 70)


def export(input_path='deromanised_corpus_v2.json',
           output_path='labelstudio_import_v2.json',
           quiet=False):
    corpus = load_json(input_path)
    stats = new_stats()
    tasks = build_tasks(corpus, stats)
    save_json(tasks, output_path)

    if not quiet:
        print_summary(stats, output_path)


def main():
    parser = argparse.ArgumentParser(
        description='Export a v2 corpus to a Label Studio task list'
    )
    parser.add_argument('--input', default='deromanised_corpus_v2.json',
                        help='Input corpus JSON file')
    parser.add_argument('--output', default='labelstudio_import_v2.json',
                        help='Output Label Studio tasks JSON file')
    parser.add_argument('--quiet', action='store_true',
                        help='Suppress progress and report')
    args = parser.parse_args()

    export(
        input_path=args.input,
        output_path=args.output,
        quiet=args.quiet,
    )


if __name__ == '__main__':
    main()
