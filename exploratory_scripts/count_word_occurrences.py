#!/usr/bin/env python3
import json
import re
import string
from collections import Counter


# Blacklist of punctuation characters to strip from start/end of words only
PUNCTUATION = string.punctuation + "«»—–…"

# Regex to match words that are entirely numbers (with optional .,- separators)
NUMBER_WORD_PATTERN = re.compile(r'^\d+(?:[.,-]\d+)*$')

def clean_word(word: str) -> str:
    """Strip leading/trailing punctuation, return empty string if fully stripped."""
    return word.strip(PUNCTUATION)


def main():
    print("Loading dehyphenised corpus...")
    with open('dehyphenised_corpus.json', 'r', encoding='utf-8') as f:
        corpus = json.load(f)
    
    # Count all words (case-insensitive)
    word_counts = Counter()
    
    for file_entry in corpus.get('files', []):
        for page in file_entry.get('pages', []):
            # Count words from text field
            text = page.get('text', '')
            words = re.findall(r'\S+', text)
            processed_words = []
            for w in words:
                if w.startswith('<candidate>'):
                    # Leave candidate XML tags unmodified
                    processed = w.lower()
                    if processed:
                        processed_words.append(processed)
                else:
                    cleaned = clean_word(w)
                    if cleaned and not NUMBER_WORD_PATTERN.fullmatch(cleaned):
                        processed_words.append(cleaned.lower())
            word_counts.update(processed_words)
            
            # Count words from dehyphenised_auto (if present)
            dehyphenised = page.get('dehyphenised_auto', [])
            for entry in dehyphenised:
                if 'word' in entry:
                    w = entry['word'].lower()
                    if not NUMBER_WORD_PATTERN.fullmatch(w):
                        word_counts.update([w])
    
    # Sort by count (descending), then alphabetically (ascending)
    sorted_words = sorted(word_counts.items(), key=lambda x: (-x[1], x[0]))
    
    # Write to output file
    output_path = 'occurences.txt'
    with open(output_path, 'w', encoding='utf-8') as f:
        for word, count in sorted_words:
            f.write(f"{word} | {count}\n")
    
    print(f"Total unique words (case-insensitive): {len(sorted_words):,}")
    print(f"Total word occurrences: {sum(word_counts.values()):,}")
    print(f"Results saved to {output_path}")
    print(f"\nTop 10 most frequent words:")
    for word, count in sorted_words[:10]:
        print(f"  {word}: {count:,}")


if __name__ == '__main__':
    main()
