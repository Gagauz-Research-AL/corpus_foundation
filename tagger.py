import os
import json
import sys
import re

from tagger_files.sentence_ranker import SentenceRanker
from tagger_files.utils import extract_words

# ANSI Colors
COLORS = {
    "romanism": "\033[91m",
    "hyphenated": "\033[93m",
    "candidate": "\033[93m",
    "unknown": "\033[95m",
    "known-auto-match_exact_case": "\033[96m",
    "known-auto-match_lower_case": "\033[96m",
    "known-word-bank_exact_case": "\033[92m",
    "known-word-bank_lower_case": "\033[92m",
    "left": "\033[94m",
    "right": "\033[94m",
    "default": "\033[97m",
    "reset": "\033[0m",
}

def colorize_text(text):
    result = text
    for tag in re.findall(r"<([a-zA-Z0-9\-_]+)>", text):
        color = COLORS.get(tag, COLORS["default"])
        result = result.replace(f"<{tag}>", color)
        result = result.replace(f"</{tag}>", COLORS["reset"])
    return result

def load_json(path):
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def main():
    input_file = "initial_etl_raw_corpus/deromanised_corpus.json"
    output_file = "manual_tagged_corpus.json"

    ranker = SentenceRanker(input_file)#, limit_first_file=True)

    tagged_data = load_json(output_file) or []
    known_words = set()
    old_texts = []
    for entry in tagged_data:
        if entry.get("tagged"):
            known_words.update(extract_words(entry["tagged"]))
            old_texts.append(entry["tagged"])
    if old_texts:
        ranker.restore(old_texts)

    print("\nColor Legend:")
    parts = []
    for name, label in [
        ("romanism", "Romanism"),
        ("hyphenated", "Hyphenated/Candidate"),
        ("unknown", "Unknown"),
        ("known-auto-match_exact_case", "Auto-match"),
        ("known-word-bank_exact_case", "Word Bank"),
        ("left", "Left/Right"),
    ]:
        parts.append(f"{COLORS[name]}{label}{COLORS['reset']}")
    print(" | ".join(parts))
    print()

    total_processed = len(tagged_data)

    try:
        while True:
            item = ranker.get_next(known_words)
            if item is None:
                print("All sentences processed.")
                break

            print("─" * 42)
            print(f"file: {item['file']} | page: {item['page_number']} | "
                  f"sentence: {item['sentence_index']}/{item['page_total']} "
                  f"({item['page_process_percentage']}% done)")
            print(f"progress: {total_processed + 1}/{item['total_sentences']} ({((total_processed + 1) / item['total_sentences']) * 100:.1f}% total)")
            total_words = item['novelty'] + item['overlap']
            nov_pct = item['novelty'] / total_words * 100 if total_words > 0 else 0
            print(f"novelty: {item['novelty']} new · {item['overlap']} known words ({nov_pct:.0f}% novel)")
            
            if item.get("morph_new_roots") is not None:
                roots = item['morph_new_roots_list']
                morphs = item['morph_new_morphs_list']
                print(f"morph: {item['morph_new_roots']} new roots · {item['morph_new_morphs']} new morphs")
                if roots:
                    print(f"  roots: {', '.join(roots)}")
                if morphs:
                    print(f"  morphs: {', '.join(morphs)}")

            if item.get("perplexity") is not None:
                print(f"perplexity: {item['perplexity']} | rank: {item['rank_score']:.1f}%")
            elif item.get("morph_perp") is not None:
                print(f"morph perplexity: {item['morph_perp']} | morph rank: {item['morph_rank_score']:.1f}")
            else:
                print(f"rank: {item['rank_score']} words")
            print("─" * 42)


            print(colorize_text(item["text"]))

            while True:
                print("\n[A]ccept | [E]dit | [R]eject | [Q]uit: ", end="", flush=True)
                choice = sys.stdin.readline().strip().lower()

                if choice == "q":
                    print("Quitting...")
                    save_json(output_file, tagged_data)
                    print(f"Session complete. {total_processed} total sentences tagged.")
                    return
                elif choice == "a":
                    tagged_text = item["text"]
                    known_words.update(extract_words(tagged_text))
                elif choice == "e":
                    tagged_text = input("Enter replacement text: ").strip()
                    if tagged_text:
                        known_words.update(extract_words(tagged_text))
                elif choice == "r":
                    tagged_text = None
                else:
                    print("Invalid choice. Use A, E, R, or Q.")
                    continue
                
                if tagged_text:
                    ranker.add_tagged(tagged_text)

                tagged_data.append({
                    "index": item["index"],
                    "before": item["text"],
                    "tagged": tagged_text,
                    "rejected": tagged_text is None,
                    "author": "user",
                })
                total_processed += 1
                save_json(output_file, tagged_data)
                break

    except KeyboardInterrupt:
        print("\nInterrupted by user. Saving and quitting...")
        save_json(output_file, tagged_data)

    save_json(output_file, tagged_data)
    print(f"\nSession complete. {total_processed} total sentences tagged.")

if __name__ == "__main__":
    main()
