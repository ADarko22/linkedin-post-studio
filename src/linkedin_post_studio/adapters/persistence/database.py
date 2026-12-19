import sqlite3

from linkedin_post_studio.config import PersistenceSettings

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


def create_sqlite_connection(settings: PersistenceSettings) -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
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
