import re

_SENTENCE_SPLIT_RE = re.compile(r"(?<!(?<![A-ZÄÜÖÇŢŞ])[A-ZÄÜÖÇŢŞ]\.)(?<=\.|!|\?|;)\s*(?=[\"']{0,1}[A-ZÄÜÖÇŢŞ][^.!?]{4})")


def _split_sentences(text):
    parts = _SENTENCE_SPLIT_RE.split(text)
    return [p.strip() for p in parts if p.strip()]
