from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from uuid import UUID

import pytest

from linkedin_post_studio.config import AppConfig, DraftingSettings
from linkedin_post_studio.domain.drafting import (
    Draft,
    DraftContext,
    KnowledgeSelection,
    KnowledgeStance,
    VoiceSelection,
    VoiceTuning,
)
from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus
from linkedin_post_studio.domain.trends import TrendItem, TrendSource
from linkedin_post_studio.ui.gui import draft_context_state
from linkedin_post_studio.ui.gui.draft_context_state import (
    DEFAULT_CONTEXT_SECTIONS,
    KNOWLEDGE_STANCE_OPTIONS,
    VOICE_TUNING_OPTIONS,
    ContextItem,
    ContextModeOption,
    ContextSectionSpec,
    DraftContextState,
    GuiDraftSession,
    TrendKeyword,
    filter_search_matches,
    mode_option_for_item,
    mode_options_for_role,
    section_for_id,
    set_item_mode,
    trend_area_selector_options,
)


def _make_post(
    idx: int, *, body: str = "Post body", hashtags: set[str] | None = None
) -> Post:
    return Post(
        id=UUID(int=idx),
        url=None,
        body=body,
        hashtags=hashtags if hashtags is not None else set(),
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
        updated_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
    )


def _make_trend(
    idx: int,
    *,
    url: str | None = None,
    title: str | None = None,
    source_name: str = "Source",
) -> TrendItem:
    return TrendItem(
        title=title or f"Trend {idx}",
        url=url if url is not None else f"https://example.com/trend-{idx}",
        summary=f"Summary {idx}",
        source_name=source_name,
        published_at="2026-04-01",
    )


def test_draft_context_state_manual_add_and_limits() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    p1, p2 = _make_post(1), _make_post(2)

    assert state.add_manual(p1, "voice") is True
    assert state.selected_count("voice") == 1
    assert state.add_manual(p2, "voice") is False
    assert state.selected_count("voice") == 1
    assert len(state.voice) == 2

    # Cannot toggle second item while limit is reached
    assert state.toggle_selection(state.voice[1], True) is False
    # Removing first frees a slot
    state.remove_item(state.voice[0])
    assert state.toggle_selection(state.voice[0], True) is True


def test_draft_context_state_merge_auto_preserves_manual_and_leaves_auto_unselected() -> (
    None
):
    state = DraftContextState(voice_limit=2, knowledge_limit=1)
    manual_post = _make_post(1, body="Manual")
    auto_1 = _make_post(2, body="Auto 1")
    auto_2 = _make_post(3, body="Auto 2")

    state.add_manual(manual_post, "voice")
    ctx = DraftContext(
        relevant_posts={
            manual_post.id: manual_post,
            auto_1.id: auto_1,
            auto_2.id: auto_2,
        },
        voice_selections=[
            VoiceSelection(post_id=manual_post.id, tuning=VoiceTuning.PUNCHY_HOOK_ONLY),
            VoiceSelection(post_id=auto_1.id, tuning=VoiceTuning.MORE_CONCISE),
            VoiceSelection(post_id=auto_2.id, tuning=VoiceTuning.MATCH_STYLE),
        ],
        knowledge_selections=[
            KnowledgeSelection(post_id=auto_1.id, stance=KnowledgeStance.SUPPORTIVE),
        ],
    )

    state.merge_auto(ctx)
    assert [x.post.id for x in state.voice] == [manual_post.id, auto_1.id, auto_2.id]
    assert [x.selected for x in state.voice] == [True, False, False]
    assert state.voice[1].tuning == VoiceTuning.MORE_CONCISE
    assert len(state.knowledge) == 1
    assert state.knowledge[0].selected is False
    assert state.knowledge[0].stance == KnowledgeStance.SUPPORTIVE

    built = state.build_draft_context(target_word_count=250)
    assert built.target_word_count == 250
    assert [s.post_id for s in built.voice_selections] == [manual_post.id]
    assert built.knowledge_selections == []


def test_draft_context_state_merge_auto_preserves_selected_auto_items_and_replaces_unselected() -> (
    None
):
    state = DraftContextState(voice_limit=3, knowledge_limit=3)
    v_kept_absent = _make_post(1, body="Voice kept absent")
    v_kept_reappear = _make_post(2, body="Voice kept reappear")
    v_dropped = _make_post(3, body="Voice unselected")
    v_fresh = _make_post(4, body="Voice fresh")

    k_kept_absent = _make_post(5, body="Knowledge kept absent")
    k_kept_reappear = _make_post(6, body="Knowledge kept reappear")
    k_dropped = _make_post(7, body="Knowledge unselected")
    k_fresh = _make_post(8, body="Knowledge fresh")

    first_ctx = DraftContext(
        relevant_posts={
            p.id: p
            for p in (
                v_kept_absent,
                v_kept_reappear,
                v_dropped,
                k_kept_absent,
                k_kept_reappear,
                k_dropped,
            )
        },
        voice_selections=[
            VoiceSelection(post_id=v_kept_absent.id, tuning=VoiceTuning.MATCH_STYLE),
            VoiceSelection(post_id=v_kept_reappear.id, tuning=VoiceTuning.MATCH_STYLE),
            VoiceSelection(post_id=v_dropped.id, tuning=VoiceTuning.MATCH_STYLE),
        ],
        knowledge_selections=[
            KnowledgeSelection(
                post_id=k_kept_absent.id, stance=KnowledgeStance.NEUTRAL
            ),
            KnowledgeSelection(
                post_id=k_kept_reappear.id, stance=KnowledgeStance.NEUTRAL
            ),
            KnowledgeSelection(post_id=k_dropped.id, stance=KnowledgeStance.NEUTRAL),
        ],
    )
    state.merge_auto(first_ctx)

    assert state.toggle_selection(state.voice[0], True) is True
    assert state.toggle_selection(state.voice[1], True) is True
    set_item_mode(state.voice[0], VoiceTuning.MORE_CONCISE.value)
    set_item_mode(state.voice[1], VoiceTuning.PUNCHY_HOOK_ONLY.value)

    assert state.toggle_selection(state.knowledge[0], True) is True
    assert state.toggle_selection(state.knowledge[1], True) is True
    set_item_mode(state.knowledge[0], KnowledgeStance.CONTRARY.value)
    set_item_mode(state.knowledge[1], KnowledgeStance.EVOLVED_VIEW.value)

    second_ctx = DraftContext(
        relevant_posts={
            p.id: p for p in (v_kept_reappear, v_fresh, k_kept_reappear, k_fresh)
        },
        voice_selections=[
            VoiceSelection(
                post_id=v_kept_reappear.id, tuning=VoiceTuning.MORE_EXPANDED
            ),
            VoiceSelection(post_id=v_fresh.id, tuning=VoiceTuning.MORE_CONCISE),
        ],
        knowledge_selections=[
            KnowledgeSelection(
                post_id=k_kept_reappear.id, stance=KnowledgeStance.SUPPORTIVE
            ),
            KnowledgeSelection(post_id=k_fresh.id, stance=KnowledgeStance.SUPPORTIVE),
        ],
    )
    state.merge_auto(second_ctx)

    assert [(x.post.id, x.selected, x.tuning) for x in state.voice] == [
        (v_kept_absent.id, True, VoiceTuning.MORE_CONCISE),
        (v_kept_reappear.id, True, VoiceTuning.PUNCHY_HOOK_ONLY),
        (v_fresh.id, False, VoiceTuning.MORE_CONCISE),
    ]
    assert [(x.post.id, x.selected, x.stance) for x in state.knowledge] == [
        (k_kept_absent.id, True, KnowledgeStance.CONTRARY),
        (k_kept_reappear.id, True, KnowledgeStance.EVOLVED_VIEW),
        (k_fresh.id, False, KnowledgeStance.SUPPORTIVE),
    ]


def test_draft_context_state_restore_context() -> None:
    state = DraftContextState(voice_limit=2, knowledge_limit=2)
    p1 = _make_post(1, body="Voice 1")
    p2 = _make_post(2, body="Knowledge 2")
    ctx = DraftContext(
        relevant_posts={p1.id: p1, p2.id: p2},
        voice_selections=[
            VoiceSelection(post_id=p1.id, tuning=VoiceTuning.MORE_CONCISE)
        ],
        knowledge_selections=[
            KnowledgeSelection(post_id=p2.id, stance=KnowledgeStance.CONTRARY)
        ],
        target_word_count=150,
    )

    state.restore_context(ctx)
    assert [x.post.id for x in state.voice] == [p1.id]
    assert state.voice[0].tuning == VoiceTuning.MORE_CONCISE
    assert [x.post.id for x in state.knowledge] == [p2.id]
    assert state.knowledge[0].stance == KnowledgeStance.CONTRARY


def test_draft_context_state_restore_context_respects_lowered_limits() -> None:
    p1, p2, p3, p4 = _make_post(1), _make_post(2), _make_post(3), _make_post(4)
    older_ctx = DraftContext(
        relevant_posts={p1.id: p1, p2.id: p2, p3.id: p3, p4.id: p4},
        voice_selections=[
            VoiceSelection(post_id=p1.id, tuning=VoiceTuning.MATCH_STYLE),
            VoiceSelection(post_id=p2.id, tuning=VoiceTuning.MORE_CONCISE),
        ],
        knowledge_selections=[
            KnowledgeSelection(post_id=p3.id, stance=KnowledgeStance.SUPPORTIVE),
            KnowledgeSelection(post_id=p4.id, stance=KnowledgeStance.CONTRARY),
        ],
    )
    state = DraftContextState(voice_limit=1, knowledge_limit=0)

    state.restore_context(older_ctx)

    assert [x.selected for x in state.voice] == [True, False]
    assert [x.selected for x in state.knowledge] == [False, False]


def test_filter_search_matches() -> None:
    p1 = _make_post(1, body="Testing nicegui", hashtags={"ui"})
    p2 = _make_post(2, body="Other", hashtags={"python"})
    assert filter_search_matches([p1, p2], "python") == [p2]
    assert filter_search_matches([p1, p2], "") == []


def test_draft_context_state_sync_config_raises_limits_preserving_items() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    p1, p2, p3 = _make_post(1), _make_post(2), _make_post(3)
    assert state.add_manual(p1, "voice") is True
    assert state.add_manual(p2, "voice") is False
    assert state.add_manual(p3, "knowledge") is True

    cfg = AppConfig(
        drafting=DraftingSettings(voice_examples_count=3, knowledge_examples_count=2)
    )
    state.sync_config(cfg)

    assert state.voice_limit == 3
    assert state.knowledge_limit == 2
    assert [x.post.id for x in state.voice] == [p1.id, p2.id]
    assert [x.selected for x in state.voice] == [True, False]
    assert [x.post.id for x in state.knowledge] == [p3.id]
    assert [x.selected for x in state.knowledge] == [True]
    # Raised limit now allows selecting the previously unselected item
    assert state.toggle_selection(state.voice[1], True) is True


def test_draft_context_state_sync_config_lowers_limits_unchecking_from_tail() -> None:
    state = DraftContextState(voice_limit=4, knowledge_limit=2)
    v1, v2, v3, v4 = _make_post(1), _make_post(2), _make_post(3), _make_post(4)
    k1, k2 = _make_post(5), _make_post(6)
    for post in (v1, v2, v3, v4):
        state.add_manual(post, "voice")
    state.toggle_selection(state.voice[1], False)  # [True, False, True, True]
    for post in (k1, k2):
        state.add_manual(post, "knowledge")

    cfg = AppConfig(
        drafting=DraftingSettings(voice_examples_count=2, knowledge_examples_count=0)
    )
    state.sync_config(cfg)

    assert state.voice_limit == 2
    assert state.knowledge_limit == 0
    assert [x.post.id for x in state.voice] == [v1.id, v2.id, v3.id, v4.id]
    assert [x.selected for x in state.voice] == [True, False, True, False]
    assert [x.post.id for x in state.knowledge] == [k1.id, k2.id]
    assert [x.selected for x in state.knowledge] == [False, False]


def test_mode_option_registries_cover_enums_and_are_immutable() -> None:
    assert isinstance(VOICE_TUNING_OPTIONS, MappingProxyType)
    assert isinstance(KNOWLEDGE_STANCE_OPTIONS, MappingProxyType)

    assert set(VOICE_TUNING_OPTIONS) == set(VoiceTuning)
    for tuning, option in VOICE_TUNING_OPTIONS.items():
        assert isinstance(option, ContextModeOption)
        assert option.value == tuning.value
        assert option.label.strip()
        assert option.description.strip()
        assert option.icon.strip()

    assert set(KNOWLEDGE_STANCE_OPTIONS) == set(KnowledgeStance)
    for stance, option in KNOWLEDGE_STANCE_OPTIONS.items():
        assert isinstance(option, ContextModeOption)
        assert option.value == stance.value
        assert option.label.strip()
        assert option.description.strip()
        assert option.icon.strip()

    voice_default = VOICE_TUNING_OPTIONS[VoiceTuning.MATCH_STYLE]
    knowledge_default = KNOWLEDGE_STANCE_OPTIONS[KnowledgeStance.NEUTRAL]
    with pytest.raises(TypeError):
        VOICE_TUNING_OPTIONS[VoiceTuning.MATCH_STYLE] = voice_default  # type: ignore[index]
    with pytest.raises(TypeError):
        KNOWLEDGE_STANCE_OPTIONS[KnowledgeStance.NEUTRAL] = knowledge_default  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        voice_default.label = "mutated"  # type: ignore[misc]


def test_mode_helpers_for_voice_and_knowledge_items() -> None:
    voice_opts = mode_options_for_role("voice")
    knowledge_opts = mode_options_for_role("knowledge")
    assert isinstance(voice_opts, tuple)
    assert isinstance(knowledge_opts, tuple)
    assert [opt.value for opt in voice_opts] == [t.value for t in VoiceTuning]
    assert [opt.value for opt in knowledge_opts] == [s.value for s in KnowledgeStance]

    voice_item = ContextItem(
        post=_make_post(1), role="voice", source="manual", selected=True
    )
    knowledge_item = ContextItem(
        post=_make_post(2), role="knowledge", source="manual", selected=True
    )

    assert (
        mode_option_for_item(voice_item)
        == VOICE_TUNING_OPTIONS[VoiceTuning.MATCH_STYLE]
    )
    assert (
        mode_option_for_item(knowledge_item)
        == KNOWLEDGE_STANCE_OPTIONS[KnowledgeStance.NEUTRAL]
    )

    updated_voice = set_item_mode(voice_item, VoiceTuning.PUNCHY_HOOK_ONLY.value)
    assert voice_item.tuning == VoiceTuning.PUNCHY_HOOK_ONLY
    assert updated_voice == VOICE_TUNING_OPTIONS[VoiceTuning.PUNCHY_HOOK_ONLY]
    assert mode_option_for_item(voice_item) == updated_voice

    updated_knowledge = set_item_mode(knowledge_item, KnowledgeStance.CONTRARY.value)
    assert knowledge_item.stance == KnowledgeStance.CONTRARY
    assert updated_knowledge == KNOWLEDGE_STANCE_OPTIONS[KnowledgeStance.CONTRARY]
    assert mode_option_for_item(knowledge_item) == updated_knowledge

    with pytest.raises(ValueError):
        set_item_mode(voice_item, "NOT_A_TUNING")
    with pytest.raises(ValueError):
        set_item_mode(voice_item, KnowledgeStance.SUPPORTIVE.value)
    assert voice_item.tuning == VoiceTuning.PUNCHY_HOOK_ONLY

    with pytest.raises(ValueError):
        set_item_mode(knowledge_item, "NOT_A_STANCE")
    with pytest.raises(ValueError):
        set_item_mode(knowledge_item, VoiceTuning.MATCH_STYLE.value)
    assert knowledge_item.stance == KnowledgeStance.CONTRARY


def test_context_section_registry_and_lookups() -> None:
    assert isinstance(DEFAULT_CONTEXT_SECTIONS, tuple)
    ids = [spec.id for spec in DEFAULT_CONTEXT_SECTIONS]
    assert len(ids) == len(set(ids))
    assert set(ids) >= {"voice", "knowledge", "trends"}

    for spec in DEFAULT_CONTEXT_SECTIONS:
        assert isinstance(spec, ContextSectionSpec)
        if spec.kind == "archive_role":
            assert spec.role is not None
            assert spec.empty_title.strip()
            assert spec.empty_hint.strip()
        elif spec.kind == "trends":
            assert spec.role is None

    voice_spec = section_for_id("voice")
    knowledge_spec = section_for_id("knowledge")
    trends_spec = section_for_id("trends")

    assert voice_spec.kind == "archive_role"
    assert voice_spec.role == "voice"
    assert knowledge_spec.kind == "archive_role"
    assert knowledge_spec.role == "knowledge"
    assert trends_spec.kind == "trends"
    assert trends_spec.role is None


def test_draft_context_state_studio_navigation_and_badges() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=0)
    voice_spec = section_for_id("voice")
    knowledge_spec = section_for_id("knowledge")
    trends_spec = section_for_id("trends")

    assert state.active_section == "voice"
    assert state.ensure_actionable_section() == "voice"

    state.select_section("knowledge")
    assert state.active_section == "knowledge"
    assert state.ensure_actionable_section() == "knowledge"

    with pytest.raises(ValueError, match="Unknown context section"):
        state.select_section("unknown")  # type: ignore[arg-type]
    assert state.active_section == "knowledge"

    state.select_section("trends")
    assert state.active_section == "trends"
    assert state.ensure_actionable_section() == "voice"
    assert state.active_section == "voice"

    # Defensive recovery if active_section is ever corrupted externally
    state.active_section = "bogus"  # type: ignore[assignment]
    assert state.ensure_actionable_section() == "voice"
    assert state.active_section == "voice"

    assert state.section_badge_text(voice_spec) == "0/1"
    assert state.section_badge_text(knowledge_spec) == "0/0"
    assert state.section_badge_text(trends_spec) == "0"

    assert state.is_section_at_limit(voice_spec) is False
    assert state.is_section_at_limit(knowledge_spec) is True
    assert state.is_section_at_limit(trends_spec) is False

    p1, p2, p3 = _make_post(1), _make_post(2), _make_post(3)
    assert state.has_any_selection() is False
    assert state.chip_summary() == "0/1 V · 0/0 K · 0 T"

    state.add_manual(p1, "voice")
    state.add_manual(p2, "voice")  # unchecked due to limit=1
    assert state.section_badge_text(voice_spec) == "1/1"
    assert state.is_section_at_limit(voice_spec) is True
    assert state.has_post_in_role(p1.id, "voice") is True
    assert state.has_post_in_role(p2.id, "voice") is True
    assert state.has_post_in_role(p1.id, "knowledge") is False
    assert state.has_any_selection() is True
    assert state.chip_summary() == "1/1 V · 0/0 K · 0 T"

    state.toggle_selection(state.voice[0], False)
    assert state.is_section_at_limit(voice_spec) is False
    assert state.has_any_selection() is False
    assert state.chip_summary() == "0/1 V · 0/0 K · 0 T"

    knowledge_only = DraftContextState(voice_limit=1, knowledge_limit=1)
    knowledge_only.add_manual(p3, "knowledge")
    assert knowledge_only.has_any_selection() is True
    assert knowledge_only.chip_summary() == "0/1 V · 1/1 K · 0 T"


def test_draft_context_state_merge_trend_results_preserves_existing_and_deduplicates_urls() -> (
    None
):
    state = DraftContextState(voice_limit=2, knowledge_limit=2)
    t1 = _make_trend(1, url="https://Example.com/Post-1 ")
    t2 = _make_trend(2, url="https://example.com/post-2")

    state.merge_trend_results([t1, t2])
    assert [(x.item.title, x.selected) for x in state.trends] == [
        ("Trend 1", False),
        ("Trend 2", False),
    ]

    state.toggle_trend(state.trends[0], True)

    t1_dup = _make_trend(10, url="  https://example.com/post-1")
    t3 = _make_trend(3, url="https://example.com/post-3")
    t3_dup = _make_trend(30, url="HTTPS://EXAMPLE.COM/POST-3 ")
    state.merge_trend_results([t1_dup, t3, t3_dup])

    # Unchecked previous results stay preserved alongside selected and new results.
    assert [(x.item.title, x.selected) for x in state.trends] == [
        ("Trend 1", True),
        ("Trend 2", False),
        ("Trend 3", False),
    ]

    # Empty follow-up search must not wipe existing results.
    state.merge_trend_results([])
    assert [x.item.title for x in state.trends] == ["Trend 1", "Trend 2", "Trend 3"]

    state.clear_trends()
    assert state.trends == []


def test_draft_context_state_trend_toggle_remove_and_summary_metrics() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    trends_spec = section_for_id("trends")
    t1, t2 = _make_trend(1), _make_trend(2)

    state.merge_trend_results([t1, t2])
    state.toggle_trend(state.trends[0], True)
    assert state.section_badge_text(trends_spec) == "1"
    assert state.chip_summary() == "0/1 V · 0/1 K · 1 T"
    assert state.has_any_selection() is True

    state.remove_trend(state.trends[0])
    assert [x.item.title for x in state.trends] == ["Trend 2"]
    assert state.section_badge_text(trends_spec) == "0"
    assert state.chip_summary() == "0/1 V · 0/1 K · 0 T"
    assert state.has_any_selection() is False


def test_draft_context_state_merge_auto_preserves_trends() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    t1, t2 = _make_trend(1), _make_trend(2)
    state.merge_trend_results([t1, t2])
    state.toggle_trend(state.trends[0], True)

    p1 = _make_post(1, body="Auto voice")
    ctx = DraftContext(
        relevant_posts={p1.id: p1},
        voice_selections=[VoiceSelection(post_id=p1.id)],
    )
    state.merge_auto(ctx)

    assert [x.post.id for x in state.voice] == [p1.id]
    assert [(x.item.title, x.selected) for x in state.trends] == [
        ("Trend 1", True),
        ("Trend 2", False),
    ]


def test_draft_context_state_trends_build_and_restore_round_trip() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    t1, t2, t3 = _make_trend(1), _make_trend(2), _make_trend(3)
    state.merge_trend_results([t1, t2, t3])
    state.toggle_trend(state.trends[0], True)
    state.toggle_trend(state.trends[2], True)

    built = state.build_draft_context(target_word_count=200)
    assert built.trend_items == [t1, t3]

    restored = DraftContextState(voice_limit=1, knowledge_limit=1)
    restored.merge_trend_results([_make_trend(99)])
    restored.restore_context(built)
    assert [(x.item, x.selected) for x in restored.trends] == [
        (t1, True),
        (t3, True),
    ]
    assert restored.selected_trends_count() == 2
    assert restored.has_any_selection() is True

    restored.restore_context(DraftContext())
    assert restored.trends == []


def test_draft_context_state_trend_keyword_chips_add_remove_and_query() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)

    state.add_trend_keyword("coding agents, Context Engineering, coding agents,  ")
    state.add_trend_keyword("CODING AGENTS")
    state.add_trend_keyword("EU AI Act", category="Politics")
    assert state.trend_keywords == [
        TrendKeyword("coding agents"),
        TrendKeyword("Context Engineering"),
        TrendKeyword("EU AI Act", "Politics"),
    ]
    assert state.trend_keywords_edited is True
    assert (
        state.trend_search_query()
        == "coding agents OR Context Engineering OR EU AI Act"
    )
    assert state.trend_keyword_groups() == [
        ("", "coding agents OR Context Engineering"),
        ("Politics", "EU AI Act"),
    ]

    state.remove_trend_keyword("Context Engineering")
    state.remove_trend_keyword("EU AI Act")
    assert state.trend_keywords == [TrendKeyword("coding agents")]
    assert state.trend_search_query() == "coding agents"

    state.remove_trend_keyword("coding agents")
    assert state.trend_keywords == []
    assert state.trend_search_query() == ""
    assert state.trend_keyword_groups() == []
    assert state.trend_keywords_edited is False


def test_draft_context_state_prefill_trend_keywords_respects_manual_edits() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)

    assert state.prefill_trend_keywords(["coding agents", "evals"]) is True
    assert state.trend_keywords == [
        TrendKeyword("coding agents"),
        TrendKeyword("evals"),
    ]
    assert state.trend_keywords_edited is False

    state.add_trend_keyword("rag")
    assert state.trend_keywords_edited is True
    assert state.prefill_trend_keywords(["other"]) is False
    assert state.trend_keywords == [
        TrendKeyword("coding agents"),
        TrendKeyword("evals"),
        TrendKeyword("rag"),
    ]


def test_draft_context_state_merge_trend_keywords_preserves_user_chips() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    state.add_trend_keyword("European AI Act", category="Politics")
    state.add_trend_keyword("sovereign cloud")

    added = state.merge_trend_keywords(
        [
            "  ",
            "european ai act",
            "startup funding",
            "Startup Funding",
            "digital policy",
        ]
    )

    assert added == [
        TrendKeyword("startup funding"),
        TrendKeyword("digital policy"),
    ]
    assert state.trend_keywords == [
        TrendKeyword("European AI Act", "Politics"),
        TrendKeyword("sovereign cloud"),
        TrendKeyword("startup funding"),
        TrendKeyword("digital policy"),
    ]
    assert state.trend_keywords_edited is True
    assert state.merge_trend_keywords(["DIGITAL POLICY"]) == []

    # Reassigning a keyword's area in place updates grouping and supports resetting to Auto.
    assert state.set_trend_keyword_category("sovereign cloud", "Technology") is True
    assert state.set_trend_keyword_category("European AI Act", "Auto") is True
    assert state.set_trend_keyword_category("unknown", "Politics") is False
    assert state.trend_keyword_groups() == [
        ("", "European AI Act OR startup funding OR digital policy"),
        ("Technology", "sovereign cloud"),
    ]


def test_draft_context_state_trend_recency_override_defaults_to_config() -> None:
    state = DraftContextState(voice_limit=1, knowledge_limit=1)
    assert state.effective_trend_recency_days(30) == 30

    state.set_trend_recency_days(0)
    assert state.effective_trend_recency_days(30) == 0

    state.set_trend_recency_days(7)
    assert state.effective_trend_recency_days(30) == 7


def test_trend_area_selector_options_orders_auto_curated_and_custom() -> None:
    sources = [
        TrendSource(name="Custom", target="x.com", category="Energy", enabled=True),
        TrendSource(
            name="Tech.eu", target="tech.eu", category="Technology", enabled=True
        ),
        TrendSource(
            name="Disabled Sports",
            target="skysports.com",
            category="Sports",
            enabled=False,
        ),
    ]
    options = trend_area_selector_options(sources)
    assert options == ["Auto", "Technology", "Energy"]


def test_gui_draft_session_has_content_and_reset() -> None:
    session = GuiDraftSession.from_config(AppConfig())
    assert session.has_content() is False

    p1 = _make_post(301, body="Voice post")
    session.idea_text = "AI agents in prod"
    session.draft_text = "Generated draft"
    session.target_word_count = 300
    session.ctx_state.add_manual(p1, "voice")
    session.ctx_state.add_trend_keyword("agents")
    added, skipped = session.ctx_state.merge_trend_results(
        [
            TrendItem(
                title="T1", url="https://example.com/1", summary="S", source_name="X"
            )
        ]
    )
    assert (added, skipped) == (1, 0)
    added2, skipped2 = session.ctx_state.merge_trend_results(
        [
            TrendItem(
                title="T1 dup",
                url="https://example.com/1",
                summary="S",
                source_name="X",
            ),
            TrendItem(
                title="T2 new",
                url="https://example.com/2",
                summary="S",
                source_name="X",
            ),
        ]
    )
    assert (added2, skipped2) == (1, 1)
    session.hist_state.record_draft(
        Draft(idea="AI agents in prod", generated_content="Generated draft"),
        DraftContext(target_word_count=300),
    )
    assert session.has_content() is True

    session.reset()
    assert session.has_content() is False
    assert session.idea_text == ""
    assert session.draft_text == ""
    assert session.target_word_count == 150
    assert session.ctx_state.voice == []
    assert session.ctx_state.knowledge == []
    assert session.ctx_state.trends == []
    assert session.ctx_state.trend_keywords == []
    assert session.ctx_state.trend_keywords_edited is False
    assert session.hist_state.history == []
    assert session.hist_state.active == -1


def test_merge_auto_scoped_to_single_role_leaves_other_role_untouched() -> None:
    p1 = _make_post(201, body="Voice candidate")
    p2 = _make_post(202, body="Knowledge candidate")
    p3 = _make_post(203, body="Existing manual knowledge")
    state = DraftContextState(voice_limit=3, knowledge_limit=3)
    state.add_manual(p3, "knowledge")

    draft_ctx = DraftContext(
        relevant_posts={p1.id: p1, p2.id: p2},
        voice_selections=[
            VoiceSelection(post_id=p1.id, tuning=VoiceTuning.MATCH_STYLE)
        ],
        knowledge_selections=[
            KnowledgeSelection(post_id=p2.id, stance=KnowledgeStance.SUPPORTIVE)
        ],
        target_word_count=200,
    )
    added = state.merge_auto(draft_ctx, roles=("voice",))
    assert added == 1
    assert [item.post.id for item in state.voice] == [p1.id]
    assert [item.post.id for item in state.knowledge] == [p3.id]


def test_sync_stored_posts_updates_edited_and_drops_deleted() -> None:
    p1 = _make_post(101, body="Original body 1")
    p2 = _make_post(102, body="Original body 2")
    p3 = _make_post(103, body="Newly added body 3")
    state = DraftContextState(voice_limit=3, knowledge_limit=3)
    state.add_manual(p1, "voice")
    state.add_manual(p2, "knowledge")
    state.add_manual(p3, "knowledge")

    p1_edited = p1.model_copy(update={"body": "Updated body 1"})
    # p3 omitted from queried snapshot -> must be preserved; p2=None -> dropped.
    assert state.sync_stored_posts({p1.id: p1_edited, p2.id: None}) is True
    assert [item.post.body for item in state.voice] == ["Updated body 1"]
    assert [item.post.id for item in state.knowledge] == [p3.id]
    assert state.sync_stored_posts({p1.id: p1_edited}) is False


def test_draft_context_state_module_has_no_ui_or_adapter_imports() -> None:
    assert draft_context_state.__file__ is not None
    module_path = Path(draft_context_state.__file__)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    forbidden_prefixes = ("nicegui", "linkedin_post_studio.adapters")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(forbidden_prefixes)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(forbidden_prefixes)
            for alias in node.names:
                imported = f"{node.module}.{alias.name}"
                assert not imported.startswith(forbidden_prefixes)
