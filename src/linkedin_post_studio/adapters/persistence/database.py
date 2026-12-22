import sqlite3
import threading
from types import TracebackType
from typing import Any, Self

from linkedin_post_studio.config import PersistenceSettings

_SQLITE_TIMEOUT_SEC = 10.0
_SQLITE_BUSY_TIMEOUT_MS = 10_000

_TRIGGERS_SQL = """
                -- 3. Synchronization Triggers
                --- FTS5 Search Index
                CREATE TRIGGER IF NOT EXISTS update_posts_fts_after_insert_on_posts AFTER INSERT ON posts
                BEGIN
                INSERT INTO posts_fts (rowid, body, hashtags)
                VALUES (NEW.rowid,
                        NEW.sanitized_body,
                        (SELECT group_concat(value, ' ') FROM json_each(NEW.doc, '$.hashtags')));
                END;

                CREATE TRIGGER IF NOT EXISTS update_posts_fts_after_delete_on_posts AFTER
                DELETE
                ON posts
                BEGIN
                INSERT INTO posts_fts (posts_fts, rowid, body, hashtags)
                VALUES ('delete',
                        OLD.rowid,
                        OLD.sanitized_body,
                        (SELECT group_concat(value, ' ') FROM json_each(OLD.doc, '$.hashtags')));
                END;

                CREATE TRIGGER IF NOT EXISTS update_posts_fts_after_update_on_posts AFTER
                UPDATE ON posts
                BEGIN
                INSERT INTO posts_fts (posts_fts, rowid, body, hashtags)
                VALUES ('delete',
                        OLD.rowid,
                        OLD.sanitized_body,
                        (SELECT group_concat(value, ' ') FROM json_each(OLD.doc, '$.hashtags')));
                INSERT INTO posts_fts (rowid, body, hashtags)
                VALUES (NEW.rowid,
                        NEW.sanitized_body,
                        (SELECT group_concat(value, ' ') FROM json_each(NEW.doc, '$.hashtags')));
                END;

                --- HASHTAG Index
                CREATE TRIGGER IF NOT EXISTS update_post_hashtags_after_insert_on_posts AFTER INSERT ON posts
                BEGIN
                INSERT
                OR IGNORE INTO post_hashtags (post_id, hashtag)
                SELECT NEW.id, LOWER(LTRIM(TRIM(value), '#'))
                FROM json_each(NEW.doc, '$.hashtags')
                WHERE LOWER(TRIM(LTRIM(TRIM(value), '#'))) != '';
                END;

                CREATE TRIGGER IF NOT EXISTS update_post_hashtags_after_delete_on_posts AFTER
                DELETE
                ON posts
                BEGIN
                DELETE
                FROM post_hashtags
                WHERE post_id = OLD.id;
                END;

                CREATE TRIGGER IF NOT EXISTS update_post_hashtags_after_update_on_posts AFTER
                UPDATE ON posts
                BEGIN
                DELETE
                FROM post_hashtags
                WHERE post_id = OLD.id;
                INSERT
                OR IGNORE INTO post_hashtags (post_id, hashtag)
                SELECT NEW.id, LOWER(LTRIM(TRIM(value), '#'))
                FROM json_each(NEW.doc, '$.hashtags')
                WHERE LOWER(TRIM(LTRIM(TRIM(value), '#'))) != '';
                END; \
                """

_FTS_TABLE_SQL = """
    -- 2. Derived FTS5 Search Index
    CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
        body,
        hashtags,
        content='',
        content_rowid='rowid'
    );
"""

_SCHEMA_SQL = (
    """
    -- 1. Primary Source of Truth
    CREATE TABLE IF NOT EXISTS posts (
        id TEXT PRIMARY KEY,
        doc TEXT NOT NULL,
        sanitized_body TEXT NOT NULL DEFAULT ''
    );
    """
    + _FTS_TABLE_SQL
    + _TRIGGERS_SQL
    + """
    -- 4. Normalized Hashtag Index
    CREATE TABLE IF NOT EXISTS post_hashtags (
        post_id TEXT NOT NULL,
        hashtag TEXT NOT NULL,
        PRIMARY KEY (post_id, hashtag),
        FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_hashtag_post ON post_hashtags (hashtag, post_id);

    -- 5. Post Embedding Vectors for Semantic Search Index
    CREATE TABLE IF NOT EXISTS post_embeddings (
        post_id TEXT PRIMARY KEY,
        model_name TEXT NOT NULL,
        dimensions INT NOT NULL,
        vector BLOB NOT NULL,
        created_at TIMESTAMP NOT NULL,
        updated_at TIMESTAMP NOT NULL,
        FOREIGN KEY (post_id) REFERENCES posts (id)
    );
"""
)


class _LockedCursor:
    """Thin proxy ensuring cursor fetches serialize under the connection's RLock."""

    def __init__(self, cursor: sqlite3.Cursor, lock: threading.RLock) -> None:
        self._cursor = cursor
        self._lock = lock

    def fetchone(self) -> Any:
        with self._lock:
            return self._cursor.fetchone()

    def fetchall(self) -> list[Any]:
        with self._lock:
            return self._cursor.fetchall()

    def fetchmany(self, size: int | None = None) -> list[Any]:
        with self._lock:
            return (
                self._cursor.fetchmany()
                if size is None
                else self._cursor.fetchmany(size)
            )

    def close(self) -> None:
        with self._lock:
            self._cursor.close()

    def __iter__(self) -> Any:
        return iter(self.fetchall())

    def __getattr__(self, name: str) -> Any:
        return getattr(self._cursor, name)


class ThreadSafeSqliteConnection(sqlite3.Connection):
    """sqlite3.Connection subclass serialized with an RLock for multi-threaded GUI workers."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.RLock()

    def execute(self, sql: str, parameters: Any = (), /) -> Any:
        with self._lock:
            return _LockedCursor(super().execute(sql, parameters), self._lock)

    def executemany(self, sql: str, seq_of_parameters: Any, /) -> Any:
        with self._lock:
            return _LockedCursor(
                super().executemany(sql, seq_of_parameters), self._lock
            )

    def executescript(self, sql_script: str, /) -> Any:
        with self._lock:
            return _LockedCursor(super().executescript(sql_script), self._lock)

    def commit(self) -> None:
        with self._lock:
            super().commit()

    def rollback(self) -> None:
        with self._lock:
            super().rollback()

    def close(self) -> None:
        with self._lock:
            super().close()

    def __enter__(self) -> Self:
        self._lock.acquire()
        try:
            super().__enter__()
        except BaseException:
            self._lock.release()
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> Any:
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            self._lock.release()


def create_sqlite_connection(settings: PersistenceSettings) -> sqlite3.Connection:
    conn = sqlite3.connect(
        settings.db_path,
        timeout=_SQLITE_TIMEOUT_SEC,
        check_same_thread=False,
        factory=ThreadSafeSqliteConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute(f"PRAGMA busy_timeout = {_SQLITE_BUSY_TIMEOUT_MS};")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(_SCHEMA_SQL)
    return conn


def close_sqlite_connection(conn: sqlite3.Connection) -> None:
    """Close a SQLite connection, ignoring cross-thread shutdown errors."""
    try:
        conn.close()
    except sqlite3.ProgrammingError:
        # Connection belongs to another worker thread; drop reference so GC handles cleanup.
        pass
