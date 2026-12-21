import re
from datetime import datetime
from typing import Any

from linkedin_post_studio.domain.insights import ClusterMode, ClusterQuery
from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    HashtagQuery,
    MatchMode,
    MultiValueFilter,
    PostSortField,
    SortDirection,
    normalize_hashtags,
)
from linkedin_post_studio.domain.retrieval import (
    FullTextPostSearchQuery,
    VectorPostSearchQuery,
)
from linkedin_post_studio.domain.storage import PostGetQuery

_STOP_WORDS = frozenset(
    "a an and are as at be but by for from has have i if in is it me my no not "
    "of on or so that the this to was we with yet".split()
)

_POST_SORT_SQL: dict[PostSortField, str] = {
    PostSortField.CREATED_AT: "json_extract(doc, '$.created_at')",
    PostSortField.UPDATED_AT: "json_extract(doc, '$.updated_at')",
    PostSortField.WORD_COUNT: "CAST(json_extract(doc, '$.word_count') AS INTEGER)",
}

_CLUSTER_SORT_SQL: dict[ClusterSortField, str] = {
    ClusterSortField.COUNT: "post_count",
    ClusterSortField.LABEL: "ph.hashtag",
}


def _sql_direction(direction: SortDirection) -> str:
    return "ASC" if direction == SortDirection.ASC else "DESC"


def _append_status_origin_clauses(
    clauses: list[str],
    params: list[Any],
    *,
    statuses: list[PostStatus],
    origins: list[PostOrigin],
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    doc_expr: str = "posts.doc",
) -> None:
    if statuses:
        placeholders = ",".join("?" for _ in statuses)
        clauses.append(f"json_extract({doc_expr}, '$.status') IN ({placeholders})")
        params.extend([s.value for s in statuses])

    if origins:
        placeholders = ",".join("?" for _ in origins)
        clauses.append(f"json_extract({doc_expr}, '$.origin') IN ({placeholders})")
        params.extend([o.value for o in origins])

    if created_from is not None:
        clauses.append(
            f"datetime(json_extract({doc_expr}, '$.created_at')) >= datetime(?)"
        )
        params.append(created_from.isoformat())

    if created_to is not None:
        clauses.append(
            f"datetime(json_extract({doc_expr}, '$.created_at')) <= datetime(?)"
        )
        params.append(created_to.isoformat())


_POSTS_ID_COL = "posts.id"


def _append_hashtag_clauses(
    clauses: list[str],
    params: list[Any],
    *,
    hashtags: MultiValueFilter[str],
    id_expr: str = _POSTS_ID_COL,
) -> None:
    tags = normalize_hashtags(hashtags.values)
    if not tags:
        return

    placeholders = ",".join("?" for _ in tags)
    if hashtags.match_mode == MatchMode.AND:
        clauses.append(
            f"{id_expr} IN ("
            f"SELECT ph.post_id FROM post_hashtags ph "
            f"WHERE ph.hashtag IN ({placeholders}) "
            f"GROUP BY ph.post_id "
            f"HAVING COUNT(DISTINCT ph.hashtag) = ?"
            f")"
        )
        params.extend(tags)
        params.append(len(tags))
    else:
        clauses.append(
            f"EXISTS ("
            f"SELECT 1 FROM post_hashtags ph "
            f"WHERE ph.post_id = {id_expr} AND ph.hashtag IN ({placeholders})"
            f")"
        )
        params.extend(tags)


def prepare_fts_expression(text: str) -> str:
    raw_tokens = re.findall(r"[a-zA-Z0-9]+", text.lower())
    unique_tokens = list(
        dict.fromkeys(t for t in raw_tokens if len(t) > 1 and t not in _STOP_WORDS)
    )
    return " OR ".join(f'"{t}"' for t in unique_tokens)


def build_full_text_search_sql(
    query: FullTextPostSearchQuery,
) -> tuple[str | None, list[Any]]:
    if query.limit < 1:
        raise ValueError("limit must be positive")

    fts_expression = prepare_fts_expression(query.search_text)
    if not fts_expression:
        return None, []

    clauses = ["posts_fts MATCH ?"]
    params: list[Any] = [fts_expression]

    _append_status_origin_clauses(
        clauses, params, statuses=query.statuses, origins=query.origins
    )
    _append_hashtag_clauses(
        clauses, params, hashtags=query.hashtags, id_expr=_POSTS_ID_COL
    )

    sql = f"""
        SELECT posts.doc, bm25(posts_fts) AS score
        FROM posts_fts
        JOIN posts ON posts.rowid = posts_fts.rowid
        WHERE {" AND ".join(clauses)}
        ORDER BY score
        LIMIT ?
    """.strip()
    params.append(query.limit)
    return sql, params


def build_embedding_search_sql(
    query: VectorPostSearchQuery,
) -> tuple[str, list[Any]]:
    clauses = ["post_embeddings.model_name = ?", "post_embeddings.dimensions = ?"]
    params: list[Any] = [
        query.search_text_embedding.embedding_model,
        query.search_text_embedding.dimensions,
    ]

    _append_status_origin_clauses(
        clauses, params, statuses=query.statuses, origins=query.origins
    )
    _append_hashtag_clauses(
        clauses, params, hashtags=query.hashtags, id_expr=_POSTS_ID_COL
    )

    sql = f"""
        SELECT posts.doc, post_embeddings.vector
        FROM posts
        JOIN post_embeddings ON posts.id = post_embeddings.post_id
        WHERE {" AND ".join(clauses)}
    """.strip()
    return sql, params


def build_get_all_posts_sql(query: PostGetQuery) -> tuple[str, list[Any]]:
    if query.limit < 1 or query.page < 1:
        raise ValueError("limit or page must be positive")

    clauses: list[str] = []
    params: list[Any] = []

    if query.post_ids:
        placeholders = ",".join("?" for _ in query.post_ids)
        clauses.append(f"id IN ({placeholders})")
        params.extend(str(post_id) for post_id in query.post_ids)

    _append_status_origin_clauses(
        clauses,
        params,
        statuses=query.statuses,
        origins=query.origins,
        created_from=query.created_from,
        created_to=query.created_to,
        doc_expr="doc",
    )
    _append_hashtag_clauses(clauses, params, hashtags=query.hashtags, id_expr="id")

    where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    offset = (query.page - 1) * query.limit
    sort_expr = _POST_SORT_SQL[query.sort_by]
    direction = _sql_direction(query.sort_direction)

    sql = f"""
        SELECT doc
        FROM posts
        {where_clause}
        ORDER BY {sort_expr} {direction}, id {direction}
        LIMIT ? OFFSET ?
    """.strip()
    params.extend([query.limit, offset])
    return sql, params


def build_hashtags_sql(query: HashtagQuery) -> tuple[str, tuple[str, int, int]]:
    sql = """
          SELECT DISTINCT hashtag
          FROM post_hashtags
          WHERE LOWER(hashtag) LIKE ?
          ORDER BY hashtag ASC
          LIMIT ? OFFSET ? \
          """
    normalized = (query.hashtag_text or "").strip().lstrip("#").lower()
    pattern = f"{normalized}%"
    offset = (query.page - 1) * query.limit
    params = (pattern, query.limit, offset)
    return sql, params


def build_hashtag_clusters_sql(query: ClusterQuery) -> tuple[str, list[Any]]:
    # todo handle other cluster mode and remove this if
    if query.mode != ClusterMode.HASHTAG:
        raise ValueError(f"Unsupported cluster mode for SQL builder: {query.mode}")
    if query.limit < 1 or query.page < 1:
        raise ValueError("limit or page must be positive")

    clauses: list[str] = []
    params: list[Any] = []

    needs_posts_join = bool(
        query.statuses
        or query.origins
        or query.created_from is not None
        or query.created_to is not None
    )
    join_clause = "JOIN posts p ON p.id = ph.post_id" if needs_posts_join else ""
    if needs_posts_join:
        _append_status_origin_clauses(
            clauses,
            params,
            statuses=query.statuses,
            origins=query.origins,
            created_from=query.created_from,
            created_to=query.created_to,
            doc_expr="p.doc",
        )

    where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    offset = (query.page - 1) * query.limit
    sort_expr = _CLUSTER_SORT_SQL[query.sort_by]
    direction = _sql_direction(query.sort_direction)
    tie_break = ", ph.hashtag ASC" if query.sort_by == ClusterSortField.COUNT else ""

    sql = f"""
        SELECT ph.hashtag, COUNT(DISTINCT ph.post_id) AS post_count
        FROM post_hashtags ph
        {join_clause}
        {where_clause}
        GROUP BY ph.hashtag
        ORDER BY {sort_expr} {direction}{tie_break}
        LIMIT ? OFFSET ?
    """.strip()
    params.extend([query.limit, offset])
    return sql, params


def build_posts_with_embeddings_sql(
    query: ClusterQuery, *, embedding_model: str | None = None
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if embedding_model:
        clauses.append("post_embeddings.model_name = ?")
        params.append(embedding_model)

    _append_status_origin_clauses(
        clauses,
        params,
        statuses=query.statuses,
        origins=query.origins,
        created_from=query.created_from,
        created_to=query.created_to,
        doc_expr="posts.doc",
    )

    where_clause = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT posts.doc, post_embeddings.vector
        FROM posts
        JOIN post_embeddings ON posts.id = post_embeddings.post_id
        {where_clause}
        ORDER BY posts.id ASC
    """.strip()
    return sql, params


def build_posts_needing_embedding_sql(
    embedding_model: str,
) -> tuple[str, list[str]]:
    sql = """
        SELECT posts.doc
        FROM posts
        LEFT JOIN post_embeddings pe ON pe.post_id = posts.id
        WHERE pe.post_id IS NULL OR pe.model_name != ?
        ORDER BY posts.id ASC
    """.strip()
    return sql, [embedding_model]
