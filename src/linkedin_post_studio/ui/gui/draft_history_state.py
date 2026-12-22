from __future__ import annotations

from dataclasses import dataclass, field

from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.drafting import Draft, DraftContext
from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus
from linkedin_post_studio.domain.post_helpers import create_post
from linkedin_post_studio.ui.gui.formatting import format_post_badge

DEFAULT_MAX_HISTORY = 10
DEFAULT_TARGET_WORDS = 150
MIN_TARGET_WORDS = 10
MAX_TARGET_WORDS = 600
WORD_COUNT_STEP = 10


@dataclass
class DraftEntry:
    draft: Draft
    context: DraftContext
    text: str
    saved: str | None = None


@dataclass
class DraftHistoryState:
    max_history: int = DEFAULT_MAX_HISTORY
    history: list[DraftEntry] = field(default_factory=list)
    active: int = -1

    def sync_active_text(self, text: str) -> None:
        if 0 <= self.active < len(self.history):
            self.history[self.active].text = text

    def record_draft(self, draft: Draft, context: DraftContext) -> None:
        used_ctx = context.model_copy(deep=True)
        self.history.append(
            DraftEntry(
                draft=draft,
                context=used_ctx,
                text=draft.generated_content,
            )
        )
        limit = max(1, self.max_history)
        if len(self.history) > limit:
            self.history = self.history[-limit:]
        self.active = len(self.history) - 1

    def select_history(self, idx: int, current_editor_text: str) -> DraftEntry:
        self.sync_active_text(current_editor_text)
        self.active = idx
        return self.history[idx]

    def default_origin_for_text(self, current_editor_text: str) -> PostOrigin:
        entry = self.current()
        if entry is None:
            return PostOrigin.HUMAN
        edited = current_editor_text.strip() != entry.draft.generated_content.strip()
        return PostOrigin.AI_EDIT if edited else PostOrigin.AI_DRAFT

    def active_status_text(self, current_editor_text: str) -> str:
        entry = self.current()
        if entry is None:
            return ""
        origin = self.default_origin_for_text(current_editor_text).value
        saved = f" · {entry.saved}" if entry.saved else ""
        return f"#{self.active + 1}/{len(self.history)} · {origin}{saved}"

    def prepare_post_for_save(
        self,
        current_editor_text: str,
        status: PostStatus,
        *,
        origin: PostOrigin | None = None,
    ) -> tuple[Post, str]:
        txt = current_editor_text.strip()
        if not txt:
            raise ValueError("Draft cannot be empty.")
        resolved_origin = (
            origin
            if origin is not None
            else self.default_origin_for_text(current_editor_text)
        )
        post = create_post(txt, origin=resolved_origin, status=status)
        saved_label = format_post_badge(resolved_origin, status)
        return post, saved_label

    def current(self) -> DraftEntry | None:
        if 0 <= self.active < len(self.history):
            return self.history[self.active]
        return None

    def mark_entry_saved(self, entry: DraftEntry, saved_label: str) -> None:
        entry.saved = saved_label

    def mark_active_saved(self, saved_label: str) -> None:
        entry = self.current()
        if entry is not None:
            self.mark_entry_saved(entry, saved_label)

    def sync_config(self, cfg: AppConfig) -> None:
        # Defer trimming until the next record_draft so active edits stay intact.
        self.max_history = max(1, int(cfg.drafting.draft_history_limit))

    def reset(self) -> None:
        self.history.clear()
        self.active = -1
