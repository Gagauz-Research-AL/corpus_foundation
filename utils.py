"""
Shared utilities for corpus foundation pipeline.
"""
import re


def _read_file_lines(file_path: str):
    with open(file_path, 'r', encoding='utf-8') as f:
        return [line.strip() for line in f if line.strip()]


def _compile_patterns(lines) -> list:
    compiled = []
    for line in lines:
        if not line:
            continue
        compiled.append(re.compile(line))
    return compiled


def load_patterns_file(file_path: str) -> list:
    if not file_path:
        return []
    lines = _read_file_lines(file_path)
    return _compile_patterns(lines)


def load_chars_whitelist(file_path) -> set:
    if not file_path:
        return set()
    lines = _read_file_lines(file_path)
    return set(''.join(lines))


def load_all_configs() -> dict:
    return {
        'allowed_patterns': load_patterns_file('allowed_patterns.txt'),
        'not_allowed_patterns': load_patterns_file('not_allowed_patterns.txt'),
        'transformations': _read_file_lines('transformations.txt'),
        'allowed_chars': load_chars_whitelist('allowed_chars.txt')
    }


def load_optional_patterns_file(file_path='known_hyphenated_word_patterns.txt') -> list:
    try:
        return load_patterns_file(file_path)
    except FileNotFoundError:
        print(f'warning: {file_path} not found')
        return []
