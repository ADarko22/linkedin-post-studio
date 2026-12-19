from uuid import UUID

import pytest

from linkedin_post_studio.use_case.drafting.ranking import (
    reciprocal_rank_fusion,
    rerank_by_word_count_proximity,
)

uuid1 = UUID(int=1)
uuid2 = UUID(int=2)
uuid3 = UUID(int=3)
uuid4 = UUID(int=4)


@pytest.mark.parametrize(
    "semantic_ranked_uuids,fts_ranked_uuids,semantic_weight,fts_weight,expected_ranked_uuids",
    [
        # fair weights prefer uuids present in both ranks
        ([uuid1, uuid2, uuid3], [uuid2, uuid4], 1.0, 1.0, [uuid2, uuid1, uuid4, uuid3]),
        ([uuid1, uuid2, uuid3], [uuid2, uuid4], 1.0, 0.7, [uuid2, uuid1, uuid3, uuid4]),
        # unfair weights prefer one rank over the other
        (
            [uuid1, uuid2, uuid3],
            [uuid4, uuid3, uuid2, uuid1],
            1.0,
            0.1,
            [uuid1, uuid2, uuid3, uuid4],
        ),
        (
            [uuid1, uuid2, uuid3],
            [uuid4, uuid3, uuid2, uuid1],
            0.01,
            1.0,
            [uuid4, uuid3, uuid2, uuid1],
        ),
    ],
)
def test_reciprocal_rank_fusion(
    semantic_ranked_uuids: list[UUID],
    fts_ranked_uuids: list[UUID],
    semantic_weight: float,
    fts_weight: float,
    expected_ranked_uuids: list[UUID],
) -> None:
    rrf_scored_uuids = reciprocal_rank_fusion(
        semantic_ranked_ids=semantic_ranked_uuids,
        fts_ranked_ids=fts_ranked_uuids,
        semantic_weight=semantic_weight,
        fts_weight=fts_weight,
    )
    rrf_uuids = [uuid for uuid, _ in rrf_scored_uuids]
    assert rrf_uuids == expected_ranked_uuids


def test_reciprocal_rank_fusion_empty_inputs() -> None:
    assert reciprocal_rank_fusion([], []) == []


@pytest.mark.parametrize(
    "scored_ids,word_count_by_id,target_word_count,expected_scored_ids",
    [
        # same word count doesn't change ranking but can change scores
        (
            [(uuid1, 0.9), (uuid2, 0.5)],
            {uuid1: 10, uuid2: 10},
            10,
            [(uuid1, 0.9), (uuid2, 0.5)],
        ),
        (
            [(uuid1, 0.9), (uuid2, 0.5)],
            {uuid1: 5, uuid2: 5},
            10,
            [(uuid1, 0.6), (uuid2, 0.3333333333333333)],
        ),
        # different word count changes scores and can change ranking
        (
            [(uuid1, 0.9), (uuid2, 0.5)],
            {uuid1: 5, uuid2: 10},
            10,
            [(uuid1, 0.6), (uuid2, 0.5)],
        ),
        (
            [(uuid1, 0.9), (uuid2, 0.5)],
            {uuid1: 100, uuid2: 10},
            10,
            [(uuid2, 0.5), (uuid1, 0.09000000000000001)],
        ),
    ],
)
def test_rerank_by_word_count_proximity(
    scored_ids: list[tuple[UUID, float]],
    word_count_by_id: dict[UUID, int],
    target_word_count: int,
    expected_scored_ids: list[tuple[UUID, float]],
) -> None:
    reranked_scored_ids = rerank_by_word_count_proximity(
        scored_ids=scored_ids,
        word_count_by_id=word_count_by_id,
        target_word_count=target_word_count,
    )
    assert [post_id for post_id, _ in reranked_scored_ids] == [
        post_id for post_id, _ in expected_scored_ids
    ]
    assert [score for _, score in reranked_scored_ids] == pytest.approx(
        [score for _, score in expected_scored_ids]
    )


def test_rerank_by_word_count_proximity_zero_word_count_uses_half_factor() -> None:
    reranked = rerank_by_word_count_proximity(
        scored_ids=[(uuid1, 0.8)],
        word_count_by_id={uuid1: 0},
        target_word_count=100,
    )
    assert reranked[0][0] == uuid1
    assert reranked[0][1] == pytest.approx(0.4)


@pytest.mark.parametrize("target_word_count", [0, -10])
def test_rerank_by_word_count_proximity_handles_non_positive_target(
    target_word_count: int,
) -> None:
    scored = [(uuid1, 0.9), (uuid2, 0.5)]
    assert (
        rerank_by_word_count_proximity(
            scored_ids=scored,
            word_count_by_id={uuid1: 120, uuid2: 10},
            target_word_count=target_word_count,
        )
        == scored
    )


def test_rerank_by_word_count_proximity_empty_inputs() -> None:
    assert rerank_by_word_count_proximity([], {}, 100) == []


def test_rerank_by_word_count_proximity_defaults_missing_word_count_to_neutral() -> (
    None
):
    reranked = rerank_by_word_count_proximity(
        scored_ids=[(uuid1, 0.8), (uuid2, 0.5)],
        word_count_by_id={uuid1: 200},
        target_word_count=100,
    )
    assert [post_id for post_id, _ in reranked] == [uuid2, uuid1]
    assert [score for _, score in reranked] == pytest.approx([0.5, 0.4])
