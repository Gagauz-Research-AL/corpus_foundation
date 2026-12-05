import json
import re
import argparse

from tagger_files.sentence_splitter import _split_sentences

_TAG_RE = re.compile(r'<([a-zA-Z0-9\-_]+)>|</([a-zA-Z0-9\-_]+)>')

_TAG_STYLES = {
    'candidate': 'background:#fff3cd',
    'left': 'color:#0390fc;font-weight:bold',
    'right': 'color:#0390fc;font-weight:bold',
    'romanism': 'color:#dc3545;font-weight:bold',
    'hyphenated': 'background:#fff3cd',
    'unknown': 'color:#6f42c1;font-weight:bold',
    'known-auto-match_exact_case': 'color:#17a2b8',
    'known-auto-match_lower_case': 'color:#17a2b8',
    'known-word-bank_exact_case': 'color:#28a745',
    'known-word-bank_lower_case': 'color:#28a745',
}


def _tags_to_html(text: str) -> str:
    def replacer(m):
        if m.group(1):
            style = _TAG_STYLES.get(m.group(1), '')
            return f'<span style="{style}">' if style else '<span>'
        return '</span>'
    return _TAG_RE.sub(replacer, text)


def load_corpus(path: str) -> dict:
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def main():
    parser = argparse.ArgumentParser(description='Export corpus to Label Studio import format')
    parser.add_argument('--input', default='deromanised_corpus.json', help='Input corpus JSON file')
    parser.add_argument('--output', default='labelstudio_import.json', help='Output Label Studio tasks JSON file')
    args = parser.parse_args()

    print(f"Loading corpus from {args.input}...")
    corpus = load_corpus(args.input)

    tasks = []
    for file_entry in corpus.get('files', []):
        file_name = file_entry['file_name']
        pages = file_entry.get('pages', [])
        for page in pages:
            page_nr = page['page_nr']
            text = page.get('text', '')
            sentences = _split_sentences(text)
            total = len(sentences)
            for i, sent in enumerate(sentences):
                tasks.append({
                    'data': {
                        'original': _tags_to_html(sent),
                        'raw_text': sent,
                        'file_name': file_name,
                        'page_nr': page_nr,
                        'sentence_index': i + 1,
                        'total_sentences': total,
                        'file_line': f'{file_name} | page {page_nr + 1}',
                        'page_line': f'sentence {i + 1}/{total} ({((i + 1) / total) * 100:.0f}%)',
                    }
                })

    with open(args.output, 'w', encoding='utf-8') as f:
        json.dump(tasks, f, ensure_ascii=False, indent=2)

    total_files = len(corpus.get('files', []))
    print(f"Exported {len(tasks)} sentences ({total_files} files) to {args.output}")


if __name__ == '__main__':
    main()
