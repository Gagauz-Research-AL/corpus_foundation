import logging

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


ROMANIAN_TO_GAGAUZ = {
    "ș": "ş",
    "ț": "ţ",
    "Ș": "Ş",
    "Ț": "Ţ",
}

_ROMANIAN_TO_GAGAUZ_TABLE = str.maketrans(ROMANIAN_TO_GAGAUZ)
_COLLISION_HYPHEN_TYPES = frozenset({"hyphenised", "hyphenated-multi-variant"})
_MULTI_TRANSFORM_TAG_TYPES = frozenset({"proper-name", "proper-term"})
ACTION_TAG_TYPES = frozenset({
    "romanism", "hyphenised", "hyphenated-multi-variant",
})
AUTO_RANKER_TAG_TYPES = frozenset({
    "deromanised-auto-ranker",
    "dehyphenised-auto-ranker",
    "hyphenised-auto-ranker",
})
_DEROMANISED_AUTO = "deromanised-auto-ranker"
_DEHYPHENISED_AUTO = "dehyphenised-auto-ranker"
_HYPHENISED_AUTO = "hyphenised-auto-ranker"


class MalformedTagError(ValueError):
    pass


def deromanise(word):
    return word.translate(_ROMANIAN_TO_GAGAUZ_TABLE)


def dehyphenate(word):
    return word.replace("-", "")


def add_source_words(text, tags):
    prepared = []
    for tag in tags:
        copied = _copy_tag(tag)
        source_word = tag.get("source_word")
        if not isinstance(source_word, str) or not source_word:
            source_word = text[tag["left_pos"]:tag["right_pos"]]
        copied["source_word"] = source_word
        prepared.append(copied)
    return prepared


def group_action_tags(tags):
    groups = {}
    for tag in tags:
        tag_type = _tag_type(tag)
        if tag_type not in ACTION_TAG_TYPES:
            continue
        span = _tag_span(tag)
        if span is None:
            continue
        key = span
        if key not in groups:
            groups[key] = {
                "left_pos": span[0],
                "right_pos": span[1],
                "kinds": set(),
                "tags": [],
            }
        groups[key]["kinds"].add(tag_type)
        groups[key]["tags"].append(tag)
    return [
        groups[key]
        for key in sorted(groups, key=lambda span: (span[0], span[1]))
    ]


def auto_tag_types_for_kinds(kinds, target_word=None):
    kinds = set(kinds)
    auto_types = []
    if "romanism" in kinds:
        auto_types.append(_DEROMANISED_AUTO)
    if kinds & {"hyphenised", "hyphenated-multi-variant"}:
        if isinstance(target_word, str) and "-" in target_word:
            auto_types.append(_HYPHENISED_AUTO)
        else:
            auto_types.append(_DEHYPHENISED_AUTO)
    return auto_types


def validate_task_data(data, text, context=None):
    if "underlines" in data:
        _raise_malformed("data.underlines is not supported", context)
    tags = data.get("tags")
    if tags is None:
        tags = []
    return validate_tags(text, tags, context)


def validate_tags(text, tags, context=None):
    if not isinstance(text, str):
        _raise_malformed("sentence text must be a string", context)
    if not isinstance(tags, list):
        _raise_malformed(
            f"tags must be a list, got {type(tags).__name__}", context,
        )

    for index, tag in enumerate(tags):
        tag_context = dict(context or {})
        tag_context["tag_index"] = index
        if not isinstance(tag, dict):
            _raise_malformed(
                f"tag must be an object, got {type(tag).__name__}",
                tag_context,
                tag,
            )

        tag_type = tag.get("type")
        if not isinstance(tag_type, str) or not tag_type:
            _raise_malformed("type must be a non-empty string", tag_context, tag)

        left_pos = tag.get("left_pos")
        right_pos = tag.get("right_pos")
        if isinstance(left_pos, bool) or not isinstance(left_pos, int):
            _raise_malformed("left_pos must be an integer", tag_context, tag)
        if isinstance(right_pos, bool) or not isinstance(right_pos, int):
            _raise_malformed("right_pos must be an integer", tag_context, tag)
        if left_pos < 0:
            _raise_malformed("left_pos must not be negative", tag_context, tag)
        if left_pos >= right_pos:
            _raise_malformed(
                "left_pos must be smaller than right_pos", tag_context, tag,
            )
        if right_pos > len(text):
            _raise_malformed(
                "right_pos must not exceed sentence text length",
                tag_context,
                tag,
            )

        if "candidates" in tag:
            candidates = tag["candidates"]
            if not isinstance(candidates, list):
                _raise_malformed(
                    "candidates must be a list", tag_context, tag,
                )
            for candidate in candidates:
                if not isinstance(candidate, str):
                    _raise_malformed(
                        "candidates must contain only strings",
                        tag_context,
                        tag,
                    )

    return tags


def enrich_tags(text, tags, context=None):
    validate_tags(text, tags, context)

    enriched = [_copy_tag(tag) for tag in tags]
    by_span = {}
    for tag in enriched:
        key = (tag["left_pos"], tag["right_pos"])
        by_span.setdefault(key, []).append(tag)

    for tag in enriched:
        span = text[tag["left_pos"]:tag["right_pos"]]
        if tag["type"] == "romanism":
            _append_candidate(tag, deromanise(span), span)
        elif tag["type"] in _COLLISION_HYPHEN_TYPES:
            _append_candidate(tag, dehyphenate(span), span)
        elif tag["type"] in _MULTI_TRANSFORM_TAG_TYPES:
            deromanised = deromanise(span)
            dehyphenated = dehyphenate(span)
            _append_candidate(tag, deromanised, span)
            _append_candidate(tag, dehyphenated, span)
            _append_candidate(tag, dehyphenate(deromanised), span)

    for (left_pos, right_pos), span_tags in by_span.items():
        romanism_tags = [tag for tag in span_tags if tag["type"] == "romanism"]
        hyphen_tags = [
            tag for tag in span_tags if tag["type"] in _COLLISION_HYPHEN_TYPES
        ]
        if not romanism_tags or not hyphen_tags:
            continue

        span = text[left_pos:right_pos]
        combined = dehyphenate(deromanise(span))
        for tag in romanism_tags + hyphen_tags:
            _append_candidate(tag, combined, span)

    return enriched


def _tag_type(tag):
    value = tag.get("type") if isinstance(tag, dict) else None
    return value.strip().lower() if isinstance(value, str) else ""


def _tag_span(tag):
    if not isinstance(tag, dict):
        return None
    left_pos = tag.get("left_pos")
    right_pos = tag.get("right_pos")
    if isinstance(left_pos, bool) or not isinstance(left_pos, int):
        return None
    if isinstance(right_pos, bool) or not isinstance(right_pos, int):
        return None
    if left_pos < 0 or right_pos <= left_pos:
        return None
    return left_pos, right_pos


def _copy_tag(tag):
    copied = dict(tag)
    if "candidates" in tag:
        copied["candidates"] = list(tag["candidates"])
    return copied


def _append_candidate(tag, candidate, span_text):
    if not candidate or candidate == span_text:
        return
    candidates = tag.setdefault("candidates", [])
    if candidate not in candidates:
        candidates.append(candidate)


def _raise_malformed(message, context, tag=None):
    details = _format_context(context)
    if tag is not None:
        details = f"{details} tag={tag!r}"
    logger.error("Malformed canonical tag: %s (%s)", message, details)
    raise MalformedTagError(f"{message}; {details}")


def _format_context(context):
    if not context:
        return "context=unknown"
    parts = []
    for key in (
        "project",
        "task_index",
        "file_name",
        "relative_path",
        "page_nr",
        "sentence_index",
        "tag_index",
    ):
        if key in context:
            parts.append(f"{key}={context[key]!r}")
    return " ".join(parts) if parts else "context=unknown"
