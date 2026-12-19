import sqlite3
from uuid import UUID

from linkedin_post_studio.adapters.persistence.sql_builders import (
    build_get_all_posts_sql,
    build_hashtag_clusters_sql,
    build_hashtags_sql,
)
from linkedin_post_studio.domain.insights import (
    ClusterMode,
    ClusterQuery,
    TopicCluster,
)
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.post_helpers import sanitize_body
from linkedin_post_studio.domain.query import HashtagQuery
from linkedin_post_studio.domain.storage import (
    PostGetQuery,
    PostStorage,
)

_UPSERT_POST = """
               INSERT INTO posts (id, doc, sanitized_body)
               VALUES (?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET id             = excluded.id,
                                              doc            = excluded.doc,
                                              sanitized_body = excluded.sanitized_body \
               """

_DELETE_POST = """
               DELETE
               FROM posts
               WHERE id = ?"""

_GET_POST = """
            SELECT doc
            FROM posts
            WHERE id = ? \
            """


class SqlitePostStorage(PostStorage):
    def __init__(self, db_connection: sqlite3.Connection) -> None:
        self._db_connection = db_connection

    def save(self, post: Post) -> None:
        """Executes the upsert statement without committing; caller/UnitOfWork owns transaction boundaries."""
        json_post = post.model_dump_json()
        sanitized = sanitize_body(post.body)
        parameters = (str(post.id), json_post, sanitized)
        self._db_connection.execute(_UPSERT_POST, parameters)

    def delete(self, post_id: UUID) -> None:
        """Executes the delete statement without committing; caller/UnitOfWork owns transaction boundaries."""
        parameters = (str(post_id),)
        self._db_connection.execute(_DELETE_POST, parameters)

    def get(self, post_id: UUID) -> Post | None:
        parameters = (str(post_id),)
        row = self._db_connection.execute(_GET_POST, parameters).fetchone()
        if row is None:
            return None
        return Post.model_validate_json(row["doc"])

    def get_all(self, query: PostGetQuery) -> list[Post]:
        sql_query, params = build_get_all_posts_sql(query)
        rows = self._db_connection.execute(sql_query, params).fetchall()
        return [Post.model_validate_json(row["doc"]) for row in rows]

    def get_clusters(self, query: ClusterQuery) -> list[TopicCluster]:
        sql_query, params = build_hashtag_clusters_sql(query)
        rows = self._db_connection.execute(sql_query, params).fetchall()
        return [
            TopicCluster(
                key=row["hashtag"],
                label=f"#{row['hashtag']}",
                count=int(row["post_count"]),
                mode=ClusterMode.HASHTAG,
            )
            for row in rows
        ]

    def get_hashtags(self, query: HashtagQuery) -> list[str]:
        sql, params = build_hashtags_sql(query)
        rows = self._db_connection.execute(sql, params).fetchall()
        return [row["hashtag"] for row in rows]
