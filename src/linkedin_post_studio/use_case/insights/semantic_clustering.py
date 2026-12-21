from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

import numpy as np

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.insights import (
    DEFAULT_MIN_CLUSTER_SIZE,
    DEFAULT_SIMILARITY_THRESHOLD,
    ClusterMode,
    TopicCluster,
)
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.post_helpers import sanitize_body
from linkedin_post_studio.use_case.trends.keyword_extractor import (
    extract_phrases,
    phrases_overlap,
)

_RAW_PAIR_THRESHOLD = 0.58
_LABEL_CANDIDATES_PER_CLUSTER = 15
_MAX_LABEL_TERMS = 2


def _normalize_rows(
    posts_with_embeddings: Sequence[tuple[Post, Sequence[float]]],
) -> tuple[list[Post], np.ndarray]:
    posts: list[Post] = []
    vectors: list[np.ndarray] = []
    for post, vec in posts_with_embeddings:
        arr = np.asarray(vec, dtype=np.float64)
        norm = float(np.linalg.norm(arr))
        if arr.ndim != 1 or norm == 0.0 or not np.isfinite(norm):
            continue
        posts.append(post)
        vectors.append(arr / norm)

    if not posts:
        return [], np.empty((0, 0), dtype=np.float64)
    return posts, np.vstack(vectors)


def _upgma_cluster_indices(
    unit_vectors: np.ndarray,
    *,
    similarity_threshold: float,
    min_cluster_size: int,
) -> list[list[int]]:
    n = unit_vectors.shape[0]
    if n < min_cluster_size:
        return []

    sim = unit_vectors @ unit_vectors.T
    np.fill_diagonal(sim, -np.inf)

    members: list[list[int]] = [[i] for i in range(n)]
    sizes = np.ones(n, dtype=np.float64)
    active = np.ones(n, dtype=bool)
    active_count = n

    while active_count >= 2:
        flat_idx = int(np.argmax(sim))
        i, j = divmod(flat_idx, n)
        best = float(sim[i, j])
        if best < similarity_threshold or not np.isfinite(best):
            break

        # Lance-Williams average-linkage (UPGMA) update for merging i and j into i.
        w_i, w_j = sizes[i], sizes[j]
        merged = (w_i * sim[i] + w_j * sim[j]) / (w_i + w_j)
        merged[~active] = -np.inf
        merged[i] = -np.inf
        merged[j] = -np.inf

        sim[i, :] = merged
        sim[:, i] = merged
        sim[j, :] = -np.inf
        sim[:, j] = -np.inf

        members[i].extend(members[j])
        members[j] = []
        sizes[i] = w_i + w_j
        active[j] = False
        active_count -= 1

    return [
        sorted(group)
        for idx, group in enumerate(members)
        if active[idx] and len(group) >= min_cluster_size
    ]


def _mean_intra_cluster_cosine(unit_vectors: np.ndarray, indices: list[int]) -> float:
    m = len(indices)
    if m < 2:
        return 1.0
    sub = unit_vectors[indices]
    pair_sum = float((sub @ sub.T).sum() - m)
    return round(pair_sum / (m * (m - 1)), 4)


def _cluster_term_frequencies(posts: Sequence[Post]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for post in posts:
        counts.update(extract_phrases(sanitize_body(post.body).lower()))
    return counts


def _top_ctfidf_candidates(
    cluster_tfs: Sequence[Counter[str]],
) -> list[list[tuple[str, float]]]:
    total_freq: Counter[str] = Counter()
    for tf in cluster_tfs:
        total_freq.update(tf)

    avg_terms = sum(sum(tf.values()) for tf in cluster_tfs) / max(len(cluster_tfs), 1)
    if avg_terms <= 0.0:
        return [[] for _ in cluster_tfs]

    ranked_per_cluster: list[list[tuple[str, float]]] = []
    for tf in cluster_tfs:
        scored = [
            (term, count * math.log(1.0 + avg_terms / total_freq[term]))
            for term, count in tf.items()
        ]
        scored.sort(key=lambda item: (-item[1], item[0]))
        ranked_per_cluster.append(scored[:_LABEL_CANDIDATES_PER_CLUSTER])
    return ranked_per_cluster


def _embed_candidates(
    candidates_per_cluster: Sequence[Sequence[tuple[str, float]]],
    embedding_generator: EmbeddingGenerator | None,
) -> dict[str, np.ndarray]:
    if embedding_generator is None:
        return {}
    unique_terms = list(
        dict.fromkeys(
            term for group in candidates_per_cluster for term, _score in group
        )
    )
    if not unique_terms:
        return {}

    embeddings = embedding_generator.embed_texts(unique_terms)
    vectors: dict[str, np.ndarray] = {}
    for term, emb in zip(unique_terms, embeddings, strict=True):
        vec = np.asarray(emb.vector, dtype=np.float64)
        norm = float(np.linalg.norm(vec))
        if norm > 0.0 and np.isfinite(norm):
            vectors[term] = vec / norm
    return vectors


def _pick_cluster_label(
    candidates: Sequence[tuple[str, float]],
    centroid: np.ndarray,
    candidate_vectors: dict[str, np.ndarray],
    fallback_index: int,
) -> str:
    if not candidates:
        return f"Topic {fallback_index}"

    if candidate_vectors:
        max_ctfidf = max(score for _term, score in candidates) or 1.0
        reranked: list[tuple[str, float]] = []
        for term, ctfidf in candidates:
            vec = candidate_vectors.get(term)
            sim = max(0.0, float(np.dot(vec, centroid))) if vec is not None else 0.0
            reranked.append((term, (ctfidf / max_ctfidf) * sim))
        reranked.sort(key=lambda item: (-item[1], item[0]))
        ordered = reranked
    else:
        ordered = list(candidates)

    picked: list[str] = []
    for term, _score in ordered:
        if phrases_overlap(term, picked):
            continue
        picked.append(term)
        if len(picked) >= _MAX_LABEL_TERMS:
            break

    if not picked:
        return f"Topic {fallback_index}"
    return " · ".join(term.title() for term in picked)


def _prepare_clustering_vectors(
    unit_vectors: np.ndarray,
    similarity_threshold: float,
) -> tuple[np.ndarray, float]:
    """Mean-center unit embeddings to counter model anisotropy; fall back to raw cosine for N < 3."""
    if unit_vectors.shape[0] < 3:
        return unit_vectors, max(similarity_threshold, _RAW_PAIR_THRESHOLD)

    centered = unit_vectors - unit_vectors.mean(axis=0, keepdims=True)
    norms = np.linalg.norm(centered, axis=1, keepdims=True)
    if not np.any(norms > 1e-12):
        # All posts have identical embeddings; fall back to raw unit vectors.
        return unit_vectors, similarity_threshold

    safe_norms = np.where(norms > 1e-12, norms, 1.0)
    return centered / safe_norms, similarity_threshold


def cluster_posts_semantically(
    posts_with_embeddings: Sequence[tuple[Post, Sequence[float]]],
    *,
    embedding_generator: EmbeddingGenerator | None = None,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    min_cluster_size: int = DEFAULT_MIN_CLUSTER_SIZE,
) -> list[TopicCluster]:
    """Cluster posts locally via mean-centered UPGMA cosine linkage and c-TF-IDF × centroid labeling."""
    if min_cluster_size < 1 or len(posts_with_embeddings) < min_cluster_size:
        return []

    posts, unit_vectors = _normalize_rows(posts_with_embeddings)
    clustering_vectors, effective_threshold = _prepare_clustering_vectors(
        unit_vectors, similarity_threshold
    )
    groups = _upgma_cluster_indices(
        clustering_vectors,
        similarity_threshold=effective_threshold,
        min_cluster_size=min_cluster_size,
    )
    if not groups:
        return []

    cluster_tfs = [_cluster_term_frequencies([posts[i] for i in grp]) for grp in groups]
    candidates_per_cluster = _top_ctfidf_candidates(cluster_tfs)
    candidate_vectors = _embed_candidates(candidates_per_cluster, embedding_generator)

    clusters: list[TopicCluster] = []
    for idx, (group, candidates) in enumerate(
        zip(groups, candidates_per_cluster, strict=True), start=1
    ):
        centroid = unit_vectors[group].mean(axis=0)
        centroid_norm = float(np.linalg.norm(centroid))
        if centroid_norm > 0.0:
            centroid = centroid / centroid_norm

        label = _pick_cluster_label(candidates, centroid, candidate_vectors, idx)
        post_ids = tuple(posts[i].id for i in group)
        clusters.append(
            TopicCluster(
                key=f"semantic:{post_ids[0].hex[:8]}",
                label=label,
                count=len(group),
                mode=ClusterMode.SEMANTIC,
                score=_mean_intra_cluster_cosine(unit_vectors, group),
                post_ids=post_ids,
            )
        )

    clusters.sort(key=lambda c: (-c.count, -(c.score or 0.0), c.label.lower()))
    return clusters
