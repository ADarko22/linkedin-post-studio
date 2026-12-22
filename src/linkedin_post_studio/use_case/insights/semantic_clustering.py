from __future__ import annotations

import math
import re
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
from linkedin_post_studio.resources import load_case_map, load_word_list
from linkedin_post_studio.use_case.trends.keyword_extractor import (
    extract_phrases,
    phrases_overlap,
)

_RAW_PAIR_THRESHOLD = 0.58
_LABEL_CANDIDATES_PER_CLUSTER = 20
_MAX_LABEL_TERMS = 3
_MAX_PHRASE_CACHE_SIZE = 2000
_HASHTAG_BOOST = 1.5
_BIGRAM_BONUS = 1.3
_CTFIDF_WEIGHT = 0.40
_CENTROID_WEIGHT = 0.60

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_RAW_HASHTAG_RE = re.compile(r"(?<!\w)#([A-Za-z0-9][A-Za-z0-9_-]*)")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_LABEL_FILLERS = load_word_list("label_fillers_en.txt")
_ACRONYMS = load_case_map("acronyms.txt")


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

    # Track each active row's best neighbor so finding the next merge is O(N) instead of O(N^2).
    row_best_idx = np.argmax(sim, axis=1)
    row_best_val = sim[np.arange(n), row_best_idx]

    while active_count >= 2:
        i = int(np.argmax(row_best_val))
        best = float(row_best_val[i])
        if best < similarity_threshold or not np.isfinite(best):
            break
        j = int(row_best_idx[i])
        if j < i:
            i, j = j, i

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

        row_best_val[j] = -np.inf
        best_i = int(np.argmax(merged))
        row_best_idx[i] = best_i
        row_best_val[i] = merged[best_i]

        needs_rescan = active & ((row_best_idx == i) | (row_best_idx == j))
        needs_rescan[i] = False
        for k in np.flatnonzero(needs_rescan):
            best_k = int(np.argmax(sim[k]))
            row_best_idx[k] = best_k
            row_best_val[k] = sim[k, best_k]

        improved = active & ~needs_rescan & (merged > row_best_val)
        improved[i] = False
        row_best_idx[improved] = i
        row_best_val[improved] = merged[improved]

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


def _is_valid_label_phrase(phrase: str) -> bool:
    tokens = phrase.split()
    if not tokens:
        return False
    return not any(
        len(tok) < 2 or tok.isdigit() or tok in _LABEL_FILLERS for tok in tokens
    )


def _humanize_hashtag(raw_tag: str) -> str | None:
    cleaned = raw_tag.strip().lstrip("#")
    if not cleaned:
        return None
    spaced = _CAMEL_BOUNDARY_RE.sub(" ", cleaned.replace("_", " ").replace("-", " "))
    phrase = " ".join(spaced.lower().split())
    return phrase if _is_valid_label_phrase(phrase) else None


def _cluster_term_stats(
    posts: Sequence[Post],
) -> tuple[dict[str, float], Counter[str], int]:
    weighted_tf: dict[str, float] = {}
    doc_freq: Counter[str] = Counter()
    for post in posts:
        sanitized = _URL_RE.sub(" ", sanitize_body(post.body))
        # Recover original camelCase hashtag spelling from post.body since post.hashtags is lowercased.
        body_tags = {
            m.group(1).lower(): m.group(1) for m in _RAW_HASHTAG_RE.finditer(sanitized)
        }
        body_no_tags = _RAW_HASHTAG_RE.sub(" ", sanitized).lower()

        post_terms: set[str] = set()
        for phrase in extract_phrases(body_no_tags):
            if _is_valid_label_phrase(phrase):
                weighted_tf[phrase] = weighted_tf.get(phrase, 0.0) + 1.0
                post_terms.add(phrase)

        raw_tags = {tag.strip().lstrip("#").lower() for tag in post.hashtags} | set(
            body_tags
        )
        for tag_key in raw_tags:
            original = body_tags.get(tag_key, tag_key)
            if (tag_phrase := _humanize_hashtag(original)) is not None:
                weighted_tf[tag_phrase] = (
                    weighted_tf.get(tag_phrase, 0.0) + _HASHTAG_BOOST
                )
                post_terms.add(tag_phrase)
        doc_freq.update(post_terms)
    return weighted_tf, doc_freq, len(posts)


def _top_ctfidf_candidates(
    cluster_stats: Sequence[tuple[dict[str, float], Counter[str], int]],
) -> list[list[tuple[str, float]]]:
    total_freq: dict[str, float] = {}
    for tf, _df, _size in cluster_stats:
        for term, count in tf.items():
            total_freq[term] = total_freq.get(term, 0.0) + count

    avg_terms = sum(sum(tf.values()) for tf, _df, _size in cluster_stats) / max(
        len(cluster_stats), 1
    )
    if avg_terms <= 0.0:
        return [[] for _ in cluster_stats]

    ranked_per_cluster: list[list[tuple[str, float]]] = []
    for tf, df, cluster_size in cluster_stats:
        scored: list[tuple[str, float]] = []
        for term, count in tf.items():
            ctfidf = count * math.log(1.0 + avg_terms / total_freq[term])
            coverage = df[term] / max(cluster_size, 1)
            bigram_mult = _BIGRAM_BONUS if " " in term else 1.0
            scored.append((term, ctfidf * coverage * bigram_mult))
        scored.sort(key=lambda item: (-item[1], item[0]))
        ranked_per_cluster.append(scored[:_LABEL_CANDIDATES_PER_CLUSTER])
    return ranked_per_cluster


def _embed_candidates(
    candidates_per_cluster: Sequence[Sequence[tuple[str, float]]],
    embedding_generator: EmbeddingGenerator | None,
    *,
    phrase_vector_cache: dict[str, np.ndarray] | None = None,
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

    vectors: dict[str, np.ndarray] = {}
    missing: list[str] = []
    for term in unique_terms:
        if phrase_vector_cache is not None and term in phrase_vector_cache:
            vectors[term] = phrase_vector_cache[term]
        else:
            missing.append(term)

    if missing:
        embeddings = embedding_generator.embed_texts(missing)
        for term, emb in zip(missing, embeddings, strict=True):
            vec = np.asarray(emb.vector, dtype=np.float64)
            norm = float(np.linalg.norm(vec))
            if norm > 0.0 and np.isfinite(norm):
                unit = vec / norm
                vectors[term] = unit
                if phrase_vector_cache is not None:
                    if len(phrase_vector_cache) >= _MAX_PHRASE_CACHE_SIZE:
                        phrase_vector_cache.clear()
                    phrase_vector_cache[term] = unit
    return vectors


def _format_label_term(term: str) -> str:
    return " ".join(_ACRONYMS.get(tok, tok.title()) for tok in term.split())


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
            blended = _CTFIDF_WEIGHT * (ctfidf / max_ctfidf) + _CENTROID_WEIGHT * sim
            reranked.append((term, blended))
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
    return " · ".join(_format_label_term(term) for term in picked)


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
    phrase_vector_cache: dict[str, np.ndarray] | None = None,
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

    cluster_stats = [_cluster_term_stats([posts[i] for i in grp]) for grp in groups]
    candidates_per_cluster = _top_ctfidf_candidates(cluster_stats)
    candidate_vectors = _embed_candidates(
        candidates_per_cluster,
        embedding_generator,
        phrase_vector_cache=phrase_vector_cache,
    )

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
