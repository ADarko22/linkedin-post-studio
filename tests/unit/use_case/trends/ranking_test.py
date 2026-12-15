from __future__ import annotations

from collections.abc import Sequence

import pytest

from linkedin_idea_to_post.domain.embedding import TextEmbedding
from linkedin_idea_to_post.domain.post import Post, PostEmbedding
from linkedin_idea_to_post.domain.trends import TrendItem
from linkedin_idea_to_post.use_case.trends.ranking import rank_trends_by_relevance


class _FakeEmbeddingGenerator:
    def __init__(self, vectors_by_marker: dict[str, list[float]]) -> None:
        self._vectors = vectors_by_marker
        self.calls: list[list[str]] = []

    def generate(self, post: Post) -> PostEmbedding:
        raise NotImplementedError

    def embed_text(self, text: str) -> TextEmbedding:
        raise NotImplementedError

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        batch = list(texts)
        self.calls.append(batch)
        return [self._embed(text) for text in batch]

    def _embed(self, text: str) -> TextEmbedding:
        for marker, vector in self._vectors.items():
            if marker in text:
                return TextEmbedding(
                    vector=vector,
                    embedding_model="fake",
                    dimensions=len(vector),
                )
        return TextEmbedding(vector=[0.0, 1.0], embedding_model="fake", dimensions=2)


def _trend(title: str, summary: str = "") -> TrendItem:
    return TrendItem(
        title=title,
        url=f"https://example.com/{title.lower().replace(' ', '-')}",
        summary=summary,
        source_name="Example",
    )


def test_rank_trends_by_relevance_orders_by_descending_similarity_and_preserves_ties() -> (
    None
):
    low = _trend("Quarterly snacks report", "Office catering updates.")
    tie_first = _trend("Agent context guide", "Managing prompts cleanly.")
    high = _trend("Coding agents in production", "Reliable eval loops for agents.")
    tie_second = _trend("Workflow orchestration", "Structured tool calling.")
    embedder = _FakeEmbeddingGenerator(
        {
            "coding agents": [1.0, 0.0],
            "Coding agents in production": [1.0, 0.0],
            "Agent context guide": [0.8, 0.6],
            "Workflow orchestration": [0.8, 0.6],
            "Quarterly snacks report": [0.0, 1.0],
        }
    )

    ranked = rank_trends_by_relevance(
        [low, tie_first, high, tie_second],
        "coding agents",
        embedder,
    )

    assert ranked == [high, tie_first, tie_second, low]
    assert len(embedder.calls) == 1
    assert len(embedder.calls[0]) == 5


@pytest.mark.parametrize(
    ("items", "query"),
    [
        ((), "coding agents"),
        ((_trend("Only item"),), "coding agents"),
        ((_trend("First"), _trend("Second")), ""),
        ((_trend("First"), _trend("Second")), "   \n\t "),
    ],
)
def test_rank_trends_by_relevance_fast_path_skips_embedding(
    items: tuple[TrendItem, ...], query: str
) -> None:
    embedder = _FakeEmbeddingGenerator({})

    result = rank_trends_by_relevance(items, query, embedder)

    assert isinstance(result, list)
    assert result == list(items)
    assert embedder.calls == []
