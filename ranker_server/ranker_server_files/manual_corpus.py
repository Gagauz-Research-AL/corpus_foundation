import atexit
import io
import json
import logging
import os
import tempfile
import threading
import zipfile
from pathlib import Path

from tagger_files.utils import extract_words, strip_tags

from ranker_server_files.manual_corpus_sqlite import ManualCorpusRepository
from ranker_server_files.tag_candidates import AUTO_RANKER_TAG_TYPES, deromanise

logger = logging.getLogger(__name__)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)


IDENTITY_FIELDS = ("file_name", "relative_path", "page_nr", "sentence_index")

EXPORT_JSONL_NAME = "manual_tagged_corpus.jsonl"
EXPORT_HYPHENATED_NAME = "known_hyphenated_words.txt"
EXPORT_FALSE_ROMANIANISMS_NAME = "known_false_romanianisms.txt"
EXPORT_BUNDLE_NAME = "manual_corpus_export.zip"

_HYPHENATED_BANK_TAG_TYPES = frozenset({
    "hyphenised",
    "hyphenated-multi-variant",
    "hyphenised-reduplication",
    "hyphenised-auto-ranker",
    "proper-name",
    "proper-term",
    "proper-name-validated",
    "proper-term-validated",
})


class InvalidManualCorpusRecord(ValueError):
    """Raised when an incoming manual-corpus record lacks required coordinates."""


class UnmatchedApprovedSentence(InvalidManualCorpusRecord):
    """Raised when an approved correction has no matching import sentence."""


def _normalize_string_coordinate(source, field, allow_empty=False):
    value = source.get(field)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        requirement = "a string" if allow_empty else "a non-empty string"
        raise InvalidManualCorpusRecord(
            f"manual corpus source.{field} must be {requirement}"
        )
    return value.strip()


def _normalize_integer_coordinate(source, field):
    value = source.get(field)
    if value is None or isinstance(value, bool):
        raise InvalidManualCorpusRecord(
            f"manual corpus source.{field} must be an integer"
        )
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise InvalidManualCorpusRecord(
                f"manual corpus source.{field} must be an integer"
            )
        try:
            return str(int(text))
        except ValueError:
            pass
    raise InvalidManualCorpusRecord(
        f"manual corpus source.{field} must be an integer"
    )


def require_identity_key(source):
    """Return the stable identity tuple for an incoming record's source block."""
    if not isinstance(source, dict):
        raise InvalidManualCorpusRecord("manual corpus source must be an object")
    return (
        _normalize_string_coordinate(source, "file_name"),
        _normalize_string_coordinate(source, "relative_path", allow_empty=True),
        _normalize_integer_coordinate(source, "page_nr"),
        _normalize_integer_coordinate(source, "sentence_index"),
    )


def identity_key(value):
    """Return the identity tuple for a source block or record, or None if invalid."""
    source = value.get("source") if isinstance(value, dict) and "source" in value else value
    try:
        return require_identity_key(source)
    except InvalidManualCorpusRecord:
        return None


def is_approved_entry(entry):
    """Return True for a non-rejected record with corrected text."""
    if not isinstance(entry, dict) or entry.get("rejected"):
        return False
    corrected = entry.get("corrected")
    return isinstance(corrected, str) and bool(corrected)


def import_identity_keys(project):
    """Return the identity keys of the project's imported sentences."""
    cached = getattr(project, "_import_identities_cache", None)
    if cached is not None:
        return cached
    keys = set()
    for sentence in getattr(project, "_sentences", None) or []:
        key = identity_key(sentence)
        if key is not None:
            keys.add(key)
    project._import_identities_cache = keys
    return keys


def validate_approved_entries(project, entries=None):
    """Raise if an approved correction has no matching import identity."""
    import_keys = import_identity_keys(project)
    source_entries = entries if entries is not None else getattr(project, "tagged_data", [])
    for entry in source_entries:
        if not is_approved_entry(entry):
            continue
        key = identity_key(entry)
        if key is None or key not in import_keys:
            logger.error(
                "[%s] Unmatched approved sentence identity=%r original=%r",
                getattr(project, "name", "?"), key,
                entry.get("original") if isinstance(entry, dict) else None,
            )
            raise UnmatchedApprovedSentence(
                f"approved sentence has no matching import identity: {key!r}"
            )


def atomic_write_json(path, data):
    """Persist JSON via a same-directory temp file, fsync, and os.replace."""
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        _fsync_directory(directory)
    finally:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove temporary manual corpus file %s", temp_path)


def jsonl_line(entry):
    return json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"


def atomic_write_jsonl(path, entries):
    """Persist one compact JSON object per line, atomically."""
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(jsonl_line(entry))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        _fsync_directory(directory)
    finally:
        try:
            os.unlink(temp_path)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove temporary manual corpus file %s", temp_path)


def _fsync_directory(directory):
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def _normalized_tag_type(tag):
    if not isinstance(tag, dict):
        return ""
    tag_type = tag.get("type")
    return tag_type.strip().lower() if isinstance(tag_type, str) else ""


def _tag_target(corrected, tag):
    if not isinstance(corrected, str) or not isinstance(tag, dict):
        return None
    left_pos = tag.get("left_pos")
    right_pos = tag.get("right_pos")
    if (
        isinstance(left_pos, bool) or not isinstance(left_pos, int)
        or isinstance(right_pos, bool) or not isinstance(right_pos, int)
        or left_pos < 0 or right_pos <= left_pos
        or right_pos > len(corrected)
    ):
        return None
    target = corrected[left_pos:right_pos].strip()
    return target or None


def _bank_terms(terms):
    seen = set()
    unique = []
    for term in terms:
        if not isinstance(term, str):
            continue
        term = term.strip()
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(term)
    unique.sort(key=lambda term: (term.casefold(), term))
    return unique


def _bank_text(terms):
    unique = _bank_terms(terms)
    if not unique:
        return ""
    return "\n".join(unique) + "\n"


def build_known_hyphenated_words(entries):
    """Return approved corrected hyphenated spans as bank text."""
    terms = []
    for entry in entries:
        if not is_approved_entry(entry):
            continue
        tags = entry.get("tags")
        if not isinstance(tags, list):
            continue
        corrected = entry["corrected"]
        for tag in tags:
            if _normalized_tag_type(tag) not in _HYPHENATED_BANK_TAG_TYPES:
                continue
            target = _tag_target(corrected, tag)
            if target is not None and "-" in target:
                terms.append(target)
    return _bank_terms(terms)


def build_known_false_romanianisms(entries):
    """Return approved corrected Gagauz forms from confirmed romanism tags."""
    terms = []
    for entry in entries:
        if not is_approved_entry(entry):
            continue
        tags = entry.get("tags")
        if not isinstance(tags, list):
            continue
        corrected = entry["corrected"]
        for tag in tags:
            if _normalized_tag_type(tag) != "romanism":
                continue
            source_word = tag.get("source_word")
            if not isinstance(source_word, str) or not source_word.strip():
                continue
            target = _tag_target(corrected, tag)
            if target is None or target == source_word:
                continue
            terms.append(target)
    return _bank_terms(terms)


def _zip_member(name, payload):
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o600 << 16
    return info, payload


def build_export_bundle(jsonl_payload, entries):
    """Build the complete ZIP export bundle from JSONL payload and entries."""
    if isinstance(jsonl_payload, str):
        jsonl_payload = jsonl_payload.encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        members = (
            (EXPORT_JSONL_NAME, jsonl_payload),
            (
                EXPORT_HYPHENATED_NAME,
                _bank_text(build_known_hyphenated_words(entries)),
            ),
            (
                EXPORT_FALSE_ROMANIANISMS_NAME,
                _bank_text(build_known_false_romanianisms(entries)),
            ),
        )
        for name, payload in members:
            info, payload = _zip_member(name, payload)
            bundle.writestr(info, payload)
    return buffer.getvalue()


_EDITED_AUTO_MANUAL_TAG_TYPES = {
    "hyphenised-auto-ranker": ("hyphenised",),
    "dehyphenised-auto-ranker": ("hyphenised",),
    "deromanised-auto-ranker": ("romanism",),
}


def _normalize_reviewed_tags(corrected, tags):
    if not isinstance(tags, list):
        return tags

    normalized = []
    converted_keys = set()
    for tag in tags:
        if not isinstance(tag, dict):
            normalized.append(tag)
            continue
        copied = dict(tag)
        original = copied.pop("original", None)
        tag_type = copied.get("type")
        tag_type = tag_type.strip().lower() if isinstance(tag_type, str) else ""
        manual_types = _EDITED_AUTO_MANUAL_TAG_TYPES.get(tag_type)
        if manual_types and isinstance(original, str) and isinstance(corrected, str):
            left_pos = copied.get("left_pos")
            right_pos = copied.get("right_pos")
            valid_bounds = (
                not isinstance(left_pos, bool)
                and not isinstance(right_pos, bool)
                and isinstance(left_pos, int)
                and isinstance(right_pos, int)
                and 0 <= left_pos < right_pos <= len(corrected)
            )
            if valid_bounds and corrected[left_pos:right_pos] != original:
                for manual_type in manual_types:
                    key = (left_pos, right_pos, manual_type)
                    if key in converted_keys:
                        continue
                    converted_keys.add(key)
                    converted = dict(copied)
                    converted["type"] = manual_type
                    normalized.append(converted)
                continue
        normalized.append(copied)
    return normalized


def normalize_manual_entry_tags(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("tags"), list):
        return entry
    normalized = _normalize_reviewed_tags(entry.get("corrected"), entry["tags"])
    copied = dict(entry)
    copied["tags"] = normalized
    return copied


_APPROVED_FORM_TAG_TYPES = frozenset({
    "hyphenised",
    "hyphenated-multi-variant",
    "proper-name",
    "proper-term",
    "proper-name-validated",
    "proper-term-validated",
}) | AUTO_RANKER_TAG_TYPES
_CONDITIONAL_APPROVED_FORM_TYPES = frozenset({"proper-name", "proper-term"})


def _approved_form_pair(corrected, tag):
    if not isinstance(corrected, str) or not isinstance(tag, dict):
        return None
    tag_type = tag.get("type")
    tag_type = tag_type.strip().lower() if isinstance(tag_type, str) else ""
    if tag_type not in _APPROVED_FORM_TAG_TYPES:
        return None

    left_pos = tag.get("left_pos")
    right_pos = tag.get("right_pos")
    if (
        isinstance(left_pos, bool) or not isinstance(left_pos, int)
        or isinstance(right_pos, bool) or not isinstance(right_pos, int)
        or left_pos < 0 or right_pos <= left_pos
        or right_pos > len(corrected)
    ):
        return None

    target = corrected[left_pos:right_pos]
    if not target:
        return None
    if (
        tag_type in _CONDITIONAL_APPROVED_FORM_TYPES
        and "-" not in target
        and deromanise(target) == target
    ):
        return None

    source_word = tag.get("source_word")
    if not isinstance(source_word, str) or not source_word:
        source_word = target
    return source_word.lower(), target


def _approved_form_caches(entries):
    approved_forms = {}
    for entry in entries:
        if not is_approved_entry(entry):
            continue
        tags = entry.get("tags")
        if not isinstance(tags, list):
            continue
        for tag in tags:
            pair = _approved_form_pair(entry["corrected"], tag)
            if pair is None:
                continue
            source_word, target = pair
            approved_forms.setdefault(source_word, set()).add(target)
    return approved_forms


def rebuild_manual_caches(project):
    """Rebuild known words, approved forms, and ranker training texts."""
    known_words = set()
    tagged_texts = []
    for entry in project.tagged_data:
        if not is_approved_entry(entry):
            continue
        corrected = entry["corrected"]
        known_words.update(extract_words(corrected))
        tagged_texts.append(strip_tags(corrected))

    approved_forms = _approved_form_caches(project.tagged_data)

    if getattr(project, "known_words", None) is None:
        project.known_words = known_words
    else:
        project.known_words.clear()
        project.known_words.update(known_words)

    if getattr(project, "approved_forms", None) is None:
        project.approved_forms = approved_forms
    else:
        project.approved_forms.clear()
        project.approved_forms.update(approved_forms)
    project.ranker._tagged_texts = tagged_texts


def _default_timer_factory(interval_seconds, callback):
    timer = threading.Timer(interval_seconds, callback)
    timer.daemon = True
    return timer


class ManualCorpusPeriodicFlusher:
    """Fixed-interval flusher that only writes when changes are pending."""

    def __init__(self, flush, interval_seconds, timer_factory=None):
        self._flush = flush
        self.interval_seconds = interval_seconds
        self._timer_factory = timer_factory or _default_timer_factory
        self._lock = threading.Lock()
        self._timer = None
        self._closed = False
        self.hasPendingChanges = False

    def mark_pending(self):
        with self._lock:
            if self._closed:
                return
            self.hasPendingChanges = True
            if self._timer is None:
                self._schedule_locked()

    def mark_flushed(self):
        with self._lock:
            self.hasPendingChanges = False

    def _schedule_locked(self):
        self._timer = self._timer_factory(self.interval_seconds, self._tick)
        self._timer.start()

    def _tick(self):
        with self._lock:
            self._timer = None
            if self._closed:
                return
            pending = self.hasPendingChanges
        if pending:
            try:
                self._flush()
            except Exception:
                logger.exception("Buffered manual corpus flush failed; keeping changes pending")
        with self._lock:
            if not self._closed:
                self._schedule_locked()

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            timer = self._timer
            self._timer = None
            pending = self.hasPendingChanges
        if timer is not None:
            timer.cancel()
        if pending:
            self._flush()


class ManualCorpusStore:
    """Owns the in-memory manual-corpus records and their SQLite state."""

    def __init__(self, project, db_path, export_path, entries, buffered_mode=False,
                 flush_seconds=60, timer_factory=None):
        self.project = project
        self.db_path = Path(db_path)
        self.export_path = Path(export_path)
        self.path = self.export_path
        self.entries = entries
        self.buffered_mode = bool(buffered_mode)
        self._lock = threading.RLock()
        self._closed = False
        self._dirty = set()
        self._repository = ManualCorpusRepository(self.db_path)
        self._flusher = None
        if self.buffered_mode:
            self._flusher = ManualCorpusPeriodicFlusher(
                self._flush_pending, flush_seconds, timer_factory=timer_factory,
            )
            logger.warning(
                "[%s] Manual corpus buffered mode enabled; flushing every %ss",
                getattr(project, "name", "?"), flush_seconds,
            )

    def upsert(self, entry):
        entry = normalize_manual_entry_tags(entry)
        source = entry.get("source") if isinstance(entry, dict) else None
        key = require_identity_key(source)
        if is_approved_entry(entry) and key not in import_identity_keys(self.project):
            logger.error(
                "[%s] Unmatched approved sentence identity=%r original=%r",
                getattr(self.project, "name", "?"), key,
                entry.get("original"),
            )
            raise UnmatchedApprovedSentence(
                f"approved sentence has no matching import identity: {key!r}"
            )
        with self._lock:
            if self._closed:
                raise RuntimeError("manual corpus store is closed")
            if not self.buffered_mode:
                self._repository.upsert(entry)
            self._replace_entry(key, entry)
            rebuild_manual_caches(self.project)
            self.project.mark_dataset_changed()
            if self._flusher is not None:
                self._dirty.add(key)
                self._flusher.mark_pending()

    def _replace_entry(self, key, entry):
        new_entries = [
            existing for existing in self.entries
            if identity_key(existing) != key
        ]
        new_entries.append(entry)
        self.entries[:] = new_entries

    def _pending_entries(self):
        return [
            entry for entry in self.entries
            if identity_key(entry) in self._dirty
        ]

    def _flush_pending(self):
        with self._lock:
            if self._flusher is None or not self._flusher.hasPendingChanges:
                return
            self._repository.upsert_many(self._pending_entries())
            self._dirty.clear()
            self._flusher.mark_flushed()

    def flush(self):
        if self._flusher is not None:
            self._flush_pending()

    def export_with_entries(self):
        self.flush()
        with self._lock:
            if self._closed:
                raise RuntimeError("manual corpus store is closed")
            entries = self._repository.load_all()
            atomic_write_jsonl(self.export_path, entries)
            return os.fspath(self.export_path), entries

    def export_bundle_with_entries(self):
        path, entries = self.export_with_entries()
        with open(path, "rb") as handle:
            jsonl_payload = handle.read()
        return path, build_export_bundle(jsonl_payload, entries), entries

    def export_json(self):
        path, entries = self.export_with_entries()
        return path, len(entries)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            flusher = self._flusher
        try:
            if flusher is not None:
                flusher.close()
        finally:
            with self._lock:
                self._repository.close()


def register_atexit_flush(store):
    def close_store():
        try:
            store.close()
        except Exception:
            logger.exception("Could not flush manual corpus during shutdown")

    atexit.register(close_store)
