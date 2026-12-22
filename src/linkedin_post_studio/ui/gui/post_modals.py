from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.domain.post import Post, PostStatus
from linkedin_post_studio.domain.post_helpers import apply_post_body_edit, create_post
from linkedin_post_studio.ui.gui import editor_toolbar, layout, primitives
from linkedin_post_studio.ui.gui.formatting import (
    STATUS_LABELS,
    format_created_at,
    format_hashtags,
    format_post_badge,
    format_word_count,
    status_badge_color,
)
from linkedin_post_studio.ui.gui.helpers import resolve_post_timestamp, run_blocking
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor


class PostReaderModal:
    """Reusable modal dialog for inspecting (and optionally editing) a Post."""

    def __init__(
        self,
        *,
        title: str | None = None,
        size: layout.ModalSize = "lg",
        blur: str = "blur(2px)",
        body_height: str = "md",
        editable: bool = False,
        on_save: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._current_post: Post | None = None

        def _copy_post() -> None:
            if self._current_post is None or not self._current_post.body.strip():
                primitives.notify("Nothing to copy.", type="warning")
                return
            ui.clipboard.write(self._current_post.body)
            primitives.notify("Copied to clipboard.", type="positive")

        with layout.modal_dialog(size, blur=blur) as (dialog, _):
            self.dialog = dialog
            self._has_custom_title = title is not None
            header = layout.modal_header(
                title or "",
                on_close=dialog.close,
                show_meta=True,
                show_badge=title is None,
            )
            if title is None:
                # Hide unused title slot to avoid extra gap before post metadata.
                header.title_label.set_visibility(False)
            with header.actions_row:
                primitives.icon_button(
                    "content_copy",
                    tooltip="Copy to clipboard",
                    on_click=_copy_post,
                )
            assert header.meta_label is not None
            self._meta: ui.label = header.meta_label
            self._badge: ui.badge | None = header.badge

            self._tags = primitives.text("", tone="tags").classes(
                LayoutClass.SELECTABLE
            )
            self._body_scroll = primitives.scroll_box(height=body_height)
            with self._body_scroll:
                self._body = primitives.formatted_text("", tone="prose").classes(
                    LayoutClass.SELECTABLE
                )

            self._edit_box: ui.column | None = None
            self._editor: ui.textarea | None = None
            if editable:
                if on_save is None:
                    raise ValueError("on_save is required when editable=True")
                save_handler = on_save
                edit_box = primitives.column()
                edit_box.set_visibility(False)
                with edit_box:
                    editor = primitives.textarea(
                        label="Edit post body",
                        height=body_height,
                    )
                    with primitives.row(justify="between"):
                        editor_toolbar.formatting_toolbar(editor, include_copy=False)
                        with primitives.row(full_width=False, gap="sm", shrink=True):
                            cancel_btn = primitives.button(
                                "Cancel",
                                variant="flat",
                                on_click=lambda: self.set_edit_mode(False),
                            )

                            async def _handle_save() -> None:
                                await layout.run_with_disabled(
                                    [save_btn, cancel_btn],
                                    lambda: save_handler(str(editor.value or "")),
                                )

                            save_btn = primitives.button(
                                "Save Changes",
                                icon="save",
                                variant="primary",
                                on_click=_handle_save,
                            )
                self._edit_box = edit_box
                self._editor = editor

            self.footer = primitives.row(justify="end")

    def set_edit_mode(self, editing: bool, post: Post | None = None) -> None:
        if self._edit_box is not None:
            self._edit_box.set_visibility(editing)
        self._body_scroll.set_visibility(not editing)
        self.footer.set_visibility(not editing)
        if editing and post is not None and self._editor is not None:
            self._editor.set_value(post.body)

    def open(
        self,
        post: Post,
        *,
        render_footer: Callable[[Post], None] | None = None,
    ) -> None:
        self.set_edit_mode(False)
        wc = format_word_count(post, compact=False)
        meta_text = (
            wc if self._has_custom_title else f"{format_created_at(post)} · {wc}"
        )
        self._meta.set_text(meta_text)
        if self._badge is not None:
            self._badge.set_text(format_post_badge(post.origin, post.status))
            primitives.set_badge_color(self._badge, status_badge_color(post.status))

        self._current_post = post
        tags_str = format_hashtags(post)
        self._tags.set_text(tags_str)
        self._tags.set_visibility(bool(tags_str))
        primitives.set_formatted_text(self._body, post.body)

        self.footer.clear()
        if render_footer is not None:
            with self.footer:
                render_footer(post)
        self.dialog.open()

    def close(self) -> None:
        self._current_post = None
        self.dialog.close()


class ManagedPostModal:
    """Modal workflow for inspecting, editing, and deleting stored posts."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_mutated: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._ctx = ctx
        self._on_mutated = on_mutated
        self._active_post: Post | None = None

        async def _save_edit(raw_body: str) -> None:
            if self._active_post is None:
                return
            try:
                updated = apply_post_body_edit(self._active_post, raw_body)
            except ValueError as exc:
                primitives.notify(str(exc), type="warning")
                return
            try:
                await layout.run_with_embedding_feedback(
                    self._ctx,
                    lambda: self._ctx.post_store_manager.save_post(updated),
                )
            except Exception as exc:
                if not self.modal.dialog.is_deleted:
                    primitives.notify(f"Failed to update post: {exc}", type="negative")
                return
            if self.modal.dialog.is_deleted:
                return
            self._active_post = updated
            self.modal.close()
            primitives.notify("Post updated.", type="positive")
            self._ctx.notify_posts_changed()
            if self._on_mutated is not None:
                await self._on_mutated()

        self.modal = PostReaderModal(editable=True, on_save=_save_edit)

        with layout.modal_dialog(size="md", blur="blur(3px)") as (confirm_dialog, _):
            primitives.heading("Delete post?", level=1)
            primitives.text(
                "This permanently removes the post and its embedding from your local archive.",
                tone="muted",
            )
            with primitives.row(justify="end", gap="sm"):
                cancel_del_btn = primitives.button(
                    "Cancel", variant="flat", on_click=confirm_dialog.close
                )
                confirm_del_btn = primitives.button(
                    "Delete",
                    icon="delete",
                    variant="outline",
                    color=ThemeColor.NEGATIVE,
                )

        async def _confirm_delete() -> None:
            post = self._active_post
            if post is None:
                confirm_dialog.close()
                return
            try:
                await run_blocking(
                    lambda: self._ctx.post_store_manager.delete_post(post.id),
                    ctx=self._ctx,
                )
            except Exception as exc:
                if not self.modal.dialog.is_deleted:
                    primitives.notify(f"Failed to delete post: {exc}", type="negative")
                return
            if self.modal.dialog.is_deleted:
                return
            self._active_post = None
            confirm_dialog.close()
            self.modal.close()
            primitives.notify("Post deleted.", type="positive")
            self._ctx.notify_posts_changed()
            if self._on_mutated is not None:
                await self._on_mutated()

        confirm_del_btn.on_click(
            lambda: layout.run_with_disabled(
                [confirm_del_btn, cancel_del_btn], _confirm_delete
            )
        )
        self._confirm_dialog = confirm_dialog

    def open(self, post: Post) -> None:
        self._active_post = post

        def _render_footer(target: Post) -> None:
            primitives.button(
                "Delete",
                icon="delete",
                variant="outline",
                color=ThemeColor.NEGATIVE,
                on_click=self._confirm_dialog.open,
            )
            if target.status != PostStatus.PUBLISHED:
                primitives.button(
                    "Edit",
                    icon="edit",
                    variant="outline",
                    on_click=lambda: self.modal.set_edit_mode(True, target),
                )
            primitives.button("Close", variant="flat", on_click=self.modal.close)

        self.modal.open(post, render_footer=_render_footer)

    def close(self) -> None:
        self._active_post = None
        self._confirm_dialog.close()
        self.modal.close()


class AddPostModal:
    """Paste an existing post by hand so new users can try Voice matching without a CSV export."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        with layout.modal_dialog(size="lg") as (dialog, _):
            self.dialog = dialog
            layout.modal_header("Add Post", on_close=dialog.close)
            self._body = primitives.textarea(
                "Post text",
                placeholder="Paste one of your LinkedIn posts, #hashtags included...",
                height="md",
            )
            with primitives.row(gap="sm", no_wrap=True):
                self._url = primitives.text_input(
                    "LinkedIn post URL (optional)",
                    placeholder="https://www.linkedin.com/...",
                    grow=True,
                )
                self._date = primitives.date_input(
                    "Post date",
                    value=datetime.now(UTC).date().isoformat(),
                ).classes(replace="w-44 shrink-0")
            with primitives.row(justify="between", wrap=True):
                with primitives.row(full_width=False, gap="sm", shrink=True):
                    editor_toolbar.formatting_toolbar(self._body, include_copy=False)
                    self._status = primitives.toggle_group(
                        {
                            PostStatus.PUBLISHED.value: STATUS_LABELS[
                                PostStatus.PUBLISHED
                            ],
                            PostStatus.DRAFT.value: STATUS_LABELS[PostStatus.DRAFT],
                        },
                        value=PostStatus.PUBLISHED.value,
                    )
                with primitives.row(full_width=False, gap="sm", shrink=True):
                    cancel_btn = primitives.button(
                        "Cancel", variant="flat", on_click=dialog.close
                    )
                    save_btn = primitives.button(
                        "Add Post", icon="add", variant="primary"
                    )
        save_btn.on_click(
            lambda: layout.run_with_disabled([save_btn, cancel_btn], self._save)
        )

    def open(self) -> None:
        self._body.set_value("")
        self._url.set_value("")
        self._date.set_value(datetime.now(UTC).date().isoformat())
        self._status.set_value(PostStatus.PUBLISHED.value)
        self.dialog.open()

    async def _save(self) -> None:
        body = (self._body.value or "").strip()
        if not body:
            primitives.notify("Post text cannot be empty.", type="warning")
            return
        post = create_post(
            body,
            status=PostStatus(self._status.value),
            url=(self._url.value or "").strip() or None,
            timestamp_provider=lambda: resolve_post_timestamp(self._date.value),
        )
        try:
            await layout.run_with_embedding_feedback(
                self._ctx, lambda: self._ctx.post_store_manager.save_post(post)
            )
        except Exception as exc:
            if not self.dialog.is_deleted:
                primitives.notify(f"Failed to add post: {exc}", type="negative")
            return
        # Notify other tabs even if this client disconnected mid-save.
        self._ctx.notify_posts_changed()
        if self.dialog.is_deleted:
            return
        primitives.notify("Post added.", type="positive")
        self.dialog.close()
