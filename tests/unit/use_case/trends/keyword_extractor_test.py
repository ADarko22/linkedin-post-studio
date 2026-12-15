from __future__ import annotations

from collections.abc import Sequence

import pytest

from linkedin_idea_to_post.domain.embedding import TextEmbedding
from linkedin_idea_to_post.domain.post import Post, PostEmbedding
from linkedin_idea_to_post.domain.post_helpers import to_unicode_bold
from linkedin_idea_to_post.use_case.trends.keyword_extractor import (
    build_search_query,
    extract_trend_keywords,
)


class _FakeEmbeddingGenerator:
    def __init__(
        self,
        *,
        doc_vector: list[float] | None = None,
        phrase_vectors: dict[str, list[float]] | None = None,
        default_vector: list[float] | None = None,
    ) -> None:
        self._doc_vector = doc_vector or [1.0, 0.0]
        self._phrase_vectors = {k.lower(): v for k, v in (phrase_vectors or {}).items()}
        self._default_vector = default_vector or [0.0, 1.0]
        self.calls = 0

    def _make_embedding(self, text: str) -> TextEmbedding:
        normalized = text.strip().lower()
        if normalized in self._phrase_vectors:
            vector = self._phrase_vectors[normalized]
        elif len(normalized.split()) > 2:
            vector = self._doc_vector
        else:
            vector = self._default_vector
        return TextEmbedding(
            vector=vector,
            embedding_model="fake",
            dimensions=len(vector),
        )

    def generate(self, post: Post) -> PostEmbedding:
        raise NotImplementedError

    def embed_text(self, text: str) -> TextEmbedding:
        raise NotImplementedError

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        self.calls += 1
        return [self._make_embedding(text) for text in texts]


@pytest.mark.parametrize("raw_text", ["", "   ", "\n\t  "])
def test_extract_trend_keywords_returns_empty_for_blank_input_without_embedding(
    raw_text: str,
) -> None:
    embedder = _FakeEmbeddingGenerator()

    assert extract_trend_keywords(raw_text, embedder) == []
    assert embedder.calls == 0


def test_extract_trend_keywords_short_single_sentence_fast_path_skips_embedding() -> (
    None
):
    embedder = _FakeEmbeddingGenerator()

    result = extract_trend_keywords("  AI coding agents in production  ", embedder)

    assert result == ["AI coding agents in production"]
    assert embedder.calls == 0


def test_extract_trend_keywords_ranks_semantically_suppresses_overlaps_and_sanitizes_unicode() -> (
    None
):
    draft = (
        f"Most teams deploying {to_unicode_bold('coding agents')} in production "
        "struggle without context engineering.\n"
        "When evals are missing, silent regressions break automated workflows."
    )
    embedder = _FakeEmbeddingGenerator(
        doc_vector=[1.0, 0.0],
        phrase_vectors={
            "coding agents": [1.0, 0.0],
            "coding": [0.99, 0.14],
            "agents": [0.98, 0.20],
            "context engineering": [0.90, 0.44],
            "context": [0.85, 0.53],
            "evals": [0.70, 0.71],
            "automated workflows": [0.50, 0.87],
        },
        default_vector=[0.0, 1.0],
    )

    top_three = extract_trend_keywords(draft, embedder, max_keywords=3)
    top_two = extract_trend_keywords(draft, embedder, max_keywords=2)

    assert top_three == ["coding agents", "context engineering", "evals"]
    assert top_two == ["coding agents", "context engineering"]
    assert embedder.calls == 2


def test_extract_trend_keywords_overlap_uses_tokens_not_substrings() -> None:
    draft = (
        "Modern AI agents improve model training pipelines.\n"
        "Teams building reliable workflows keep domain benchmarks fresh."
    )
    embedder = _FakeEmbeddingGenerator(
        doc_vector=[1.0, 0.0],
        phrase_vectors={
            "ai": [1.0, 0.0],
            "ai agents": [0.99, 0.14],
            "training": [0.90, 0.44],
            "domain": [0.80, 0.60],
        },
        default_vector=[0.0, 1.0],
    )

    result = extract_trend_keywords(draft, embedder, max_keywords=3)

    assert result == ["ai", "training", "domain"]
    assert embedder.calls == 1


@pytest.mark.parametrize(
    ("keywords", "expected"),
    [
        ([], ""),
        (["", "   "], ""),
        (["AI coding agents"], "AI coding agents"),
        (["  AI coding agents  ", "ai coding agents"], "AI coding agents"),
        (
            [
                "coding agents",
                "context engineering",
                "Coding Agents",
                "evals",
                "  ",
            ],
            '("coding agents" OR "context engineering" OR evals)',
        ),
    ],
)
def test_build_search_query_formats_and_deduplicates_operators(
    keywords: list[str], expected: str
) -> None:
    assert build_search_query(keywords) == expected
