#!/usr/bin/env python3
import json
import re
from typing import Set, List, Dict, Any


def load_corpus_words(corpus_path: str) -> Set[str]:
    """Extract all unique words from the corpus JSON."""
    words = set()
    
    with open(corpus_path, 'r', encoding='utf-8') as f:
        corpus = json.load(f)
    
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            page_words = re.findall(r'\S+', text)
            words.update(page_words)
    
    return words


def load_hyphenated_candidates(candidates_path: str) -> List[Dict[str, Any]]:
    """Load hyphenated candidates from JSON."""
    with open(candidates_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    terms = data.get('terms', [])
    
    if not terms:
        print("No terms were loaded from hyphenated candidates file.")
    
    return terms


def match_candidates(
    corpus_words: Set[str],
    candidates: List[Dict[str, Any]]
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Match hyphenated candidates against corpus words.
    
    Phase 1: Case-sensitive match
    Phase 2: Lowercase match
    
    Returns: (found_candidates, not_found_candidates)
    """
    corpus_words_lower = {w.lower() for w in corpus_words}
    
    found = []
    not_found = []
    
    for candidate in candidates:
        left = candidate['left']
        right = candidate['right']
        combined = left + right
        
        match_info = {
            'left': left,
            'right': right,
            'combined': combined,
            'file_name': candidate.get('file_name', ''),
            'page': candidate.get('page', 0)
        }
        
        if combined in corpus_words:
            match_info['match_type'] = 'exact_case'
            found.append(match_info)
        elif combined.lower() in corpus_words_lower:
            match_info['match_type'] = 'lowercase'
            found.append(match_info)
        else:
            not_found.append(match_info)
    
    return found, not_found


def print_results(
    found: List[Dict[str, Any]],
    not_found: List[Dict[str, Any]],
    corpus_words: Set[str]
) -> None:
    """Print matching results to console."""
    
    exact_case = [c for c in found if c['match_type'] == 'exact_case']
    lowercase = [c for c in found if c['match_type'] == 'lowercase']
    
    unique_exact = {c['combined']: c for c in exact_case}
    unique_lowercase = {c['combined']: c for c in lowercase}
    unique_not_found = {c['combined']: c for c in not_found}
    
    print("=" * 80)
    print("DEHYPHENATION RESULTS")
    print("=" * 80)
    print(f"Corpus words: {len(corpus_words):,}")
    print(f"Total candidates: {len(found) + len(not_found):,}")
    print("=" * 80)
    print(f"{'Category':<25} {'Unique':>10} {'Total':>15}")
    print("-" * 80)
    print(f"{'Found (exact case)':<25} {len(unique_exact):>10,} {len(exact_case):>15,}")
    print(f"{'Found (lowercase)':<25} {len(unique_lowercase):>10,} {len(lowercase):>15,}")
    print(f"{'Not found':<25} {len(unique_not_found):>10,} {len(not_found):>15,}")
    print("-" * 80)
    total_unique = len(unique_exact) + len(unique_lowercase) + len(unique_not_found)
    total_all = len(exact_case) + len(lowercase) + len(not_found)
    print(f"{'TOTAL':<25} {total_unique:>10,} {total_all:>15,}")
    print("=" * 80)
    
    if unique_exact:
        print(f"\n✓ EXACT CASE MATCHES ({len(unique_exact):,} unique, {len(exact_case):,} total)")
        print("-" * 80)
        sorted_exact = sorted(unique_exact.keys())
        for combined in sorted_exact[:50]:
            c = unique_exact[combined]
            print(f"    {combined:40} ← {c['left']!r} + {c['right']!r}")
        if len(sorted_exact) > 50:
            print(f"    ... and {len(sorted_exact) - 50:,} more")
    
    if unique_lowercase:
        print(f"\n✓ LOWERCASE MATCHES ({len(unique_lowercase):,} unique, {len(lowercase):,} total)")
        print("-" * 80)
        sorted_lower = sorted(unique_lowercase.keys())
        for combined in sorted_lower[:50]:
            c = unique_lowercase[combined]
            print(f"    {combined:40} ← {c['left']!r} + {c['right']!r}")
        if len(sorted_lower) > 50:
            print(f"    ... and {len(sorted_lower) - 50:,} more")
    
    if unique_not_found:
        print(f"\n✗ NOT FOUND ({len(unique_not_found):,} unique, {len(not_found):,} total)")
        print("-" * 80)
        sorted_not_found = sorted(unique_not_found.keys())
        for combined in sorted_not_found[:50]:
            c = unique_not_found[combined]
            print(f"    {combined:40} ← {c['left']!r} + {c['right']!r}")
        if len(sorted_not_found) > 50:
            print(f"    ... and {len(sorted_not_found) - 50:,} more")
    
    print("\n" + "=" * 80)


def main():
    corpus_path = 'raw_corpus.json'
    candidates_path = 'hyphenated_candidates.json'
    
    print("Loading corpus words...")
    corpus_words = load_corpus_words(corpus_path)
    
    print("Loading hyphenated candidates...")
    candidates = load_hyphenated_candidates(candidates_path)
    
    print("Matching candidates...")
    found, not_found = match_candidates(corpus_words, candidates)
    
    print_results(found, not_found, corpus_words)


if __name__ == '__main__':
    main()
