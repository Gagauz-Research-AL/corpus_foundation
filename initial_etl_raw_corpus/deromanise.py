import json
import re
import argparse
from typing import Set, Dict, List, Tuple
from copy import deepcopy


ROMANIAN_TO_GAGAUZ = {
    'ș': 'ş',
    'ț': 'ţ',
    'Ș': 'Ş',
    'Ț': 'Ţ'
}


def load_corpus(corpus_path: str) -> dict:
    """Load corpus JSON file."""
    with open(corpus_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def extract_all_words(corpus_data: dict) -> Set[str]:
    """Extract all unique words from corpus text fields, excluding XML-tagged candidates and romanisms."""
    words = set()
    for file_entry in corpus_data.get('files', []):
        for page in file_entry.get('pages', []):
            text = page.get('text', '')
            page_words = re.findall(r'\S+', text)
            for word in page_words:
                if not word.startswith('<candidate>') and not word.startswith('<romanism>'):
                    words.add(word.lower())
    return words


def contains_romanian_diacritics(word: str) -> bool:
    """Check if word contains Romanian diacritics (șțȘȚ)."""
    return any(c in word for c in ROMANIAN_TO_GAGAUZ)


def deromanise_word(word: str) -> str:
    """Apply Romanian to Gagauz diacritic substitution."""
    result = word
    for ro, gag in ROMANIAN_TO_GAGAUZ.items():
        result = result.replace(ro, gag)
    return result


def process_corpus(corpus_data: dict, word_set: Set[str]) -> Tuple[int, int, int, List[Dict], List[Dict], dict]:
    """Process corpus, replacing Romanian diacritics with Gagauz equivalents where valid."""
    corpus = deepcopy(corpus_data)
    found_count = 0
    not_found_count = 0
    romansim_count = 0
    found_list = []
    not_found_list = []

    for file_entry in corpus.get('files', []):
        file_name = file_entry['file_name']
        for page in file_entry.get('pages', []):
            page_nr = page['page_nr']
            text = page.get('text', '')

            # Split preserving whitespace
            tokens = re.findall(r'\S+|\s+', text)
            new_tokens = []

            for token in tokens:
                if token.strip() and not token.startswith('<candidate>') and not token.startswith('<romanism>') and contains_romanian_diacritics(token):
                    corrected = deromanise_word(token)

                    # Track statistics and save conditionally
                    if corrected.lower() in word_set:
                        # PASSES verification → save corrected
                        new_tokens.append(corrected)
                        found_count += 1
                        found_list.append({
                            'original': token,
                            'corrected': corrected,
                            'file_name': file_name,
                            'page_nr': page_nr
                        })

                        # Update dehyphenised_auto if present
                        if 'dehyphenised_auto' in page:
                            for entry in page['dehyphenised_auto']:
                                if entry.get('word') == token:
                                    entry['word'] = corrected
                    else:
                        # FAILS verification → wrap in <romanism> tag
                        new_tokens.append(f"<romanism>{token}</romanism>")
                        not_found_count += 1
                        romansim_count += 1
                        not_found_list.append({
                            'original': token,
                            'corrected': corrected,
                            'file_name': file_name,
                            'page_nr': page_nr
                        })
                else:
                    new_tokens.append(token)

            page['text'] = ''.join(new_tokens)

    return found_count, not_found_count, romansim_count, found_list, not_found_list, corpus


def print_statistics(found: int, not_found: int, romansim_count: int, found_list: List[Dict], not_found_list: List[Dict]) -> None:
    """Print deromanisation results to console."""
    total = found + not_found
    print("=" * 80)
    print("DEROMANISATION RESULTS")
    print("=" * 80)
    print(f"Found (corrected): {found}")
    print(f"Not found (tagged as <romanism>): {not_found}")
    print(f"Total checked: {total}")
    print(f"<romanism> tags created: {romansim_count}")
    print("=" * 80)

    if found_list:
        print("\nFound examples (up to 10):")
        for item in found_list[:10]:
            print(f"  - '{item['original']}' -> '{item['corrected']}' (file: {item['file_name']}, page: {item['page_nr']})")

    if not_found_list:
        print("\nNot found examples (up to 10):")
        for item in not_found_list[:10]:
            print(f"  - '{item['original']}' -> '{item['corrected']}' (file: {item['file_name']}, page: {item['page_nr']})")


def main():
    parser = argparse.ArgumentParser(description='Deromanise Romanian diacritics in Gagauz corpus')
    parser.add_argument('--input', default='dehyphenised_corpus.json', help='Input corpus JSON file')
    parser.add_argument('--output', default='deromanised_corpus.json', help='Output corpus JSON file')
    args = parser.parse_args()

    print(f"Loading corpus from {args.input}...")
    corpus = load_corpus(args.input)

    print("Extracting all words for verification...")
    word_set = extract_all_words(corpus)

    print("Processing corpus...")
    found, not_found, romansim_count, found_list, not_found_list, processed = process_corpus(corpus, word_set)

    print(f"Saving deromanised corpus to {args.output}...")
    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(processed, f, indent=2, ensure_ascii=False)

    print_statistics(found, not_found, romansim_count, found_list, not_found_list)


if __name__ == '__main__':
    main()
