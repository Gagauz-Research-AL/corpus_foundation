import os
import sqlite3
import threading

from ranker_server_files.dispatch_tx import (
    ACTIVE_STATUSES,
    FAIL,
    IN_PROGRESS,
    SUCCESS,
    VALID_STATUSES,
    DispatchTransaction,
    SourceIdentity,
    utc_now_iso,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS dispatch_transactions (
    tx_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    status     TEXT NOT NULL
               CHECK (status IN ('in_progress', 'fail', 'success')),
    error      TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dispatch_transaction_items (
    file_name      TEXT NOT NULL,
    relative_path  TEXT NOT NULL,
    page_nr        INTEGER NOT NULL,
    sentence_index INTEGER NOT NULL,
    tx_id          INTEGER NOT NULL,
    PRIMARY KEY (
        file_name, relative_path, page_nr, sentence_index
    ),
    FOREIGN KEY (tx_id)
        REFERENCES dispatch_transactions(tx_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_dispatch_transaction_items_tx_id
ON dispatch_transaction_items(tx_id);

CREATE INDEX IF NOT EXISTS idx_dispatch_transactions_status
ON dispatch_transactions(status);
"""


class SQLiteDispatchTransactionRepository:
    def __init__(self, path, timeout=5.0):
        self.path = os.fspath(path)
        if self.path != ":memory:":
            directory = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(directory, exist_ok=True)
        self._lock = threading.RLock()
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
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("PRAGMA synchronous = NORMAL")
            self._connection.execute("PRAGMA busy_timeout = 5000")
            self._connection.execute("PRAGMA wal_autocheckpoint = 1000")
            self._connection.executescript(SCHEMA)

    def create_transaction(self, items, status=IN_PROGRESS):
        if status not in VALID_STATUSES:
            raise ValueError(f"unknown dispatch status: {status!r}")
        identities = [SourceIdentity.from_value(item) for item in items]
        if not identities:
            raise ValueError("dispatch transaction requires at least one item")
        now = utc_now_iso()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = self._connection.execute(
                    """
                    INSERT INTO dispatch_transactions
                        (status, error, created_at, updated_at)
                    VALUES (?, NULL, ?, ?)
                    """,
                    (status, now, now),
                )
                tx_id = int(cursor.lastrowid)
                self._connection.executemany(
                    """
                    INSERT INTO dispatch_transaction_items
                        (file_name, relative_path, page_nr, sentence_index, tx_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (*identity.as_tuple(), tx_id)
                        for identity in identities
                    ],
                )
                self._connection.execute("COMMIT")
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
            return DispatchTransaction(
                tx_id=tx_id,
                status=status,
                error=None,
                created_at=now,
                updated_at=now,
                items=tuple(identities),
            )

    def get_transaction(self, tx_id):
        with self._lock:
            row = self._connection.execute(
                """
                SELECT tx_id, status, error, created_at, updated_at
                FROM dispatch_transactions
                WHERE tx_id = ?
                """,
                (int(tx_id),),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_transaction(row)

    def _row_to_transaction(self, row, include_items=True):
        items = self.items_for(row["tx_id"]) if include_items else ()
        return DispatchTransaction(
            tx_id=row["tx_id"],
            status=row["status"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            items=tuple(items),
        )

    def claim_fail(self, tx_id):
        with self._lock:
            cursor = self._connection.execute(
                """
                UPDATE dispatch_transactions
                SET status = ?, updated_at = ?
                WHERE tx_id = ? AND status = ?
                """,
                (IN_PROGRESS, utc_now_iso(), int(tx_id), FAIL),
            )
            return cursor.rowcount == 1

    def mark_success(self, tx_id):
        with self._lock:
            cursor = self._connection.execute(
                """
                UPDATE dispatch_transactions
                SET status = ?, error = NULL, updated_at = ?
                WHERE tx_id = ? AND status IN (?, ?)
                """,
                (SUCCESS, utc_now_iso(), int(tx_id), IN_PROGRESS, FAIL),
            )
            return cursor.rowcount == 1

    def mark_fail(self, tx_id, error):
        with self._lock:
            cursor = self._connection.execute(
                """
                UPDATE dispatch_transactions
                SET status = ?, error = ?, updated_at = ?
                WHERE tx_id = ? AND status IN (?, ?)
                """,
                (
                    FAIL, str(error) if error is not None else "",
                    utc_now_iso(), int(tx_id), IN_PROGRESS, FAIL,
                ),
            )
            return cursor.rowcount == 1

    def load_by_status(self, *statuses):
        if len(statuses) == 1 and not isinstance(statuses[0], str):
            statuses = tuple(statuses[0])
        statuses = tuple(statuses)
        for status in statuses:
            if status not in VALID_STATUSES:
                raise ValueError(f"unknown dispatch status: {status!r}")
        if not statuses:
            return []
        placeholders = ", ".join("?" for _ in statuses)
        with self._lock:
            rows = self._connection.execute(
                f"""
                SELECT tx_id, status, error, created_at, updated_at
                FROM dispatch_transactions
                WHERE status IN ({placeholders})
                ORDER BY tx_id
                """,
                statuses,
            ).fetchall()
            return [self._row_to_transaction(row) for row in rows]

    def load_active(self):
        return self.load_by_status(*ACTIVE_STATUSES)

    def load_successful(self):
        return self.load_by_status(SUCCESS)

    def all_item_identities(self):
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT file_name, relative_path, page_nr, sentence_index
                FROM dispatch_transaction_items
                """
            ).fetchall()
        return {
            SourceIdentity(
                file_name=row["file_name"],
                relative_path=row["relative_path"],
                page_nr=row["page_nr"],
                sentence_index=row["sentence_index"],
            )
            for row in rows
        }

    def items_for(self, tx_id):
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT file_name, relative_path, page_nr, sentence_index
                FROM dispatch_transaction_items
                WHERE tx_id = ?
                ORDER BY rowid
                """,
                (int(tx_id),),
            ).fetchall()
        return [
            SourceIdentity(
                file_name=row["file_name"],
                relative_path=row["relative_path"],
                page_nr=row["page_nr"],
                sentence_index=row["sentence_index"],
            )
            for row in rows
        ]

    def close(self):
        with self._lock:
            self._connection.close()

    create = create_transaction
    get = get_transaction
    success = mark_success
    fail = mark_fail
    claimed_identities = all_item_identities


SQLiteDispatchRepository = SQLiteDispatchTransactionRepository
SQLiteDispatchTxRepository = SQLiteDispatchTransactionRepository
SQLiteDispatchTxStore = SQLiteDispatchTransactionRepository
SQLiteDispatchTransactionStore = SQLiteDispatchTransactionRepository
SqliteDispatchTransactionRepository = SQLiteDispatchTransactionRepository
DispatchTxRepository = SQLiteDispatchTransactionRepository
