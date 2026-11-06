import re
import string

TAG_RE = re.compile(r'<[^>]+>')
PUNCTUATION = set(string.punctuation)


def strip_tags(text):
    return TAG_RE.sub('', text)


def extract_words(text):
    clean = strip_tags(text).lower()
    words = clean.split()
    result = set()
    for w in words:
        w = w.strip(''.join(PUNCTUATION))
        if w and not w.isdigit():
            result.add(w)
    return result