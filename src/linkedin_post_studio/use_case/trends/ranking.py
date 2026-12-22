from __future__ import annotations

import math
from collections.abc import Sequence

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.trends import TrendItem


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Pure-Python cosine similarity in [-1.0, 1.0] (returns 0.0 for zero vectors).

    Formula:
        cos(a, b) = sum(a_i * b_i) / (sqrt(sum(a_i^2)) * sqrt(sum(b_i^2)))

    Example:
        cosine_similarity([1.0, 0.0], [1.0, 1.0]) ~= 0.7071
    """
    dot = sum(x * y for x, y in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in vec_a))
    norm_b = math.sqrt(sum(y * y for y in vec_b))
    if math.isclose(norm_a, 0.0, abs_tol=1e-12) or math.isclose(
        norm_b, 0.0, abs_tol=1e-12
    ):
        return 0.0
    return dot / (norm_a * norm_b)


def rank_trends_by_relevance(
    items: Sequence[TrendItem],
    query: str,
    embedding_generator: EmbeddingGenerator,
) -> list[TrendItem]:
    """Rank trend items by descending cosine similarity to the search query.

    Batch-embeds ``[query, item_1_text, ..., item_N_text]`` in one call (joining each
    item's title, summary, and details), scores every item via ``cosine_similarity``,
    and stably sorts descending so ties preserve original order.
    """
    cleaned_query = query.strip()
    if len(items) <= 1 or not cleaned_query:
        return list(items)

    texts = [
        cleaned_query,
        *(
            " ".join(
                part
                for part in (
                    item.title.strip(),
                    item.summary.strip(),
                    item.details.strip(),
                )
                if part
            )
            for item in items
        ),
    ]
    embeddings = embedding_generator.embed_texts(texts)
    query_vector = embeddings[0].vector
    scored = [
        (cosine_similarity(query_vector, emb.vector), item)
        for item, emb in zip(items, embeddings[1:], strict=True)
    ]
    # Python's Timsort is stable, so equal scores preserve input order.
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _score, item in scored]
