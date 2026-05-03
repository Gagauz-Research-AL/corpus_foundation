#!/usr/bin/env python3
import json
import re
import string
from typing import Set, List, Dict, Any


# Blacklist of punctuation characters to strip from start/end of words only
PUNCTUATION = string.punctuation + "«»—–…"

def clean_word(word: str) -> str:
    """Strip leading/trailing punctuation, return empty string if fully stripped."""
    return word.strip(PUNCTUATION)


def load_corpus_words(corpus_path: str) -> Set[str]:
    """Extract all unique words from the corpus JSON, excluding XML-tagged candidates."""
    words = set()
    
    with open(corpus_path, 'r', encoding='utf-8') as f:
        corpus = json.load(f)
    
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            page_words = re.findall(r'\S+', text)
            for word in page_words:
                if not word.startswith('<candidate>'):
                    cleaned = clean_word(word)
                    if cleaned:
                        words.add(cleaned)
    
    return words


def extract_candidates_from_corpus(corpus_data) -> List[Dict[str, Any]]:
    """Extract XML-tagged hyphenated candidates from corpus text."""
    candidates = []
    pattern = re.compile(r'<candidate><left>([^<]+)</left><right>([^<]+)</right></candidate>')
    
    for file_entry in corpus_data.get('files', []):
        file_name = file_entry['file_name']
        for page in file_entry.get('pages', []):
            page_nr = page['page_nr']
            text = page.get('text', '')
            words = re.findall(r'\S+', text)
            
            for word in words:
                if word.startswith('<') and word.endswith('>'):
                    match = pattern.fullmatch(word)
                    if match:
                        left, right = match.groups()
                        candidates.append({
                            'left': left,
                            'right': right,
                            'file_name': file_name,
                            'page': page_nr,
                            'tag': word  # store full XML tag string for later replacement
                        })
                    else:
                        print(f"ERROR: Malformed XML candidate '{word}' in {file_name}, page {page_nr}")
    
    return candidates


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
            'page': candidate.get('page', 0),
            'tag': candidate.get('tag', '')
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


def build_candidate_corpus(candidates: List[Dict[str, Any]]) -> Dict[str, int]:
    """Build {combined_word: count} dict from all extracted candidates."""
    corpus = {}
    for c in candidates:
        combined = c['left'] + c['right']
        corpus[combined] = corpus.get(combined, 0) + 1
    return corpus


def load_known_hyphenated_patterns(txt_path='known_hyphenated_word_patterns.txt'):
    """Load known hyphenated word patterns from .txt file (one regex per line)."""
    patterns = []
    try:
        with open(txt_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    patterns.append(re.compile(line))
    except FileNotFoundError:
        pass
    return patterns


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


def save_dehyphenised_corpus(corpus_data, found_candidates, confirmed_replacements=None, output_path='dehyphenised_corpus.json'):
    """Build and save dehyphenised_corpus.json with dehyphenised_auto per page and replaced tags."""
    # Group found candidates by (file_name, page)
    grouped = {}
    for cand in found_candidates:
        key = (cand['file_name'], cand['page'])
        if key not in grouped:
            grouped[key] = []
        grouped[key].append({
            'word': cand['combined'],
            'case_type': cand['match_type']
        })
    
    # Iterate over corpus files and pages to add dehyphenised_auto and replace tags
    for file_entry in corpus_data.get('files', []):
        file_name = file_entry['file_name']
        for page in file_entry.get('pages', []):
            page_nr = page['page_nr']
            key = (file_name, page_nr)
            
            # Add dehyphenised_auto field
            if key in grouped:
                page['dehyphenised_auto'] = grouped[key]
            
            # Replace XML tags with confirmed words
            if confirmed_replacements:
                text = page.get('text', '')
                for (rep_file, rep_page, tag, replacement) in confirmed_replacements:
                    if rep_file == file_name and rep_page == page_nr:
                        text = text.replace(tag, replacement)
                page['text'] = text
    
    # Save to output path
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(corpus_data, f, ensure_ascii=False, indent=2)
    print(f"Saved dehyphenised corpus to {output_path}")


def save_failed_dehyphenised(not_found_candidates, output_path='failed_dehyphenised.json'):
    """Save not found candidates to failed_dehyphenised.json."""
    terms = []
    for cand in not_found_candidates:
        terms.append({
            'left': cand['left'],
            'right': cand['right'],
            'file_name': cand['file_name'],
            'page': cand['page']
        })
    output = {'terms': terms}
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Saved failed dehyphenised candidates to {output_path}")


def main():
    corpus_path = 'raw_corpus.json'
    
    print("Loading corpus...")
    with open(corpus_path, 'r', encoding='utf-8') as f:
        corpus_data = json.load(f)
    
    print("Loading corpus words...")
    corpus_words = load_corpus_words(corpus_path)
    
    print("Loading known hyphenated word patterns...")
    known_patterns = load_known_hyphenated_patterns()
    
    print("Extracting hyphenated candidates from corpus...")
    candidates = extract_candidates_from_corpus(corpus_data)
    
    print("Matching candidates...")
    found, not_found = match_candidates(corpus_words, candidates)
    
    # Build candidate corpus for cross-candidate matching
    candidate_corpus = build_candidate_corpus(candidates)
    
    # Track confirmed replacements: list of (file_name, page, tag, replacement)
    confirmed_replacements = []
    
    # Add found candidates (exact/lowercase matches) to confirmed replacements
    for cand in found:
        combined = cand['combined']
        tag = cand['tag']
        replacement = combined  # no hyphen
        confirmed_replacements.append((cand['file_name'], cand['page'], tag, replacement))
    
    # Check not_found candidates against other hyphenated candidates
    print("\n" + "=" * 80)
    print("CROSS-CANDIDATE MATCHES (not in main corpus, but found in other candidates)")
    print("=" * 80)
    
    cross_matches = []  # list of (cand, adjusted)
    known_hyphenated_matches = []  # list of (cand, adjusted)
    
    for cand in not_found:
        combined = cand['left'] + cand['right']
        combined_with_hyphen = f"{cand['left']}-{cand['right']}"
        adjusted = candidate_corpus.get(combined, 0) - 1
        if adjusted > 1:
            # Check if matches known patterns (try both with and without hyphen)
            is_known = False
            for pattern in known_patterns:
                if pattern.fullmatch(combined) or pattern.fullmatch(combined_with_hyphen):
                    is_known = True
                    break
            if is_known:
                known_hyphenated_matches.append((cand, adjusted))
            else:
                cross_matches.append((cand, adjusted))
    
    # Process regular cross-matches (group by unique combined word)
    if cross_matches:
        # Group by combined word with total count
        grouped = {}
        for cand, adjusted in cross_matches:
            combined = cand['left'] + cand['right']
            if combined not in grouped:
                grouped[combined] = {'cand': cand, 'total': 0}
            grouped[combined]['total'] += 1
        
        sorted_combined = sorted(grouped.items(), key=lambda x: (-candidate_corpus.get(x[0], 0), x[0]))
        
        print("\nREGULAR CROSS-CANDIDATE MATCHES:")
        for combined, info in sorted_combined:
            cand = info['cand']
            total_occurrences = candidate_corpus.get(combined, 0)
            print(f"    {combined:40} ← {cand['left']!r} + {cand['right']!r}  (total occurrences: {total_occurrences}, pages: {info['total']})")
            # Add to confirmed replacements
            confirmed_replacements.append((cand['file_name'], cand['page'], cand['tag'], combined))
        print(f"\n    Total: {len(grouped)} unique words with regular cross-candidate matches")
    
    # Process known hyphenated matches
    if known_hyphenated_matches:
        known_hyphenated_matches.sort(key=lambda x: (-candidate_corpus.get(x[0]['left'] + x[0]['right'], 0), x[0]['left'] + x[0]['right']))
        print("\nKNOWN HYPHENATED WORDS (matched cross-candidate, confirmed by patterns):")
        for cand, adjusted in known_hyphenated_matches:
            combined = cand['left'] + cand['right']
            replacement = f"{cand['left']}-{cand['right']}"  # preserve hyphen
            print(f"    {replacement:40} ← {cand['left']!r} + {cand['right']!r}  (adjusted count: {adjusted})")
            # Add to confirmed replacements with hyphen
            confirmed_replacements.append((cand['file_name'], cand['page'], cand['tag'], replacement))
        print(f"\n    Total: {len(known_hyphenated_matches)} known hyphenated words")
    
    if not cross_matches and not known_hyphenated_matches:
        print("    No cross-candidate matches found.")
    print("=" * 80)
    
    print_results(found, not_found, corpus_words)
    
    print("Saving dehyphenised corpus...")
    save_dehyphenised_corpus(corpus_data, found, confirmed_replacements)
    
    print("Saving failed dehyphenised candidates...")
    # Exclude known hyphenated matches from failed dehyphenised
    known_combined = {cand['left'] + cand['right'] for cand, _ in known_hyphenated_matches}
    filtered_not_found = [c for c in not_found if c['left'] + c['right'] not in known_combined]
    save_failed_dehyphenised(filtered_not_found)


if __name__ == '__main__':
    main()
