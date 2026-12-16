from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

import pytest

from linkedin_idea_to_post.config import AppConfig, DraftingSettings
from linkedin_idea_to_post.domain.drafting import (
    Draft,
    DraftContext,
    KnowledgeSelection,
    KnowledgeStance,
    VoiceSelection,
    VoiceTuning,
)
from linkedin_idea_to_post.domain.post import Post, PostOrigin, PostStatus
from linkedin_idea_to_post.ui.gui.draft_history_state import (
    DEFAULT_MAX_HISTORY,
    DraftHistoryState,
)


def _make_post(idx: int, *, body: str = "Post body") -> Post:
    return Post(
        id=UUID(int=idx),
        url=None,
        body=body,
        hashtags=set(),
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
        updated_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
    )


def _make_draft(content: str = "Generated draft") -> Draft:
    return Draft(
        idea="My idea",
        generated_content=content,
    )


def test_draft_history_state_and_save_preparation() -> None:
    state = DraftHistoryState()
    assert state.max_history == DEFAULT_MAX_HISTORY

    p1 = _make_post(1, body="Voice 1")
    p2 = _make_post(2, body="Knowledge 2")
    for i in range(DEFAULT_MAX_HISTORY + 1):
        ctx = DraftContext(
            relevant_posts={p1.id: p1, p2.id: p2} if i == 1 else {},
            voice_selections=(
                [VoiceSelection(post_id=p1.id, tuning=VoiceTuning.MORE_CONCISE)]
                if i == 1
                else []
            ),
            knowledge_selections=(
                [KnowledgeSelection(post_id=p2.id, stance=KnowledgeStance.CONTRARY)]
                if i == 1
                else []
            ),
            target_word_count=100 + i,
        )
        state.record_draft(_make_draft(f"Draft {i}"), ctx)

    # 11th draft drops the 1st (Draft 0)
    assert len(state.history) == DEFAULT_MAX_HISTORY
    assert state.history[0].draft.generated_content == "Draft 1"
    assert state.active == DEFAULT_MAX_HISTORY - 1

    # Selecting index 0 (Draft 1) preserves active edits and returns its saved context
    entry_0 = state.select_history(0, "Edited latest")
    assert entry_0.text == "Draft 1"
    assert state.history[-1].text == "Edited latest"
    assert entry_0.context.target_word_count == 101

    assert "AI_DRAFT" in state.active_status_text("Draft 1")
    assert "AI_EDIT" in state.active_status_text("Modified Draft 1")

    prepared = state.prepare_post_for_save("Modified Draft 1", PostStatus.DRAFT)
    assert prepared is not None
    post, label = prepared
    assert post.origin == PostOrigin.AI_EDIT
    assert post.status == PostStatus.DRAFT
    assert label == "AI_EDIT · DRAFT"

    state.mark_active_saved(label)
    assert label in state.active_status_text("Modified Draft 1")

    with pytest.raises(ValueError, match="cannot be empty"):
        state.prepare_post_for_save("   ", PostStatus.DRAFT)


def test_draft_history_state_custom_limit() -> None:
    state = DraftHistoryState(max_history=3)
    for i in range(4):
        state.record_draft(
            _make_draft(f"Draft {i}"), DraftContext(target_word_count=200)
        )

    assert [e.draft.generated_content for e in state.history] == [
        "Draft 1",
        "Draft 2",
        "Draft 3",
    ]


def test_draft_history_state_sync_config_updates_cap_without_dropping_existing() -> (
    None
):
    state = DraftHistoryState(max_history=5)
    for i in range(4):
        state.record_draft(
            _make_draft(f"Draft {i}"), DraftContext(target_word_count=200)
        )
    state.select_history(1, "Draft 3")
    state.sync_active_text("Edited Draft 1")

    cfg = AppConfig(drafting=DraftingSettings(draft_history_limit=2))
    state.sync_config(cfg)

    # Lowering cap does not discard active draft or existing entries mid-edit
    assert state.max_history == 2
    assert len(state.history) == 4
    assert state.active == 1
    assert state.history[state.active].text == "Edited Draft 1"

    # Recording a new draft afterwards enforces the updated cap
    state.record_draft(_make_draft("Draft 4"), DraftContext(target_word_count=200))
    assert [e.draft.generated_content for e in state.history] == [
        "Draft 3",
        "Draft 4",
    ]
    assert state.active == 1


def test_draft_history_state_mark_entry_saved_targets_captured_entry_after_switch() -> (
    None
):
    state = DraftHistoryState()
    state.record_draft(_make_draft("Draft A"), DraftContext(target_word_count=150))
    state.record_draft(_make_draft("Draft B"), DraftContext(target_word_count=150))

    entry_a = state.select_history(0, "Draft B")
    assert state.current() is entry_a

    # User switches to Draft B while Draft A is still saving asynchronously.
    entry_b = state.select_history(1, "Draft A")
    assert state.current() is entry_b

    state.mark_entry_saved(entry_a, "AI_DRAFT · DRAFT")

    assert entry_a.saved == "AI_DRAFT · DRAFT"
    assert entry_b.saved is None


def test_default_origin_for_text_tracks_history_and_edits() -> None:
    state = DraftHistoryState()
    assert state.default_origin_for_text("Hand-written post") == PostOrigin.HUMAN

    state.record_draft(_make_draft("Generated draft"), DraftContext())
    assert state.default_origin_for_text("  Generated draft  ") == PostOrigin.AI_DRAFT
    assert state.default_origin_for_text("Edited draft") == PostOrigin.AI_EDIT


def test_prepare_post_for_save_honors_explicit_origin_override() -> None:
    state = DraftHistoryState()
    state.record_draft(_make_draft("Generated draft"), DraftContext())

    post, label = state.prepare_post_for_save(
        "Heavily rewritten post #Career",
        PostStatus.PUBLISHED,
        origin=PostOrigin.HUMAN,
    )

    assert post.origin == PostOrigin.HUMAN
    assert post.status == PostStatus.PUBLISHED
    assert post.body == "Heavily rewritten post #Career"
    assert post.hashtags == {"career"}
    assert label == "HUMAN · PUBLISHED"


def test_prepare_post_for_save_supports_manual_text_without_history() -> None:
    state = DraftHistoryState()

    post, label = state.prepare_post_for_save(
        "Written directly in the editor #Python #AI",
        PostStatus.PUBLISHED,
    )

    assert post.origin == PostOrigin.HUMAN
    assert post.status == PostStatus.PUBLISHED
    assert post.body == "Written directly in the editor #Python #AI"
    assert post.word_count == 7
    assert post.hashtags == {"python", "ai"}
    assert label == "HUMAN · PUBLISHED"

    with pytest.raises(ValueError, match="cannot be empty"):
        state.prepare_post_for_save("   ", PostStatus.DRAFT)
