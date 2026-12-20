import sqlite3

import pytest

from linkedin_post_studio.adapters.persistence.sql_builders import (
    build_embedding_search_sql,
    build_full_text_search_sql,
    build_get_all_posts_sql,
    build_hashtag_clusters_sql,
    build_hashtags_sql,
    prepare_fts_expression,
)
from linkedin_post_studio.domain.embedding import TextEmbedding
from linkedin_post_studio.domain.insights import ClusterMode, ClusterQuery
from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    HashtagQuery,
    MatchMode,
    MultiValueFilter,
    PostSortField,
    SortDirection,
)
from linkedin_post_studio.domain.retrieval import (
    FullTextPostSearchQuery,
    VectorPostSearchQuery,
)
from linkedin_post_studio.domain.storage import PostGetQuery


@pytest.mark.parametrize(
    ("raw_text", "expected"),
    [
        # Lowercasing & basic OR joining
        ("Kafka Streams Architecture", '"kafka" OR "streams" OR "architecture"'),
        # Stop-word removal & single-character filtering
        ("I am in a rush to be at the top", '"am" OR "rush" OR "top"'),
        # Order-preserving deduplication
        ("Java java JAVA and Kotlin kotlin", '"java" OR "kotlin"'),
        # Hyphenated words & contractions split into clean alphanumeric tokens
        (
            "I'm building self-growth habits",
            '"building" OR "self" OR "growth" OR "habits"',
        ),
        # FTS5 reserved keywords & column-filter syntax neutralized
        ('title:Kafka NOT (NEAR OR "AND*")', '"title" OR "kafka" OR "near"'),
        # Numeric tokens preserved
        ("Java 21 and Spring Boot 3", '"java" OR "21" OR "spring" OR "boot"'),
        # Empty, whitespace-only, punctuation-only, or stop-word-only inputs
        ("", ""),
        ("   \t\n  ", ""),
        ("??? --- *** !!!", ""),
        ("a I to the and of", ""),
    ],
)
def test_prepare_fts_expression(raw_text: str, expected: str) -> None:
    assert prepare_fts_expression(raw_text) == expected


@pytest.mark.parametrize(
    "adversarial_input",
    [
        '"""unbalanced quotes"""',
        "C++ & C# vs. F# (2026)!",
        "title:hack OR body:hack^2",
        "NEAR(foo bar, 10) -baz +qux*",
        "Line 1\nLine 2\x00NullByte",
        "100% of users don't know why—really?",
    ],
)
def test_prepare_fts_expression_never_causes_fts5_syntax_error(
    adversarial_input: str,
) -> None:
    """Validates generated expressions directly against SQLite's FTS5 MATCH parser."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE docs USING fts5(content);")
    conn.execute("INSERT INTO docs(content) VALUES ('sample document text');")

    expr = prepare_fts_expression(adversarial_input)
    if expr:
        # Must execute cleanly without raising sqlite3.OperationalError
        rows = conn.execute(
            "SELECT rowid FROM docs WHERE docs MATCH ?", (expr,)
        ).fetchall()
        assert isinstance(rows, list)


@pytest.mark.parametrize(
    "query, expected_params",
    [
        (FullTextPostSearchQuery(search_text="I'm the best"), ['"best"', 10]),
        (
            FullTextPostSearchQuery(search_text="A long text.", limit=5),
            ['"long" OR "text"', 5],
        ),
    ],
)
def test_build_full_text_search_sql(
    query: FullTextPostSearchQuery, expected_params: list
) -> None:
    expected_sql = "SELECT posts.doc, bm25(posts_fts) AS score\n        FROM posts_fts\n        JOIN posts ON posts.rowid = posts_fts.rowid\n        WHERE posts_fts MATCH ?\n        ORDER BY score\n        LIMIT ?"
    assert build_full_text_search_sql(query) == (expected_sql, expected_params)


def test_build_full_text_search_sql_with_empty_search_text():
    query = FullTextPostSearchQuery(search_text="")
    assert build_full_text_search_sql(query) == (None, [])


def test_build_full_text_search_sql_with_invalid_limit():
    query = FullTextPostSearchQuery(search_text="", limit=0)
    with pytest.raises(ValueError):
        build_full_text_search_sql(query)


@pytest.mark.parametrize(
    "query, expected_params",
    [
        (
            VectorPostSearchQuery(
                search_text_embedding=TextEmbedding(
                    vector=[1.0, -1.0], embedding_model="model", dimensions=2
                )
            ),
            [
                "model",
                2,
            ],
        ),
        (
            VectorPostSearchQuery(
                search_text_embedding=TextEmbedding(
                    vector=[1.0, -1.0], embedding_model="model", dimensions=2
                ),
                origins=[PostOrigin.HUMAN],
                statuses=[PostStatus.PUBLISHED],
                limit=5,
            ),
            ["model", 2, "PUBLISHED", "HUMAN"],
        ),
    ],
)
def test_build_embedding_search_sql(
    query: VectorPostSearchQuery, expected_params: list
) -> None:
    sql, params = build_embedding_search_sql(query)
    assert "FROM posts" in sql
    assert "JOIN post_embeddings ON posts.id = post_embeddings.post_id" in sql
    assert params == expected_params


def test_build_embedding_search_sql_without_origins_and_statuses() -> None:
    query = VectorPostSearchQuery(
        search_text_embedding=TextEmbedding(
            vector=[1.0, -1.0], embedding_model="model", dimensions=2
        )
    )
    expected_sql = "SELECT posts.doc, post_embeddings.vector\n        FROM posts\n        JOIN post_embeddings ON posts.id = post_embeddings.post_id\n        WHERE post_embeddings.model_name = ? AND post_embeddings.dimensions = ?"
    expected_params = [
        "model",
        2,
    ]
    assert build_embedding_search_sql(query) == (expected_sql, expected_params)


def test_build_get_all_posts_sql() -> None:
    query = PostGetQuery(
        origins=[PostOrigin.HUMAN], statuses=[PostStatus.PUBLISHED], limit=5, page=1
    )
    expected_sql = "SELECT doc\n        FROM posts\n        WHERE json_extract(doc, '$.status') IN (?) AND json_extract(doc, '$.origin') IN (?)\n        ORDER BY json_extract(doc, '$.created_at') DESC, id DESC\n        LIMIT ? OFFSET ?"
    expected_params = ["PUBLISHED", "HUMAN", 5, 0]
    assert build_get_all_posts_sql(query) == (expected_sql, expected_params)


def test_build_get_all_posts_sql_without_origins_and_statuses() -> None:
    query = PostGetQuery()
    expected_sql = "SELECT doc\n        FROM posts\n        \n        ORDER BY json_extract(doc, '$.created_at') DESC, id DESC\n        LIMIT ? OFFSET ?"
    expected_params = [50, 0]
    assert build_get_all_posts_sql(query) == (expected_sql, expected_params)


def test_build_get_all_posts_sql_with_invalid_limit():
    query = PostGetQuery(limit=0)
    with pytest.raises(ValueError):
        build_get_all_posts_sql(query)


def test_build_get_all_with_filter_query_on_invalid_limit_raises_error():
    with pytest.raises(ValueError):
        build_get_all_posts_sql(PostGetQuery(limit=0, page=1))


def test_build_get_all_with_filter_query_on_invalid_page_raises_error():
    with pytest.raises(ValueError):
        build_get_all_posts_sql(PostGetQuery(page=0))


def test_build_get_all_posts_sql_with_hashtags_and_sorting():
    query_or = PostGetQuery(
        hashtags=MultiValueFilter(values=["#AI", "python"], match_mode=MatchMode.OR),
        sort_by=PostSortField.WORD_COUNT,
        sort_direction=SortDirection.ASC,
        limit=15,
        page=2,
    )
    sql_or, params_or = build_get_all_posts_sql(query_or)
    assert "EXISTS (SELECT 1 FROM post_hashtags ph" in sql_or
    assert "CAST(json_extract(doc, '$.word_count') AS INTEGER) ASC, id ASC" in sql_or
    assert params_or == ["ai", "python", 15, 15]

    query_and = PostGetQuery(
        hashtags=MultiValueFilter(values=["AI", "#ML"], match_mode=MatchMode.AND),
        sort_by=PostSortField.UPDATED_AT,
        sort_direction=SortDirection.DESC,
    )
    sql_and, params_and = build_get_all_posts_sql(query_and)
    assert "HAVING COUNT(DISTINCT ph.hashtag) = ?" in sql_and
    assert "json_extract(doc, '$.updated_at') DESC, id DESC" in sql_and
    assert params_and == ["ai", "ml", 2, 50, 0]


def test_build_hashtags_sql():
    query = HashtagQuery(hashtag_text="text")
    sql, params = build_hashtags_sql(query)
    assert "WHERE LOWER(hashtag) LIKE ?" in sql
    assert params == ("text%", 50, 0)


def test_build_hashtag_clusters_sql_and_validation():
    sql, params = build_hashtag_clusters_sql(
        ClusterQuery(
            sort_by=ClusterSortField.COUNT,
            sort_direction=SortDirection.ASC,
            limit=10,
            page=2,
        )
    )
    assert "FROM post_hashtags ph" in sql
    assert "GROUP BY ph.hashtag" in sql
    assert "ORDER BY post_count ASC, ph.hashtag ASC" in sql
    assert params == [10, 10]

    with pytest.raises(ValueError):
        build_hashtag_clusters_sql(ClusterQuery(mode=ClusterMode.SEMANTIC))

    with pytest.raises(ValueError):
        build_hashtag_clusters_sql(ClusterQuery(limit=0))

    with pytest.raises(ValueError):
        build_hashtag_clusters_sql(ClusterQuery(page=0))


def test_build_hashtag_clusters_sql_with_post_filters_and_label_sort() -> None:
    from datetime import UTC, datetime

    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = datetime(2026, 1, 31, 23, 59, 59, tzinfo=UTC)
    sql, params = build_hashtag_clusters_sql(
        ClusterQuery(
            origins=[PostOrigin.HUMAN],
            statuses=[PostStatus.PUBLISHED],
            created_from=start,
            created_to=end,
            sort_by=ClusterSortField.LABEL,
            sort_direction=SortDirection.ASC,
            limit=20,
            page=1,
        )
    )
    assert "JOIN posts p ON p.id = ph.post_id" in sql
    assert "datetime(json_extract(p.doc, '$.created_at')) >= datetime(?)" in sql
    assert "datetime(json_extract(p.doc, '$.created_at')) <= datetime(?)" in sql
    assert "ORDER BY ph.hashtag ASC" in sql
    assert params == [
        "PUBLISHED",
        "HUMAN",
        start.isoformat(),
        end.isoformat(),
        20,
        0,
    ]
