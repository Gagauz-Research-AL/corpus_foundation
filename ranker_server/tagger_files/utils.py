import re
import string

TAG_RE = re.compile(r'<[^>]+>')
PUNCTUATION = set(string.punctuation)

MORFESSOR_NUMBER_PLACEHOLDER = "数"
SPM_NUMBER_PLACEHOLDER = "<|number|>"
TOKENIZATION_VERSION = "2"
TOKENIZATION_VERSION_FILE = "tokenization_version.txt"
ATOMIC_LM_TOKENS = frozenset({
    MORFESSOR_NUMBER_PLACEHOLDER,
    SPM_NUMBER_PLACEHOLDER,
})

_NUMERIC_LITERAL_RE = re.compile(r"\d+(?:[.,:/]\d+)*(?:-\d+(?:[.,:/]\d+)*)*")
_CODE_LIKE_RE = re.compile(r"[./\\][^\W\d_]", re.UNICODE)


def strip_tags(text):
    return TAG_RE.sub('', text)


def _split_outer_punctuation(token):
    start = 0
    end = len(token)
    while start < end and token[start] in PUNCTUATION:
        start += 1
    while end > start and token[end - 1] in PUNCTUATION:
        end -= 1
    return token[:start], token[start:end], token[end:]


def _looks_like_url_or_code(token):
    if _CODE_LIKE_RE.search(token):
        return True
    return token.endswith("/") and any(ch.isalpha() for ch in token)


def _is_numeric_core(core):
    if not any(ch.isdigit() for ch in core):
        return False
    if core[0].isalpha():
        return False
    return not _looks_like_url_or_code(core)


def is_numeric_token(token):
    if not token or _looks_like_url_or_code(token):
        return False
    _, core, _ = _split_outer_punctuation(token)
    return bool(core) and _is_numeric_core(core)


def replace_numeric_token(token, placeholder):
    if not is_numeric_token(token):
        return token
    prefix, core, suffix = _split_outer_punctuation(token)
    return prefix + _NUMERIC_LITERAL_RE.sub(placeholder, core) + suffix


def normalize_numbers_for_lm(text, placeholder):
    return " ".join(
        replace_numeric_token(token, placeholder)
        for token in text.split()
    )


def strip_outer_punctuation(token):
    _, core, _ = _split_outer_punctuation(token)
    return core


def normalize_lm_text(text, placeholder):
    tokens = []
    for raw_token in text.split():
        token = strip_outer_punctuation(raw_token)
        if not token:
            continue
        tokens.append(replace_numeric_token(token, placeholder))
    return " ".join(tokens)


def extract_words(text):
    kept = [
        token for token in text.split()
        if not any(placeholder in token for placeholder in ATOMIC_LM_TOKENS)
    ]
    clean = strip_tags(" ".join(kept)).lower()
    words = clean.split()
    result = set()
    for raw_word in words:
        if is_numeric_token(raw_word):
            continue
        w = raw_word.strip(''.join(PUNCTUATION))
        if w and not w.isdigit():
            result.add(w)
    return result
