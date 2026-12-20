from __future__ import annotations

import csv
from collections.abc import Awaitable, Callable
from pathlib import Path

from nicegui import events, ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.ui.gui import layout, post_cards, primitives
from linkedin_post_studio.ui.gui.helpers import run_blocking
from linkedin_post_studio.ui.gui.import_state import (
    LINKEDIN_DATA_EXPORT_URL,
    ImportState,
)
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor
from linkedin_post_studio.use_case.linkedin_ingestion.model import (
    CsvImporterPrepareResult,
)


def _render_errors(
    errors_box: ui.column,
    errors_expansion: ui.expansion,
    res: CsvImporterPrepareResult,
) -> None:
    errors_box.clear()
    total = len(res.parsing_errors) + len(res.mapping_errors)
    errors_expansion.set_visibility(total > 0)
    if total == 0:
        return

    errors_expansion.set_text(f"Parsing & Mapping Errors ({total})")
    with errors_box:
        for err in res.parsing_errors:
            primitives.text(f"Row {err.row} [{err.field}]: {err.message}", tone="error")
        for m_err in res.mapping_errors:
            for f_err in m_err.errors:
                primitives.text(
                    f"Row {m_err.raw_post.row} [{f_err.field}]: {f_err.message}",
                    tone="error",
                )


class ImportPostsModal:
    """Modal workflow for importing historical posts from LinkedIn's Shares.csv."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_imported: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._ctx = ctx
        self._on_imported = on_imported
        self._state = ImportState()
        self._checkboxes: list[ui.checkbox] = []
        self._busy = False

        with layout.modal_dialog(size="xl") as (dialog, _):
            self._dialog = dialog
            layout.modal_header(
                "Import LinkedIn Posts",
                icon="upload_file",
                on_close=self.close,
            )

            self._upload_view = primitives.column(gap="md")
            with self._upload_view:
                with ui.column().classes(LayoutClass.INFO_CALLOUT):
                    primitives.text(
                        "Need your archive? Request a copy of your data on LinkedIn, "
                        "extract the downloaded archive, and upload Shares.csv below.",
                        tone="muted",
                    )
                    with primitives.row(full_width=False, gap="xs", align="center"):
                        ui.link(
                            "Open LinkedIn Data Export",
                            LINKEDIN_DATA_EXPORT_URL,
                            new_tab=True,
                        ).classes(LayoutClass.LINK)
                        primitives.icon(
                            "open_in_new", size="14px", color=ThemeColor.PRIMARY
                        )

                self._path_input = primitives.text_input(
                    "Path to Shares.csv", placeholder="/path/to/Shares.csv"
                )
                with primitives.row(justify="between", wrap=True):
                    self._upload_widget = primitives.csv_upload()
                    self._parse_btn = primitives.button(
                        "Parse & Preview", icon="preview", variant="primary"
                    )

            self._preview_view = primitives.column(gap="sm")
            self._preview_view.set_visibility(False)
            with self._preview_view:
                with primitives.row(justify="between", wrap=True, shrink=True):
                    self._summary_row = primitives.row(full_width=False, gap="xs")
                    with primitives.row(full_width=False, gap="xs"):
                        self._select_all_btn = primitives.button("All", variant="flat")
                        self._select_none_btn = primitives.button(
                            "None", variant="flat"
                        )
                        self._back_btn = primitives.button(
                            "Back",
                            icon="arrow_back",
                            variant="flat",
                            tooltip="Back to file selection",
                        )
                        self._import_btn = primitives.button(
                            "Import", icon="check", variant="positive"
                        )

                self._errors_expansion, self._errors_box = layout.warning_expansion(
                    "Parsing & Mapping Errors"
                )
                primitives.separator()
                with primitives.scroll_box(height="md"):
                    self._posts_box = primitives.column(gap="xs")

        self._dialog.on("hide", self._on_hide)
        self._upload_widget.on_upload(self._on_upload)
        self._upload_widget.on("removed", self._on_upload_removed)
        self._parse_btn.on_click(self._on_parse)
        self._select_all_btn.on_click(self._on_select_all)
        self._select_none_btn.on_click(self._on_select_none)
        self._back_btn.on_click(self._on_back)
        self._import_btn.on_click(self._on_import)

    def open(self) -> None:
        if not self._busy:
            self._reset_view()
        self._dialog.open()

    def close(self) -> None:
        if self._busy:
            return
        self._dialog.close()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        if self._dialog.is_deleted:
            return
        # Prevent Esc/backdrop dismissal while parsing or committing posts.
        if busy:
            self._dialog.props("persistent")
        else:
            self._dialog.props(remove="persistent")

    def _on_hide(self) -> None:
        if not self._busy:
            self._reset_view()

    def _on_back(self) -> None:
        if self._busy:
            return
        self._reset_view()

    def _reset_view(self) -> None:
        self._state.reset()
        self._checkboxes.clear()
        self._summary_row.clear()
        self._posts_box.clear()
        self._errors_box.clear()
        self._errors_expansion.set_value(False)
        self._errors_expansion.set_visibility(False)
        self._upload_widget.reset()
        self._path_input.set_value("")
        self._preview_view.set_visibility(False)
        self._upload_view.set_visibility(True)

    def _show_preview(self, res: CsvImporterPrepareResult) -> None:
        self._summary_row.clear()
        self._posts_box.clear()
        self._checkboxes.clear()

        with self._summary_row:
            primitives.pill(f"Valid: {len(res.posts)}", tone="published")
            if res.parsing_errors:
                primitives.pill(
                    f"Parse errors: {len(res.parsing_errors)}", tone="draft"
                )
            if res.mapping_errors:
                primitives.pill(f"Map errors: {len(res.mapping_errors)}", tone="draft")

        _render_errors(self._errors_box, self._errors_expansion, res)

        with self._posts_box:
            if not res.posts:
                primitives.text("No valid posts found in this CSV.", tone="empty")
            for idx, post in enumerate(res.posts):
                tag_badge = f"{len(post.hashtags)} tag(s)" if post.hashtags else None

                def _on_toggle(checked: bool, _cb: ui.checkbox, i: int = idx) -> None:
                    self._state.toggle(i, checked)

                _, cb = post_cards.expandable_post_card(
                    post,
                    selected=idx in self._state.selected_indices,
                    on_toggle=_on_toggle,
                    badge_text=tag_badge,
                )
                self._checkboxes.append(cb)

        self._import_btn.set_enabled(bool(res.posts))
        self._upload_view.set_visibility(False)
        self._preview_view.set_visibility(True)

    async def _on_upload(self, e: events.UploadEventArguments) -> None:
        if self._busy:
            return
        data = await e.file.read()
        if self._dialog.is_deleted or self._busy:
            return
        try:
            raw_csv = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self._upload_widget.reset()
            self._state.clear_upload()
            self._path_input.set_value("")
            primitives.notify("Uploaded file is not valid UTF-8 text.", type="negative")
            return
        filename = e.file.name.strip()
        self._state.set_uploaded(filename, raw_csv)
        self._path_input.set_value(filename)

    def _on_upload_removed(self) -> None:
        if self._busy:
            return
        previous = self._state.uploaded_filename
        self._state.clear_upload()
        if previous and (self._path_input.value or "").strip() == previous:
            self._path_input.set_value("")

    async def _on_parse(self) -> None:
        if self._busy:
            return
        raw_path = (self._path_input.value or "").strip()
        if not raw_path:
            primitives.notify(
                "Upload a CSV file or enter a path first.", type="warning"
            )
            return

        if (
            self._state.uploaded_csv_text is not None
            and raw_path == self._state.uploaded_filename
        ):
            raw_csv = self._state.uploaded_csv_text

            def _run_parse() -> CsvImporterPrepareResult:
                return self._ctx.csv_importer.prepare_text(raw_csv)
        else:
            csv_path = Path(raw_path).expanduser()
            if not csv_path.is_file():
                primitives.notify(f"File not found: {csv_path}", type="negative")
                return

            def _run_parse() -> CsvImporterPrepareResult:
                return self._ctx.csv_importer.prepare(csv_path)

        async def _parse() -> None:
            self._set_busy(True)
            try:
                prepared = await run_blocking(_run_parse, ctx=self._ctx)
            except (csv.Error, UnicodeDecodeError, OSError) as exc:
                if self._dialog.is_deleted:
                    return
                primitives.notify(f"Failed to read CSV: {exc}", type="negative")
                return
            finally:
                self._set_busy(False)
            if self._dialog.is_deleted:
                return
            self._state.set_prepared(prepared)
            self._show_preview(prepared)

        await layout.run_with_disabled([self._parse_btn], _parse)

    async def _on_import(self) -> None:
        if self._busy:
            return
        selected = self._state.selected_posts()
        if not selected:
            primitives.notify("Select at least one post to import.", type="warning")
            return

        async def _import() -> None:
            self._set_busy(True)
            committed_count: int | None = None
            try:
                result = await layout.run_with_embedding_feedback(
                    self._ctx,
                    lambda: self._ctx.csv_importer.commit_posts(selected),
                )
                committed_count = result.committed_count
            except Exception as exc:
                if not self._dialog.is_deleted:
                    primitives.notify(f"Failed to import posts: {exc}", type="negative")
                return
            finally:
                if committed_count is not None and not self._dialog.is_deleted:
                    # Notify before clearing containers and closing the modal.
                    primitives.notify(
                        f"Imported {committed_count} post(s) into your archive.",
                        type="positive",
                    )
                    self._reset_view()
                self._set_busy(False)

            if self._dialog.is_deleted:
                return
            self.close()
            self._ctx.notify_posts_changed()
            if self._on_imported is not None:
                await self._on_imported()

        await layout.run_with_disabled(
            [
                self._import_btn,
                self._back_btn,
                self._select_all_btn,
                self._select_none_btn,
            ],
            _import,
        )

    def _on_select_all(self) -> None:
        if self._busy:
            return
        self._state.select_all()
        for cb in self._checkboxes:
            cb.set_value(True)

    def _on_select_none(self) -> None:
        if self._busy:
            return
        self._state.select_none()
        for cb in self._checkboxes:
            cb.set_value(False)
