#!/usr/bin/env python3
import json
import re
import string
from typing import Set, Dict, Any
from collections import Counter
from dehyphenise_util import dehyphenise_v2, _HYPHEN_CANDIDATE_RE

PUNCTUATION = string.punctuation + "«»—–…"
_STRICT_HYPHEN_RE = re.compile(r'[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]+\s*(-\s*[A-ZÄÊÇIİÖŞŢÜȘȚa-zäçêıöşţü]*)+')

def clean_word(word: str) -> str:
    return word.strip(PUNCTUATION)

def normalize_hyphenation(text: str) -> str:
    return _HYPHEN_CANDIDATE_RE.sub(
        lambda m: re.sub(r'\s*-\s*', '-', m.group(0)),
        text
    )

def load_corpus(path: str = 'raw_corpus.json') -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def load_all_unique_words(corpus_data: dict) -> Set[str]:
    words = set()
    for file_entry in corpus_data.get('files', []):
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            text = re.sub(_HYPHEN_CANDIDATE_RE, "", text)
            page_words = re.split(r'[\s+\,\!\?\"\']', text)
            for word in page_words:
                cleaned = clean_word(word)
                if cleaned:
                    words.add(cleaned)
    return words

def hyphenated_candidates_count(corpus_data: dict) -> int:
    count = 0
    for file_entry in corpus_data.get('files', []):
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            count += text.count('<hyphenated-candidate>')
    return count


def process_and_collect(corpus_data: dict, unique_words: Set[str], unique_words_lower: Set[str]) -> tuple:
    stats = {
        'exact_count': 0,
        'lowercase_count': 0,
        'failure_count': 0,
        'exact_words': Counter(),
        'lowercase_words': Counter(),
        'failure_candidates': Counter(),
        'failure_mapping': {},
    }

    for file_entry in corpus_data.get('files', []):
        file_name = file_entry['file_name']
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            if not text: continue

            text = normalize_hyphenation(text)
            result = dehyphenise_v2(text, unique_words, unique_words_lower)

            page['text'] = result['text']
            
            # Clean text: collapse <hyphenated>...</hyphenated> for successes into plain word
            page['text'] = re.sub(r'<hyphenated>(?!.*<unknown>).*?</hyphenated>',
                                   lambda m: re.sub(r'<[^>]*>', '', m.group()),
                                   page['text'], flags=re.DOTALL)
            
            auto_dehyphenised = []
            for s in result['hyphenised']:
                # Extract plain word by removing all XML tags
                plain_word = re.sub(r'<[^>]*>', '', s)
                
                if '<unknown>' not in s:
                    # Determine case from tags
                    case_type = 'lower_case'
                    if '<known-exact_case>' in s:
                        case_type = 'exact_case'
                    
                    if case_type == 'exact_case':
                        stats['exact_count'] += 1
                        stats['exact_words'][plain_word] += 1
                    else:
                        stats['lowercase_count'] += 1
                        stats['lowercase_words'][plain_word] += 1
                    auto_dehyphenised.append({'word': plain_word, 'case_type': case_type})
                else:
                    stats['failure_count'] += 1
                    stats['failure_candidates'][s] += 1
                    if s not in stats['failure_mapping']:
                        stats['failure_mapping'][s] = []
                    stats['failure_mapping'][s].append((file_name, page['page_nr']))
            
            page['dehyphenised_auto'] = auto_dehyphenised
            print(f"Processed {file_name} page {page['page_nr']}")

    return corpus_data, stats


def print_summary(stats: Dict[str, Any]):
    total_success = stats['exact_count'] + stats['lowercase_count']
    total_all = total_success + stats['failure_count']

    print("\n" + "=" * 70)
    print("DEHYPHENISATION REPORT")
    print("=" * 70)
    print(f"Total candidates processed:    {total_all}")
    print(f"Successfully dehyphenised:     {total_success}  ({total_success/total_all*100:.1f}%)" if total_all else f"Successfully dehyphenised:     {total_success}")
    print(f"  exact_case:                  {stats['exact_count']}  ({stats['exact_count']/total_all*100:.1f}%)" if total_all else f"  exact_case:                  {stats['exact_count']}")
    print(f"  lower_case:                  {stats['lowercase_count']}  ({stats['lowercase_count']/total_all*100:.1f}%)" if total_all else f"  lower_case:                  {stats['lowercase_count']}")
    print(f"Failed dehyphenisations:       {stats['failure_count']}  ({stats['failure_count']/total_all*100:.1f}%)" if total_all else f"Failed dehyphenisations:       {stats['failure_count']}")
    print("-" * 70)
    print(f"{'Category':<25} {'Unique':>10} {'Total':>15}")
    print("-" * 70)
    print(f"{'Found (exact_case)':<25} {len(stats['exact_words']):>10,} {stats['exact_count']:>15,}")
    print(f"{'Found (lower_case)':<25} {len(stats['lowercase_words']):>10,} {stats['lowercase_count']:>15,}")
    print(f"{'Not found':<25} {len(stats['failure_candidates']):>10,} {stats['failure_count']:>15,}")
    print("-" * 70)
    total_unique = len(stats['exact_words']) + len(stats['lowercase_words']) + len(stats['failure_candidates'])
    print(f"{'TOTAL':<25} {total_unique:>10,} {total_all:>15,}")
    print("=" * 70)

    MAX_SHOW = 40

    if stats['exact_words']:
        words = sorted(stats['exact_words'])
        print(f"\nEXACT CASE ({len(words)} unique):")
        for word in words[:MAX_SHOW]:
            print(f"  \"{word}\"")
        if len(words) > MAX_SHOW:
            print(f"  ... and {len(words) - MAX_SHOW} more")

    if stats['lowercase_words']:
        words = sorted(stats['lowercase_words'])
        print(f"\nLOWERCASE ({len(words)} unique):")
        for word in words[:MAX_SHOW]:
            print(f"  \"{word}\"")
        if len(words) > MAX_SHOW:
            print(f"  ... and {len(words) - MAX_SHOW} more")

    if stats['failure_candidates']:
        words = sorted(stats['failure_candidates'])
        print(f"\nFAILURES ({len(words)} unique):")
        for word in words[:MAX_SHOW]:
            print(f"  \"{word}\"")
        if len(words) > MAX_SHOW:
            print(f"  ... and {len(words) - MAX_SHOW} more")


def save_results(corpus_data: dict, stats: Dict[str, Any], unique_words: Set[str] = None):
    corpus_data['metadata'] = {
        'unique_words_count': len(unique_words) if unique_words else 0,
        'hyphenated_candidates_count': hyphenated_candidates_count(corpus_data),
    }

    with open('dehyphenised_corpus.json', 'w', encoding='utf-8') as f:
        json.dump(corpus_data, f, ensure_ascii=False, indent=2)
    print("\nSaved dehyphenised_corpus.json")

    failed_terms = []
    for orig, occurrences in stats['failure_mapping'].items():
        for file_name, page_nr in occurrences:
            failed_terms.append({
                'candidate': orig,
                'file_name': file_name,
                'page': page_nr
            })

    with open('dehyphenised_failed.json', 'w', encoding='utf-8') as f:
        json.dump({'terms': failed_terms}, f, ensure_ascii=False, indent=2)
    print("Saved dehyphenised_failed.json")


def main():
    print("Step 1: Loading corpus and building vocabulary...")
    corpus_data = load_corpus()
    unique_words = load_all_unique_words(corpus_data)
    unique_words_lower = {w.lower() for w in unique_words}
    print(f"Vocabulary size: {len(unique_words)} words")

    print("\nStep 2: Processing text and collecting statistics...")
    corpus_data, stats = process_and_collect(corpus_data, unique_words, unique_words_lower)

    print("\nStep 3: Reporting and exporting results...")
    print_summary(stats)
    save_results(corpus_data, stats, unique_words)

if __name__ == '__main__':
    main()
