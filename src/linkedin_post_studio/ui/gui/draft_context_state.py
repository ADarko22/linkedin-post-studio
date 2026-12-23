from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from linkedin_post_studio.config import TREND_SOURCE_CATEGORIES, AppConfig
from linkedin_post_studio.domain.drafting import (
    DraftContext,
    KnowledgeSelection,
    KnowledgeStance,
    VoiceSelection,
    VoiceTuning,
)
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.trends import TrendItem, TrendSource
from linkedin_post_studio.ui.gui.draft_history_state import (
    DEFAULT_TARGET_WORDS,
    DraftHistoryState,
)
from linkedin_post_studio.ui.gui.helpers import filter_posts_by_text
from linkedin_post_studio.use_case.trends.keyword_extractor import build_search_query

MAX_SEARCH = 15
AUTO_TREND_AREA = "Auto"
Role = Literal["voice", "knowledge"]
Source = Literal["auto", "manual"]
ContextSectionId = Literal["voice", "knowledge", "trends"]
ContextSectionKind = Literal["archive_role", "trends"]


@dataclass(frozen=True)
class ContextModeOption:
    """User-facing presentation metadata for a VoiceTuning or KnowledgeStance."""

    value: str
    label: str
    description: str
    icon: str


@dataclass(frozen=True)
class ContextSectionSpec:
    """Declarative descriptor for a Draft Context Studio navigation section."""

    id: ContextSectionId
    label: str
    subtitle: str
    icon: str
    kind: ContextSectionKind
    role: Role | None = None
    empty_title: str = ""
    empty_hint: str = ""


# Keep GUI descriptions decoupled from adapters/ai_workflow prompt strings so
# presentation modules never depend on the LLM adapter layer.
VOICE_TUNING_OPTIONS: Mapping[VoiceTuning, ContextModeOption] = MappingProxyType(
    {
        VoiceTuning.MATCH_STYLE: ContextModeOption(
            value=VoiceTuning.MATCH_STYLE.value,
            label="Match style",
            description="Follow tone, pacing, and structure closely",
            icon="auto_fix_high",
        ),
        VoiceTuning.MORE_CONCISE: ContextModeOption(
            value=VoiceTuning.MORE_CONCISE.value,
            label="More concise",
            description="Keep the voice, tighten sentences and cut fluff",
            icon="compress",
        ),
        VoiceTuning.MORE_EXPANDED: ContextModeOption(
            value=VoiceTuning.MORE_EXPANDED.value,
            label="More expanded",
            description="Keep the voice, unpack points with extra detail",
            icon="unfold_more",
        ),
        VoiceTuning.PUNCHY_HOOK_ONLY: ContextModeOption(
            value=VoiceTuning.PUNCHY_HOOK_ONLY.value,
            label="Hook only",
            description="Borrow the opening rhythm; let the rest flow naturally",
            icon="bolt",
        ),
    }
)

KNOWLEDGE_STANCE_OPTIONS: Mapping[KnowledgeStance, ContextModeOption] = (
    MappingProxyType(
        {
            KnowledgeStance.SUPPORTIVE: ContextModeOption(
                value=KnowledgeStance.SUPPORTIVE.value,
                label="Support",
                description="Build on and reinforce this post's points",
                icon="thumb_up_off_alt",
            ),
            KnowledgeStance.CONTRARY: ContextModeOption(
                value=KnowledgeStance.CONTRARY.value,
                label="Push back",
                description="Challenge or offer a counter-perspective",
                icon="compare_arrows",
            ),
            KnowledgeStance.NEUTRAL: ContextModeOption(
                value=KnowledgeStance.NEUTRAL.value,
                label="Background",
                description="Use as neutral factual or historical context",
                icon="menu_book",
            ),
            KnowledgeStance.EVOLVED_VIEW: ContextModeOption(
                value=KnowledgeStance.EVOLVED_VIEW.value,
                label="Evolved view",
                description="Treat as a past take and show how thinking shifted",
                icon="update",
            ),
        }
    )
)

DEFAULT_CONTEXT_SECTIONS: tuple[ContextSectionSpec, ...] = (
    ContextSectionSpec(
        id="voice",
        label="Voice",
        subtitle="Tone, pacing, and structure examples from your archive.",
        icon="record_voice_over",
        kind="archive_role",
        role="voice",
        empty_title="No voice examples yet",
        empty_hint="Search your archive above or click Context on the Draft tab to suggest matching posts.",
    ),
    ContextSectionSpec(
        id="knowledge",
        label="Knowledge",
        subtitle="Prior posts to reinforce, challenge, or reference as background.",
        icon="library_books",
        kind="archive_role",
        role="knowledge",
        empty_title="No knowledge references yet",
        empty_hint="Search your archive above or click Context on the Draft tab to ground your angle.",
    ),
    ContextSectionSpec(
        id="trends",
        label="Trends Research",
        subtitle="Gather fresh signals from selected sources around your draft idea.",
        icon="travel_explore",
        kind="trends",
        empty_title="No trend findings yet",
        empty_hint="Click Research with AI above to gather fresh web signals for your topics.",
    ),
)

_SECTIONS_BY_ID: Mapping[ContextSectionId, ContextSectionSpec] = MappingProxyType(
    {spec.id: spec for spec in DEFAULT_CONTEXT_SECTIONS}
)


def mode_options_for_role(role: Role) -> tuple[ContextModeOption, ...]:
    """Return ordered presentation options for a context item's role."""
    if role == "voice":
        return tuple(VOICE_TUNING_OPTIONS[tuning] for tuning in VoiceTuning)
    return tuple(KNOWLEDGE_STANCE_OPTIONS[stance] for stance in KnowledgeStance)


def mode_option_for_item(item: ContextItem) -> ContextModeOption:
    """Return the active presentation option for a context item."""
    if item.role == "voice":
        return VOICE_TUNING_OPTIONS[item.tuning]
    return KNOWLEDGE_STANCE_OPTIONS[item.stance]


def set_item_mode(item: ContextItem, raw_value: str) -> ContextModeOption:
    """Validate and apply a VoiceTuning or KnowledgeStance enum value to an item."""
    if item.role == "voice":
        tuning = VoiceTuning(raw_value)
        item.tuning = tuning
        return VOICE_TUNING_OPTIONS[tuning]
    stance = KnowledgeStance(raw_value)
    item.stance = stance
    return KNOWLEDGE_STANCE_OPTIONS[stance]


def section_for_id(section_id: ContextSectionId) -> ContextSectionSpec:
    """Look up a ContextSectionSpec by its stable section identifier."""
    return _SECTIONS_BY_ID[section_id]


@dataclass
class ContextItem:
    post: Post
    role: Role
    source: Source
    selected: bool
    tuning: VoiceTuning = VoiceTuning.MATCH_STYLE
    stance: KnowledgeStance = KnowledgeStance.NEUTRAL


@dataclass
class TrendContextItem:
    item: TrendItem
    selected: bool = False


@dataclass(frozen=True)
class TrendKeyword:
    text: str
    category: str = ""


def trend_area_selector_options(sources: Sequence[TrendSource]) -> list[str]:
    """Return 'Auto' followed by areas that have at least one enabled source."""
    enabled_cats = {
        source.category.strip().casefold(): source.category.strip()
        for source in sources
        if source.enabled and source.category.strip()
    }
    options = [AUTO_TREND_AREA]
    for cat in TREND_SOURCE_CATEGORIES:
        if cat.casefold() in enabled_cats:
            options.append(cat)
    seen = {opt.casefold() for opt in options}
    for key, label in enabled_cats.items():
        if key not in seen:
            seen.add(key)
            options.append(label)
    return options


@dataclass
class DraftContextState:
    voice_limit: int
    knowledge_limit: int
    context: DraftContext = field(default_factory=DraftContext)
    voice: list[ContextItem] = field(default_factory=list)
    knowledge: list[ContextItem] = field(default_factory=list)
    trends: list[TrendContextItem] = field(default_factory=list)
    trend_keywords: list[TrendKeyword] = field(default_factory=list)
    trend_keywords_edited: bool = False
    trend_recency_days: int | None = None
    active_section: ContextSectionId = "voice"

    def select_section(self, section_id: ContextSectionId) -> None:
        if section_id not in _SECTIONS_BY_ID:
            raise ValueError(f"Unknown context section: {section_id!r}")
        self.active_section = section_id

    def ensure_actionable_section(self) -> ContextSectionId:
        """Keep archive sections active; reset other sections back to voice."""
        spec = _SECTIONS_BY_ID.get(self.active_section)
        if spec is None or spec.kind != "archive_role":
            self.active_section = "voice"
        return self.active_section

    def section_badge_text(self, spec: ContextSectionSpec) -> str:
        if spec.kind == "trends" or spec.role is None:
            return str(self.selected_trends_count())
        return f"{self.selected_count(spec.role)}/{self.limit_for(spec.role)}"

    def is_section_at_limit(self, spec: ContextSectionSpec) -> bool:
        if spec.kind != "archive_role" or spec.role is None:
            return False
        return self.selected_count(spec.role) >= self.limit_for(spec.role)

    def has_post_in_role(self, post_id: UUID, role: Role) -> bool:
        return any(item.post.id == post_id for item in self.items_for(role))

    def chip_summary(self) -> str:
        vs = self.selected_count("voice")
        ks = self.selected_count("knowledge")
        ts = self.selected_trends_count()
        return f"{vs}/{self.voice_limit} V · {ks}/{self.knowledge_limit} K · {ts} T"

    def has_any_selection(self) -> bool:
        return (
            self.selected_count("voice") > 0
            or self.selected_count("knowledge") > 0
            or self.selected_trends_count() > 0
        )

    def selected_trends_count(self) -> int:
        return sum(1 for item in self.trends if item.selected)

    def toggle_trend(self, target: TrendContextItem, checked: bool) -> None:
        target.selected = checked

    def remove_trend(self, target: TrendContextItem) -> None:
        self.trends = [x for x in self.trends if x is not target]

    def clear_trends(self) -> None:
        self.trends = []

    def merge_trend_results(self, items: Sequence[TrendItem]) -> tuple[int, int]:
        """Append new trend briefs deduplicated by primary URL; return (added, skipped)."""
        kept = list(self.trends)
        seen_urls = {x.item.url.strip().casefold() for x in kept}
        added = 0
        skipped = 0
        for item in items:
            key = item.url.strip().casefold()
            if key in seen_urls:
                skipped += 1
                continue
            seen_urls.add(key)
            kept.append(TrendContextItem(item=item, selected=False))
            added += 1
        self.trends = kept
        return added, skipped

    def merge_trend_keywords(
        self, keywords: Sequence[str], *, category: str = ""
    ) -> list[TrendKeyword]:
        cleaned_cat = category.strip()
        seen = {kw.text.casefold() for kw in self.trend_keywords}
        added: list[TrendKeyword] = []
        for raw in keywords:
            cleaned = raw.strip()
            key = cleaned.casefold()
            if not cleaned or key in seen:
                continue
            seen.add(key)
            entry = TrendKeyword(text=cleaned, category=cleaned_cat)
            self.trend_keywords.append(entry)
            added.append(entry)
        return added

    def add_trend_keyword(self, raw: str, *, category: str = "") -> list[TrendKeyword]:
        added = self.merge_trend_keywords(raw.split(","), category=category)
        if added:
            self.trend_keywords_edited = True
        return added

    def remove_trend_keyword(self, keyword: str) -> None:
        updated = [kw for kw in self.trend_keywords if kw.text != keyword]
        if len(updated) == len(self.trend_keywords):
            return
        self.trend_keywords = updated
        # Clearing all chips allows auto-prefill from Idea to run again.
        self.trend_keywords_edited = bool(self.trend_keywords)

    def set_trend_keyword_category(self, keyword: str, category: str) -> bool:
        cleaned = category.strip()
        resolved = "" if cleaned.casefold() == AUTO_TREND_AREA.casefold() else cleaned
        for idx, kw in enumerate(self.trend_keywords):
            if kw.text == keyword:
                if kw.category == resolved:
                    return False
                self.trend_keywords[idx] = TrendKeyword(text=kw.text, category=resolved)
                self.trend_keywords_edited = True
                return True
        return False

    def effective_trend_recency_days(self, default_days: int) -> int:
        return (
            self.trend_recency_days
            if self.trend_recency_days is not None
            else default_days
        )

    def set_trend_recency_days(self, days: int) -> None:
        self.trend_recency_days = days

    def prefill_trend_keywords(self, keywords: Sequence[str]) -> bool:
        if self.trend_keywords_edited:
            return False
        self.trend_keywords = []
        self.merge_trend_keywords(keywords)
        self.trend_keywords_edited = False
        return True

    def trend_search_query(self) -> str:
        return build_search_query([kw.text for kw in self.trend_keywords])

    def trend_keyword_groups(self) -> list[tuple[str, str]]:
        """Group keyword chips by assigned area ('' for Auto) in insertion order."""
        grouped: dict[str, tuple[str, list[str]]] = {}
        for kw in self.trend_keywords:
            key = kw.category.casefold()
            if key not in grouped:
                grouped[key] = (kw.category, [])
            grouped[key][1].append(kw.text)
        return [
            (category, build_search_query(texts))
            for category, texts in grouped.values()
        ]

    def items_for(self, role: Role) -> list[ContextItem]:
        return self.voice if role == "voice" else self.knowledge

    def set_items(self, role: Role, items: list[ContextItem]) -> None:
        if role == "voice":
            self.voice = items
        else:
            self.knowledge = items

    def limit_for(self, role: Role) -> int:
        return self.voice_limit if role == "voice" else self.knowledge_limit

    def selected_count(self, role: Role) -> int:
        return sum(1 for item in self.items_for(role) if item.selected)

    def toggle_selection(self, item: ContextItem, checked: bool) -> bool:
        if item.selected == checked:
            return True
        if checked and self.selected_count(item.role) >= self.limit_for(item.role):
            return False
        item.selected = checked
        return True

    def remove_item(self, item: ContextItem) -> None:
        self.set_items(
            item.role, [x for x in self.items_for(item.role) if x is not item]
        )

    def add_manual(self, post: Post, role: Role) -> bool:
        self.context.relevant_posts[post.id] = post
        items = self.items_for(role)
        existing = next((x for x in items if x.post.id == post.id), None)
        can_select = self.selected_count(role) < self.limit_for(role)
        if existing is not None:
            existing.source = "manual"
            if not existing.selected and can_select:
                existing.selected = True
            return existing.selected
        items.append(
            ContextItem(post=post, role=role, source="manual", selected=can_select)
        )
        return can_select

    def _merge_role_selections(
        self,
        role: Role,
        selections: Sequence[VoiceSelection | KnowledgeSelection],
        relevant_posts: Mapping[UUID, Post],
    ) -> int:
        kept = [x for x in self.items_for(role) if x.source == "manual" or x.selected]
        kept_ids = {x.post.id for x in kept}
        auto: list[ContextItem] = []
        for sel in selections:
            if sel.post_id in kept_ids:
                continue
            post = relevant_posts.get(sel.post_id)
            if post is None:
                continue
            tuning = (
                sel.tuning
                if isinstance(sel, VoiceSelection)
                else VoiceTuning.MATCH_STYLE
            )
            stance = (
                sel.stance
                if isinstance(sel, KnowledgeSelection)
                else KnowledgeStance.NEUTRAL
            )
            # Leave auto-suggested items unchecked so users explicitly opt in to context.
            auto.append(
                ContextItem(
                    post=post,
                    role=role,
                    source="auto",
                    selected=False,
                    tuning=tuning,
                    stance=stance,
                )
            )
        self.set_items(role, kept + auto)
        return len(auto)

    def merge_auto(
        self, draft_ctx: DraftContext, *, roles: Collection[Role] | None = None
    ) -> int:
        target_roles = set(roles) if roles is not None else {"voice", "knowledge"}
        if target_roles == {"voice", "knowledge"}:
            self.context = draft_ctx
        else:
            merged_posts = dict(self.context.relevant_posts)
            merged_posts.update(draft_ctx.relevant_posts)
            self.context = self.context.model_copy(
                update={"relevant_posts": merged_posts}
            )
        role_selections: tuple[
            tuple[Role, Sequence[VoiceSelection | KnowledgeSelection]], ...
        ] = (
            ("voice", draft_ctx.voice_selections),
            ("knowledge", draft_ctx.knowledge_selections),
        )
        return sum(
            self._merge_role_selections(role, selections, draft_ctx.relevant_posts)
            for role, selections in role_selections
            if role in target_roles
        )

    def _sync_role_posts(
        self, role: Role, stored_by_id: Mapping[UUID, Post | None]
    ) -> bool:
        role_changed = False
        updated: list[ContextItem] = []
        for item in self.items_for(role):
            if item.post.id not in stored_by_id:
                updated.append(item)
                continue
            latest = stored_by_id[item.post.id]
            if latest is None:
                role_changed = True
                continue
            if latest != item.post:
                updated.append(
                    ContextItem(
                        post=latest,
                        role=item.role,
                        source=item.source,
                        selected=item.selected,
                        tuning=item.tuning,
                        stance=item.stance,
                    )
                )
                role_changed = True
            else:
                updated.append(item)
        if role_changed:
            self.set_items(role, updated)
        return role_changed

    def sync_stored_posts(self, stored_by_id: Mapping[UUID, Post | None]) -> bool:
        """Refresh edited post bodies and drop confirmed-deleted (None) posts from Voice/Knowledge."""
        voice_changed = self._sync_role_posts("voice", stored_by_id)
        knowledge_changed = self._sync_role_posts("knowledge", stored_by_id)
        if not (voice_changed or knowledge_changed):
            return False
        relevant = dict(self.context.relevant_posts)
        for pid, latest in stored_by_id.items():
            if latest is None:
                relevant.pop(pid, None)
            elif pid in relevant:
                relevant[pid] = latest
        self.context = self.context.model_copy(update={"relevant_posts": relevant})
        return True

    def build_draft_context(self, target_word_count: int) -> DraftContext:
        relevant: dict[UUID, Post] = dict(self.context.relevant_posts)
        for item in self.voice + self.knowledge:
            relevant[item.post.id] = item.post
        return DraftContext(
            relevant_posts=relevant,
            voice_selections=[
                VoiceSelection(post_id=x.post.id, tuning=x.tuning)
                for x in self.voice
                if x.selected
            ][: self.voice_limit],
            knowledge_selections=[
                KnowledgeSelection(post_id=x.post.id, stance=x.stance)
                for x in self.knowledge
                if x.selected
            ][: self.knowledge_limit],
            trend_items=[x.item for x in self.trends if x.selected],
            target_word_count=target_word_count,
        )

    def restore_context(self, draft_ctx: DraftContext) -> None:
        self.context = draft_ctx.model_copy(deep=True)
        self.voice = [
            ContextItem(
                post=self.context.relevant_posts[sel.post_id],
                role="voice",
                source="manual",
                selected=True,
                tuning=sel.tuning,
            )
            for sel in self.context.voice_selections
            if sel.post_id in self.context.relevant_posts
        ]
        self.knowledge = [
            ContextItem(
                post=self.context.relevant_posts[sel.post_id],
                role="knowledge",
                source="manual",
                selected=True,
                stance=sel.stance,
            )
            for sel in self.context.knowledge_selections
            if sel.post_id in self.context.relevant_posts
        ]
        self.trends = [
            TrendContextItem(item=t, selected=True) for t in self.context.trend_items
        ]
        _trim_selected(self.voice, self.voice_limit)
        _trim_selected(self.knowledge, self.knowledge_limit)

    def sync_config(self, cfg: AppConfig) -> None:
        self.voice_limit = max(0, int(cfg.drafting.voice_examples_count))
        self.knowledge_limit = max(0, int(cfg.drafting.knowledge_examples_count))
        _trim_selected(self.voice, self.voice_limit)
        _trim_selected(self.knowledge, self.knowledge_limit)

    def reset(self) -> None:
        self.context = DraftContext()
        self.voice.clear()
        self.knowledge.clear()
        self.trends.clear()
        self.trend_keywords.clear()
        self.trend_keywords_edited = False
        self.trend_recency_days = None
        self.active_section = "voice"


@dataclass
class GuiDraftSession:
    """Process-scoped localhost draft session preserved across page reloads and navigation."""

    ctx_state: DraftContextState
    hist_state: DraftHistoryState
    idea_text: str = ""
    draft_text: str = ""
    target_word_count: int = DEFAULT_TARGET_WORDS

    @classmethod
    def from_config(cls, cfg: AppConfig) -> GuiDraftSession:
        return cls(
            ctx_state=DraftContextState(
                voice_limit=int(cfg.drafting.voice_examples_count),
                knowledge_limit=int(cfg.drafting.knowledge_examples_count),
            ),
            hist_state=DraftHistoryState(
                max_history=int(cfg.drafting.draft_history_limit),
            ),
        )

    def has_content(self) -> bool:
        return bool(
            self.idea_text.strip()
            or self.draft_text.strip()
            or self.hist_state.history
            or self.ctx_state.voice
            or self.ctx_state.knowledge
            or self.ctx_state.trends
            or self.ctx_state.trend_keywords
        )

    def reset(self) -> None:
        self.idea_text = ""
        self.draft_text = ""
        self.target_word_count = DEFAULT_TARGET_WORDS
        self.ctx_state.reset()
        self.hist_state.reset()


def _trim_selected(items: list[ContextItem], limit: int) -> None:
    """Uncheck excess selected items from the tail without removing any entries."""
    excess = sum(1 for item in items if item.selected) - max(0, limit)
    if excess <= 0:
        return
    for item in reversed(items):
        if item.selected:
            item.selected = False
            excess -= 1
            if excess == 0:
                break


def filter_search_matches(posts: list[Post], query: str) -> list[Post]:
    return filter_posts_by_text(posts, query, limit=MAX_SEARCH, empty_returns_all=False)
