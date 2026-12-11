import os
import sqlite3
from contextlib import contextmanager

from ranker_server_files.dispatch_tx import SourceIdentity, utc_now_iso


SCHEMA = """
CREATE TABLE IF NOT EXISTS validated_proper_names (
    file_name       TEXT NOT NULL,
    relative_path   TEXT NOT NULL,
    page_nr         INTEGER NOT NULL,
    sentence_index  INTEGER NOT NULL,
    name            TEXT NOT NULL,
    author_id       TEXT NOT NULL,
    author_username TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (file_name, relative_path, page_nr, sentence_index, name)
);

CREATE INDEX IF NOT EXISTS validated_proper_names_name
ON validated_proper_names (name);
"""


def _author_fields(author):
    if not isinstance(author, dict):
        raise ValueError("validated proper name author must be an object")
    author_id = str(author.get("author_id") or "").strip()
    author_username = str(author.get("author_username") or "").strip()
    if not author_id or not author_username:
        raise ValueError(
            "validated proper name author requires author_id and author_username"
        )
    return author_id, author_username


class ValidatedProperNameBank:
    """Exact-case validated proper names stored per sentence identity."""

    def __init__(self, path, busy_timeout_ms=5000):
        self.path = os.fspath(path)
        self.busy_timeout_ms = int(busy_timeout_ms)

    def initialize(self):
        with self._connection() as connection:
            connection.executescript(SCHEMA)

    def load_names(self):
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT name FROM validated_proper_names"
            ).fetchall()
        return {row["name"] for row in rows}

    def names_for_identity(self, identity):
        identity_key = _identity_tuple(identity)
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT name
                FROM validated_proper_names
                WHERE file_name = ? AND relative_path = ?
                  AND page_nr = ? AND sentence_index = ?
                ORDER BY name
                """,
                identity_key,
            ).fetchall()
        return [row["name"] for row in rows]

    def replace_for_identity(self, identity, names, author, timestamp=None):
        identity_key = _identity_tuple(identity)
        author_id, author_username = _author_fields(author)
        timestamp = timestamp or utc_now_iso()
        unique_names = []
        seen = set()
        for name in names:
            if not isinstance(name, str) or not name or name in seen:
                continue
            seen.add(name)
            unique_names.append(name)

        with self._connection() as connection:
            existing = {
                row["name"]: row["created_at"]
                for row in connection.execute(
                    """
                    SELECT name, created_at
                    FROM validated_proper_names
                    WHERE file_name = ? AND relative_path = ?
                      AND page_nr = ? AND sentence_index = ?
                    """,
                    identity_key,
                ).fetchall()
            }
            connection.execute(
                """
                DELETE FROM validated_proper_names
                WHERE file_name = ? AND relative_path = ?
                  AND page_nr = ? AND sentence_index = ?
                """,
                identity_key,
            )
            if unique_names:
                connection.executemany(
                    """
                    INSERT INTO validated_proper_names (
                        file_name, relative_path, page_nr, sentence_index,
                        name, author_id, author_username, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            *identity_key,
                            name,
                            author_id,
                            author_username,
                            existing.get(name, timestamp),
                            timestamp,
                        )
                        for name in unique_names
                    ],
                )
        return len(unique_names)

    def delete_for_identity(self, identity):
        identity_key = _identity_tuple(identity)
        with self._connection() as connection:
            cursor = connection.execute(
                """
                DELETE FROM validated_proper_names
                WHERE file_name = ? AND relative_path = ?
                  AND page_nr = ? AND sentence_index = ?
                """,
                identity_key,
            )
            return cursor.rowcount

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _connect(self):
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        connection = sqlite3.connect(
            self.path, timeout=self.busy_timeout_ms / 1000.0,
        )
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection


ProperNameBank = ValidatedProperNameBank


def _identity_tuple(value):
    if isinstance(value, SourceIdentity):
        return value.as_tuple()
    return SourceIdentity.from_value(value).as_tuple()
