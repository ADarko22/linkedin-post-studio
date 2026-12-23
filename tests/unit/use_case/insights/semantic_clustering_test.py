from __future__ import annotations

from collections.abc import Sequence

import pytest

from linkedin_post_studio.domain.embedding import TextEmbedding
from linkedin_post_studio.domain.insights import ClusterMode
from linkedin_post_studio.domain.post import Post, PostEmbedding
from linkedin_post_studio.use_case.insights.semantic_clustering import (
    cluster_posts_semantically,
)


class _SpyEmbeddingGenerator:
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors
        self.batch_calls: list[list[str]] = []

    def generate(self, post: Post) -> PostEmbedding:
        raise NotImplementedError

    def embed_text(self, text: str) -> TextEmbedding:
        return self.embed_texts([text])[0]

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        batch = list(texts)
        self.batch_calls.append(batch)
        return [
            TextEmbedding(
                vector=self._vectors.get(text, [0.0, 0.0, 1.0]),
                embedding_model="fake-model",
                dimensions=3,
            )
            for text in batch
        ]


def test_cluster_posts_semantically_groups_cohesive_embeddings_and_drops_singletons(
    post_factory,
) -> None:
    ai_1 = post_factory(body="AI agents and context engineering in production.")
    ai_2 = post_factory(body="Building reliable AI agents with context engineering.")
    ai_3 = post_factory(body="Context engineering patterns for coding AI agents.")
    rust_1 = post_factory(body="Rust memory safety and borrow checker ergonomics.")
    rust_2 = post_factory(body="Zero-cost abstractions with the Rust borrow checker.")
    outlier = post_factory(body="Sourdough bread baking tips for weekends.")

    posts_with_embeddings = [
        (ai_1, [1.0, 0.0, 0.0]),
        (ai_2, [0.98, 0.1, 0.0]),
        (ai_3, [0.96, 0.15, 0.0]),
        (rust_1, [0.0, 1.0, 0.0]),
        (rust_2, [0.05, 0.99, 0.0]),
        (outlier, [0.0, 0.0, 1.0]),
    ]

    clusters = cluster_posts_semantically(
        posts_with_embeddings,
        similarity_threshold=0.58,
        min_cluster_size=2,
    )

    assert len(clusters) == 2
    assert all(c.mode == ClusterMode.SEMANTIC for c in clusters)
    assert [c.count for c in clusters] == [3, 2]
    assert set(clusters[0].post_ids) == {ai_1.id, ai_2.id, ai_3.id}
    assert set(clusters[1].post_ids) == {rust_1.id, rust_2.id}
    assert outlier.id not in clusters[0].post_ids
    assert outlier.id not in clusters[1].post_ids
    assert clusters[0].score is not None
    assert clusters[0].score > 0.95
    assert clusters[1].score is not None
    assert clusters[1].score > 0.95
    assert "ai" in clusters[0].label.lower() or "context" in clusters[0].label.lower()
    assert "rust" in clusters[1].label.lower() or "borrow" in clusters[1].label.lower()


def test_cluster_posts_semantically_respects_threshold_and_handles_edge_inputs(
    post_factory,
) -> None:
    assert cluster_posts_semantically([]) == []

    p1 = post_factory(body="Single post")
    assert cluster_posts_semantically([(p1, [1.0, 0.0])]) == []

    p2 = post_factory(body="Zero vector post")
    p3 = post_factory(body="Orthogonal post")
    assert (
        cluster_posts_semantically(
            [
                (p1, [1.0, 0.0]),
                (p2, [0.0, 0.0]),
                (p3, [0.0, 1.0]),
            ],
            similarity_threshold=0.58,
            min_cluster_size=2,
        )
        == []
    )


def test_cluster_posts_semantically_uses_single_batched_embed_call_for_reranking(
    post_factory,
) -> None:
    p1 = post_factory(body="Shipping updates. Shipping notes. Vector databases.")
    p2 = post_factory(
        body="Shipping recap. Shipping weekly. Vector databases indexing."
    )
    p3 = post_factory(body="Pricing strategy for developer tools.")
    p4 = post_factory(body="Pricing strategy and enterprise developer tools.")

    embedder = _SpyEmbeddingGenerator(
        vectors={
            "vector databases": [1.0, 0.0, 0.0],
            "indexing": [0.95, 0.0, 0.0],
            "shipping": [0.0, 0.0, 1.0],
            "pricing strategy": [0.0, 1.0, 0.0],
            "developer tools": [0.0, 0.95, 0.0],
        }
    )

    clusters = cluster_posts_semantically(
        [
            (p1, [1.0, 0.0, 0.0]),
            (p2, [0.99, 0.05, 0.0]),
            (p3, [0.0, 1.0, 0.0]),
            (p4, [0.05, 0.99, 0.0]),
        ],
        embedding_generator=embedder,
        similarity_threshold=0.58,
        min_cluster_size=2,
    )

    assert len(embedder.batch_calls) == 1
    assert len(clusters) == 2
    by_members = {frozenset(c.post_ids): c for c in clusters}
    vec_cluster = by_members[frozenset({p1.id, p2.id})]
    parts = [part.strip().lower() for part in vec_cluster.label.split("·")]
    assert parts[0] == "vector databases"
    assert "indexing" in parts[:2]


def test_cluster_posts_semantically_is_deterministic_on_tied_similarities(
    post_factory,
) -> None:
    posts = [
        (post_factory(body=f"Topic alpha post {i}"), [1.0, 0.0, 0.0]) for i in range(3)
    ]

    first = cluster_posts_semantically(posts, similarity_threshold=0.58)
    second = cluster_posts_semantically(posts, similarity_threshold=0.58)

    assert first == second
    assert len(first) == 1
    assert first[0].score == pytest.approx(1.0)


def test_cluster_posts_semantically_centers_anisotropic_embeddings(
    post_factory,
) -> None:
    # Simulate anisotropic BGE-like embeddings where all posts share a strong
    # common baseline direction (raw cosine ~0.78 between unrelated topics).
    ai_1 = post_factory(body="AI agents and tool orchestration.")
    ai_2 = post_factory(body="Building reliable AI agents.")
    rust_1 = post_factory(body="Rust borrow checker and lifetimes.")
    rust_2 = post_factory(body="Memory safety with the Rust borrow checker.")

    clusters = cluster_posts_semantically(
        [
            (ai_1, [1.0, 0.45, 0.0]),
            (ai_2, [1.0, 0.40, 0.05]),
            (rust_1, [1.0, 0.0, 0.45]),
            (rust_2, [1.0, 0.05, 0.40]),
        ]
    )

    assert len(clusters) == 2
    member_sets = {frozenset(c.post_ids) for c in clusters}
    assert member_sets == {
        frozenset({ai_1.id, ai_2.id}),
        frozenset({rust_1.id, rust_2.id}),
    }
    # Cohesion score remains in intuitive uncentered [0, 1] cosine space.
    assert all(c.score is not None and c.score > 0.95 for c in clusters)


def test_cluster_posts_semantically_two_post_archive_uses_raw_cosine_fallback(
    post_factory,
) -> None:
    p1 = post_factory(body="Python typing best practices.")
    p2 = post_factory(body="Static typing in Python projects.")

    clusters = cluster_posts_semantically(
        [
            (p1, [1.0, 0.0]),
            (p2, [0.95, 0.31]),
        ]
    )

    assert len(clusters) == 1
    assert set(clusters[0].post_ids) == {p1.id, p2.id}


def test_cluster_labels_strip_urls_fillers_numbers_and_humanize_hashtags_and_acronyms(
    post_factory,
) -> None:
    p1 = post_factory(
        body=(
            "Back today in 2025, I find that AI requires looking at "
            "https://lnkd.in/demo123. #SoftwareEngineering #AI"
        ),
        hashtags={"softwareengineering", "ai"},
    )
    p2 = post_factory(
        body=(
            "New day in 2025: AI requires https://lnkd.in/other456 "
            "for better habits. #SoftwareEngineering #AI"
        ),
        hashtags={"softwareengineering", "ai"},
    )
    p3 = post_factory(
        body="Kubernetes cluster autoscaling and container scheduling.",
        hashtags={"kubernetes"},
    )
    p4 = post_factory(
        body="Container scheduling reliability on Kubernetes clusters.",
        hashtags={"kubernetes"},
    )

    clusters = cluster_posts_semantically(
        [
            (p1, [1.0, 0.0, 0.0]),
            (p2, [0.99, 0.05, 0.0]),
            (p3, [0.0, 1.0, 0.0]),
            (p4, [0.05, 0.99, 0.0]),
        ]
    )

    by_members = {frozenset(c.post_ids): c for c in clusters}
    ai_label = by_members[frozenset({p1.id, p2.id})].label
    lower_label = ai_label.lower()

    for noise in (
        "https",
        "lnkd",
        "2025",
        "requires",
        "back",
        "day",
        "find",
        "new",
        "softwareengineering",
    ):
        assert noise not in lower_label
    assert "Software Engineering" in ai_label
    assert "AI" in ai_label
    assert "Ai" not in ai_label


def test_cluster_labels_prefer_shared_terms_over_single_post_outliers(
    post_factory,
) -> None:
    p1 = post_factory(
        body="Mentorship culture. Sourdough sourdough sourdough sourdough sourdough."
    )
    p2 = post_factory(body="Mentorship and engineering feedback.")
    p3 = post_factory(body="Database indexing and query plans.")
    p4 = post_factory(body="Query plans and database indexing.")

    clusters = cluster_posts_semantically(
        [
            (p1, [1.0, 0.0]),
            (p2, [0.99, 0.05]),
            (p3, [0.0, 1.0]),
            (p4, [0.05, 0.99]),
        ]
    )

    by_members = {frozenset(c.post_ids): c for c in clusters}
    mentorship_label = by_members[frozenset({p1.id, p2.id})].label
    parts = [part.strip().lower() for part in mentorship_label.split("·")]
    assert len(parts) == 3
    assert parts[0] == "mentorship"
