from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import pytest

from linkedin_idea_to_post.domain.embedding import TextEmbedding
from linkedin_idea_to_post.domain.post import (
    Post,
    PostEmbedding,
    PostOrigin,
    PostStatus,
    ScoredPost,
)
from linkedin_idea_to_post.domain.retrieval import (
    FullTextPostSearchQuery,
    VectorPostSearchQuery,
)
from linkedin_idea_to_post.use_case.drafting.draft_context_service import (
    DraftContextService,
)


@dataclass(frozen=True)
class _StubDraftingSettings:
    voice_examples_count: int
    knowledge_examples_count: int


class _StubEmbeddingGenerator:
    def generate(self, post: Post) -> PostEmbedding:
        now = datetime(2026, 3, 1, tzinfo=UTC)
        return PostEmbedding(
            post_id=post.id,
            embedding_model="stub",
            dimensions=2,
            vector=[0.1, 0.2],
            created_at=now,
            updated_at=now,
        )

    def embed_text(self, text: str) -> TextEmbedding:
        return TextEmbedding(
            vector=[0.1, 0.2],
            embedding_model="stub",
            dimensions=2,
        )

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        return [self.embed_text(text) for text in texts]


class _StubRetriever:
    def __init__(
        self,
        *,
        fts_posts: list[Post] | None = None,
        semantic_posts: list[Post] | None = None,
    ) -> None:
        self._fts_posts = fts_posts or []
        self._semantic_posts = semantic_posts or []
        self.recorded_fts_queries: list[FullTextPostSearchQuery] = []
        self.recorded_vec_queries: list[VectorPostSearchQuery] = []

    def full_text_search(self, query: FullTextPostSearchQuery) -> list[ScoredPost]:
        self.recorded_fts_queries.append(query)
        return self._filter(self._fts_posts, query.statuses, query.origins, query.limit)

    def semantic_search(self, query: VectorPostSearchQuery) -> list[ScoredPost]:
        self.recorded_vec_queries.append(query)
        return self._filter(
            self._semantic_posts, query.statuses, query.origins, query.limit
        )

    @staticmethod
    def _filter(
        posts: list[Post],
        statuses: list[PostStatus],
        origins: list[PostOrigin],
        limit: int,
    ) -> list[ScoredPost]:
        matched = [
            ScoredPost(post=p, score=1.0)
            for p in posts
            if (not statuses or p.status in statuses)
            and (not origins or p.origin in origins)
        ]
        return matched[:limit] if limit >= 0 else []


def _post(idx: int, *, origin: PostOrigin, status: PostStatus, words: int) -> Post:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    return Post(
        id=UUID(int=idx),
        url=None,
        body="word " * words,
        hashtags=set(),
        origin=origin,
        status=status,
        word_count=words,
        created_at=now,
        updated_at=now,
    )


def test_create_context_with_protocol_settings_and_zero_target_word_count() -> None:
    human_pub = _post(1, origin=PostOrigin.HUMAN, status=PostStatus.PUBLISHED, words=20)
    ai_pub = _post(2, origin=PostOrigin.AI_EDIT, status=PostStatus.PUBLISHED, words=50)
    human_draft = _post(3, origin=PostOrigin.HUMAN, status=PostStatus.DRAFT, words=30)

    retriever = _StubRetriever(
        fts_posts=[human_pub, ai_pub, human_draft],
        semantic_posts=[human_pub, ai_pub, human_draft],
    )
    service = DraftContextService(
        settings=_StubDraftingSettings(
            voice_examples_count=1, knowledge_examples_count=2
        ),
        embedding_generator=_StubEmbeddingGenerator(),
        retriever=retriever,
    )

    context = service.create_context("Clean architecture", target_word_count=0)

    assert [sel.post_id for sel in context.voice_selections] == [human_pub.id]
    assert {sel.post_id for sel in context.knowledge_selections} == {
        human_pub.id,
        ai_pub.id,
    }
    assert human_draft.id not in context.relevant_posts
    assert context.target_word_count == 0
    assert retriever.recorded_fts_queries[0].origins == [PostOrigin.HUMAN]
    assert retriever.recorded_fts_queries[0].statuses == [PostStatus.PUBLISHED]
    assert retriever.recorded_fts_queries[0].limit == 2
    assert retriever.recorded_vec_queries[0].limit == 2
    assert retriever.recorded_fts_queries[1].origins == []
    assert retriever.recorded_fts_queries[1].limit == 4
    assert retriever.recorded_vec_queries[1].limit == 4


def test_create_context_reranks_voice_by_word_count_and_fuses_knowledge() -> None:
    long_human = _post(
        1, origin=PostOrigin.HUMAN, status=PostStatus.PUBLISHED, words=400
    )
    near_human = _post(
        2, origin=PostOrigin.HUMAN, status=PostStatus.PUBLISHED, words=105
    )
    shared_ai = _post(
        3, origin=PostOrigin.AI_EDIT, status=PostStatus.PUBLISHED, words=100
    )

    # long_human ranks higher in raw retrieval, but near_human matches target_word_count=100
    retriever = _StubRetriever(
        fts_posts=[long_human, near_human, shared_ai],
        semantic_posts=[shared_ai, long_human, near_human],
    )
    service = DraftContextService(
        settings=_StubDraftingSettings(
            voice_examples_count=1, knowledge_examples_count=2
        ),
        embedding_generator=_StubEmbeddingGenerator(),
        retriever=retriever,
    )

    context = service.create_context("Clean architecture", target_word_count=100)

    assert [sel.post_id for sel in context.voice_selections] == [near_human.id]
    assert [sel.post_id for sel in context.knowledge_selections] == [
        long_human.id,
        shared_ai.id,
    ]
    assert set(context.relevant_posts.keys()) == {
        near_human.id,
        long_human.id,
        shared_ai.id,
    }


@pytest.mark.parametrize("limit", [0, -2])
def test_create_context_skips_retrieval_when_limits_non_positive(limit: int) -> None:
    retriever = _StubRetriever(
        fts_posts=[
            _post(1, origin=PostOrigin.HUMAN, status=PostStatus.PUBLISHED, words=10)
        ]
    )
    service = DraftContextService(
        settings=_StubDraftingSettings(
            voice_examples_count=limit, knowledge_examples_count=limit
        ),
        embedding_generator=_StubEmbeddingGenerator(),
        retriever=retriever,
    )

    context = service.create_context("Clean architecture", target_word_count=100)

    assert context.voice_selections == []
    assert context.knowledge_selections == []
    assert context.relevant_posts == {}
    assert retriever.recorded_fts_queries == []
    assert retriever.recorded_vec_queries == []


def test_create_context_handles_empty_retrieval() -> None:
    retriever = _StubRetriever()
    service = DraftContextService(
        settings=_StubDraftingSettings(
            voice_examples_count=3, knowledge_examples_count=5
        ),
        embedding_generator=_StubEmbeddingGenerator(),
        retriever=retriever,
    )

    context = service.create_context("Empty DB")
    assert context.voice_selections == []
    assert context.knowledge_selections == []
    assert context.relevant_posts == {}
