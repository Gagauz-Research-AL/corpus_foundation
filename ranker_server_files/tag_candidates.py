import json
import logging
import os
import sqlite3
from datetime import datetime, timezone

from ranker_server_files.dispatch_tx import SourceIdentity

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
    "deromanised-auto-ranker", "dehyphenised-auto-ranker",
})
_DEROMANISED_AUTO = "deromanised-auto-ranker"
_DEHYPHENISED_AUTO = "dehyphenised-auto-ranker"


class MalformedTagError(ValueError):
    pass


def deromanise(word):
    return word.translate(_ROMANIAN_TO_GAGAUZ_TABLE)


def dehyphenate(word):
    return word.replace("-", "")


def kinds_key(kinds):
    return json.dumps(
        sorted(set(kinds)), ensure_ascii=False, separators=(",", ":"),
    )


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


def learnable_transitions(text, tags):
    records = {}
    for group in group_action_tags(tags):
        source_words = {
            tag.get("source_word")
            for tag in group["tags"]
            if isinstance(tag.get("source_word"), str)
            and tag.get("source_word")
        }
        if len(source_words) != 1:
            continue
        source_word = next(iter(source_words))
        target_word = text[group["left_pos"]:group["right_pos"]]
        if not target_word or source_word == target_word:
            continue
        kinds = tuple(sorted(group["kinds"]))
        records[(kinds_key(kinds), source_word)] = {
            "kinds": kinds,
            "source_word": source_word,
            "target_word": target_word,
        }
    return list(records.values())


def auto_tag_types_for_kinds(kinds):
    kinds = set(kinds)
    auto_types = []
    if "romanism" in kinds:
        auto_types.append(_DEROMANISED_AUTO)
    if kinds & {"hyphenised", "hyphenated-multi-variant"}:
        auto_types.append(_DEHYPHENISED_AUTO)
    return auto_types


def auto_rejection_events(text, tags, bank=None):
    events = []
    for group in _group_auto_tags(tags):
        source_words = {
            tag.get("source_word")
            for tag in group["tags"]
            if isinstance(tag.get("source_word"), str)
            and tag.get("source_word")
        }
        if len(source_words) != 1:
            continue
        source_word = next(iter(source_words))
        if text[group["left_pos"]:group["right_pos"]] != source_word:
            continue

        auto_types = {_tag_type(tag) for tag in group["tags"]}
        kind_sets = _auto_kind_sets(auto_types)
        target_word = None
        kinds = None
        if bank is not None:
            for kind_set in kind_sets:
                rows = bank.lookup(kind_set, source_word)
                if rows:
                    target_word = rows[0]["target_word"]
                    kinds = sorted(kind_set)
                    break
        if target_word is None:
            for tag in group["tags"]:
                original = tag.get("original")
                if (
                    isinstance(original, str)
                    and original
                    and original != source_word
                ):
                    target_word = original
                    break
        if kinds is None and kind_sets:
            kinds = sorted(set().union(*kind_sets))
        events.append({
            "left_pos": group["left_pos"],
            "right_pos": group["right_pos"],
            "kinds": kinds or [],
            "source_word": source_word,
            "target_word": target_word or "",
        })
    return events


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


def _group_auto_tags(tags):
    groups = {}
    for tag in tags:
        if _tag_type(tag) not in AUTO_RANKER_TAG_TYPES:
            continue
        span = _tag_span(tag)
        if span is None:
            continue
        if span not in groups:
            groups[span] = {
                "left_pos": span[0],
                "right_pos": span[1],
                "tags": [],
            }
        groups[span]["tags"].append(tag)
    return [
        groups[key]
        for key in sorted(groups, key=lambda span: (span[0], span[1]))
    ]


def _auto_kind_sets(auto_types):
    auto_types = set(auto_types)
    has_deromanised = _DEROMANISED_AUTO in auto_types
    has_dehyphenised = _DEHYPHENISED_AUTO in auto_types
    if has_deromanised and has_dehyphenised:
        return [
            frozenset({"romanism", "hyphenised"}),
            frozenset({"romanism", "hyphenated-multi-variant"}),
        ]
    if has_deromanised:
        return [frozenset({"romanism"})]
    if has_dehyphenised:
        return [
            frozenset({"hyphenised"}),
            frozenset({"hyphenated-multi-variant"}),
        ]
    return []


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


class TagTransitionBank:
    def __init__(self, path, busy_timeout_ms=5000):
        self.path = os.fspath(path)
        self.busy_timeout_ms = int(busy_timeout_ms)

    def initialize(self):
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS transitions (
                    file_name TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    page_nr INTEGER NOT NULL,
                    sentence_index INTEGER NOT NULL,
                    kinds TEXT NOT NULL,
                    source_word TEXT NOT NULL,
                    target_word TEXT NOT NULL,
                    author TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (
                        file_name, relative_path, page_nr, sentence_index,
                        kinds, source_word
                    )
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS transitions_lookup
                ON transitions (kinds, source_word)
                """
            )

    def replace_for_identity(self, identity, records, author, timestamp=None):
        identity_key = _identity_tuple(identity)
        timestamp = timestamp or _utc_now()
        rows = {}
        for record in records:
            kinds = tuple(sorted(set(record["kinds"])))
            source_word = record["source_word"]
            target_word = record["target_word"]
            if not source_word or not target_word or source_word == target_word:
                continue
            rows[(kinds_key(kinds), source_word)] = (
                *identity_key,
                kinds_key(kinds),
                source_word,
                target_word,
                str(author or ""),
                timestamp,
                timestamp,
            )

        with self._connect() as connection:
            connection.execute(
                """
                DELETE FROM transitions
                WHERE file_name = ? AND relative_path = ?
                  AND page_nr = ? AND sentence_index = ?
                """,
                identity_key,
            )
            if rows:
                connection.executemany(
                    """
                    INSERT INTO transitions (
                        file_name, relative_path, page_nr, sentence_index,
                        kinds, source_word, target_word, author,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    list(rows.values()),
                )

    def delete_for_identity(self, identity):
        identity_key = _identity_tuple(identity)
        with self._connect() as connection:
            connection.execute(
                """
                DELETE FROM transitions
                WHERE file_name = ? AND relative_path = ?
                  AND page_nr = ? AND sentence_index = ?
                """,
                identity_key,
            )

    def lookup(self, kinds, source_word):
        if not isinstance(source_word, str) or not source_word:
            return []
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT target_word, COUNT(*) AS approval_count,
                       MAX(updated_at) AS latest
                FROM transitions
                WHERE kinds = ? AND source_word = ?
                GROUP BY target_word
                ORDER BY approval_count DESC, latest DESC, target_word ASC
                """,
                (kinds_key(kinds), source_word),
            ).fetchall()
        return [
            {
                "target_word": row["target_word"],
                "approval_count": row["approval_count"],
                "latest": row["latest"],
            }
            for row in rows
        ]

    def _connect(self):
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        connection = sqlite3.connect(
            self.path, timeout=self.busy_timeout_ms / 1000.0,
        )
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection


def _identity_tuple(value):
    if isinstance(value, SourceIdentity):
        return value.as_tuple()
    return SourceIdentity.from_value(value).as_tuple()


def _utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
