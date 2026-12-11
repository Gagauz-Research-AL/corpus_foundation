import json
import os
import sqlite3
import threading

from ranker_server_files.dispatch_tx import utc_now_iso


SCHEMA = """
CREATE TABLE IF NOT EXISTS manual_corpus (
    file_name       TEXT NOT NULL,
    relative_path   TEXT NOT NULL,
    page_nr         INTEGER NOT NULL,
    sentence_index  INTEGER NOT NULL,
    original        TEXT NOT NULL,
    corrected       TEXT,
    rejected        INTEGER NOT NULL CHECK (rejected IN (0, 1)),
    author_id       TEXT NOT NULL,
    author_username TEXT NOT NULL,
    total_sentences INTEGER,
    tags            TEXT CHECK (tags IS NULL OR json_valid(tags)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (file_name, relative_path, page_nr, sentence_index)
);
"""


def _optional_int(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _identity_from_entry(entry):
    source = entry.get("source") if isinstance(entry, dict) else None
    if not isinstance(source, dict):
        raise ValueError("manual corpus source must be an object")
    return (
        str(source.get("file_name", "")).strip(),
        str(source.get("relative_path", "")).strip(),
        int(source.get("page_nr")),
        int(source.get("sentence_index")),
    )


def _author_fields(entry):
    author = entry.get("author") if isinstance(entry, dict) else None
    if not isinstance(author, dict):
        raise ValueError("manual corpus author must be an object")
    author_id = str(author.get("author_id") or "").strip()
    author_username = str(author.get("author_username") or "").strip()
    if not author_id or not author_username:
        raise ValueError(
            "manual corpus author requires author_id and author_username"
        )
    return author_id, author_username


def _row_to_entry(row):
    entry = {
        "original": row["original"],
        "corrected": row["corrected"],
        "rejected": bool(row["rejected"]),
        "author": {
            "author_id": row["author_id"],
            "author_username": row["author_username"],
        },
        "source": {
            "file_name": row["file_name"],
            "relative_path": row["relative_path"],
            "page_nr": row["page_nr"],
            "sentence_index": row["sentence_index"],
            "total_sentences": row["total_sentences"],
        },
    }
    if row["tags"] is not None:
        entry["tags"] = json.loads(row["tags"])
    return entry


class ManualCorpusRepository:
    """SQLite-backed manual corpus with replace-on-upsert semantics."""

    def __init__(self, path, timeout=5.0):
        self.path = os.fspath(path)
        if self.path != ":memory:":
            directory = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(directory, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._connection = sqlite3.connect(
            self.path,
            timeout=timeout,
            check_same_thread=False,
            isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        self.initialize()

    def initialize(self):
        with self._lock:
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = NORMAL")
            self._connection.execute("PRAGMA busy_timeout = 5000")
            self._connection.execute("PRAGMA wal_autocheckpoint = 1000")
            self._connection.executescript(SCHEMA)

    def load_all(self):
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT file_name, relative_path, page_nr, sentence_index,
                       original, corrected, rejected, author_id, author_username,
                       total_sentences, tags, created_at, updated_at
                FROM manual_corpus
                ORDER BY rowid
                """
            ).fetchall()
            return [_row_to_entry(row) for row in rows]

    def count(self):
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM manual_corpus"
            ).fetchone()
            return int(row["count"])

    def upsert(self, entry, now=None):
        self.upsert_many([entry], now=now)

    def upsert_many(self, entries, now=None):
        entries = list(entries)
        if not entries:
            return 0
        timestamp = now or utc_now_iso()
        prepared = []
        for entry in entries:
            key = _identity_from_entry(entry)
            source = entry.get("source") or {}
            tags = (
                json.dumps(entry["tags"], ensure_ascii=False)
                if "tags" in entry else None
            )
            author_id, author_username = _author_fields(entry)
            prepared.append((
                key,
                entry.get("original") or "",
                entry.get("corrected"),
                1 if entry.get("rejected") else 0,
                author_id,
                author_username,
                _optional_int(source.get("total_sentences")),
                tags,
            ))

        with self._lock:
            if self._closed:
                raise RuntimeError("manual corpus repository is closed")
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                for (
                    key, original, corrected, rejected,
                    author_id, author_username, total, tags,
                ) in prepared:
                    row = self._connection.execute(
                        """
                        SELECT created_at
                        FROM manual_corpus
                        WHERE file_name = ? AND relative_path = ?
                          AND page_nr = ? AND sentence_index = ?
                        """,
                        key,
                    ).fetchone()
                    created_at = row["created_at"] if row is not None else timestamp
                    self._connection.execute(
                        """
                        DELETE FROM manual_corpus
                        WHERE file_name = ? AND relative_path = ?
                          AND page_nr = ? AND sentence_index = ?
                        """,
                        key,
                    )
                    self._connection.execute(
                        """
                        INSERT INTO manual_corpus
                            (file_name, relative_path, page_nr, sentence_index,
                             original, corrected, rejected, author_id,
                             author_username, total_sentences, tags,
                             created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            *key, original, corrected, rejected,
                            author_id, author_username, total, tags,
                            created_at, timestamp,
                        ),
                    )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
            return len(prepared)

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._connection.close()
