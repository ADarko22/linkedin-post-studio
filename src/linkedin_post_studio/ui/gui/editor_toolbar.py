from __future__ import annotations

from typing import Literal

from nicegui import ui

from linkedin_post_studio.ui.gui import primitives
from linkedin_post_studio.ui.gui.helpers import (
    apply_unicode_style_to_selection,
    find_textarea_js,
    utf16_offset,
)


def formatting_toolbar(
    editor: ui.textarea,
    *,
    include_copy: bool = True,
) -> ui.row:
    """Compact Unicode Bold/Italic selection toolbar (+ optional Copy) for a textarea."""

    async def _apply_style(style: Literal["bold", "italic"]) -> None:
        selection = await ui.run_javascript(
            "(() => { "
            f"{find_textarea_js(editor.id)} "
            "if (!el) return [0, 0]; "
            "const val = el.value ?? ''; "
            "const s16 = el.selectionStart ?? 0; "
            "const e16 = el.selectionEnd ?? 0; "
            "return [Array.from(val.slice(0, s16)).length, "
            "Array.from(val.slice(0, e16)).length]; })()"
        )
        if not isinstance(selection, list) or len(selection) != 2:
            return
        start, end = int(selection[0]), int(selection[1])
        current = str(editor.value or "")
        new_text, new_start, new_end = apply_unicode_style_to_selection(
            current, start, end, style
        )
        if new_start == new_end:
            primitives.notify("Select text to format.", type="info")
            return
        editor.set_value(new_text)
        s16 = utf16_offset(new_text, new_start)
        e16 = utf16_offset(new_text, new_end)
        await ui.run_javascript(
            "(() => { "
            f"{find_textarea_js(editor.id)} "
            "if (el) { requestAnimationFrame(() => { "
            f"el.focus(); el.setSelectionRange({s16}, {e16}); }}); }} }})()"
        )

    def _copy_editor() -> None:
        text = str(editor.value or "")
        if not text.strip():
            primitives.notify("Nothing to copy.", type="warning")
            return
        ui.clipboard.write(text)
        primitives.notify("Copied to clipboard.", type="positive")

    with primitives.row(full_width=False, gap="xs", shrink=True) as toolbar:
        primitives.icon_button(
            "format_bold",
            tooltip="Bold (Unicode)",
            on_click=lambda: _apply_style("bold"),
        )
        primitives.icon_button(
            "format_italic",
            tooltip="Italic (Unicode)",
            on_click=lambda: _apply_style("italic"),
        )
        if include_copy:
            primitives.icon_button(
                "content_copy",
                tooltip="Copy to clipboard",
                on_click=_copy_editor,
            )
    return toolbar
