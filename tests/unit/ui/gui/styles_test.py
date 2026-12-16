from __future__ import annotations

import ast
import re
from pathlib import Path

from linkedin_idea_to_post.config import TREND_SOURCE_CATEGORIES
from linkedin_idea_to_post.ui.gui.styles import (
    GLOBAL_CSS,
    LayoutClass,
    area_color_class,
)


def _extract_css_block_vars(css: str, selector: str) -> set[str]:
    match = re.search(rf"{re.escape(selector)}\s*\{{([^}}]*)\}}", css, re.DOTALL)
    assert match is not None, f"Missing CSS block for {selector}"
    return set(re.findall(r"(--li2p-[a-z0-9-]+)\s*:", match.group(1)))


def test_styles_module_does_not_import_nicegui() -> None:
    styles_path = (
        Path(__file__).resolve().parents[4]
        / "src"
        / "linkedin_idea_to_post"
        / "ui"
        / "gui"
        / "styles.py"
    )
    tree = ast.parse(styles_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(alias.name.startswith("nicegui") for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("nicegui")


def test_styles_css_variables_and_tokens() -> None:
    root_vars = _extract_css_block_vars(GLOBAL_CSS, ":root")
    dark_vars = _extract_css_block_vars(GLOBAL_CSS, "body.body--dark")
    referenced_vars = set(re.findall(r"var\((--li2p-[a-z0-9-]+)\)", GLOBAL_CSS))

    assert referenced_vars <= root_vars
    # Every theme-dependent color token defined in :root (excluding font families) exists in dark mode.
    root_theme_vars = {
        name for name in root_vars if not name.startswith("--li2p-font-")
    }
    assert root_theme_vars <= dark_vars

    assert "text-grey-6" not in LayoutClass.FILTER_SECTION_LABEL
    assert "text-grey-6" not in LayoutClass.TABLE_HEADER_LABEL
    assert "text-grey-6" not in LayoutClass.TABLE_SORT_TRIGGER
    assert ".li2p-section-label" in GLOBAL_CSS


def _iter_layout_class_values() -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for name, raw in vars(LayoutClass).items():
        if name.startswith("_"):
            continue
        if isinstance(raw, str):
            values.append((name, raw))
        elif isinstance(raw, dict):
            for key, item in raw.items():
                if isinstance(item, str):
                    values.append((f"{name}[{key!r}]", item))
    return values


def test_layout_class_tokens_reference_defined_css_classes() -> None:
    defined_classes = set(re.findall(r"\.(li2p-[a-z0-9-]+)", GLOBAL_CSS))
    # Preserve compact select styling still used by insights_tab.py.
    assert "li2p-select-compact" in defined_classes
    assert "studio" in LayoutClass.MODAL_WIDTHS

    for attr_name, token in _iter_layout_class_values():
        assert "text-grey-6" not in token, f"Hardcoded grey utility in {attr_name}"
        referenced = re.findall(r"\bli2p-[a-z0-9-]+\b", token)
        missing = [cls for cls in referenced if cls not in defined_classes]
        assert not missing, f"{attr_name} references undefined CSS classes: {missing}"


def test_area_color_class_maps_all_curated_areas_auto_and_custom_to_defined_css() -> (
    None
):
    defined_classes = set(re.findall(r"\.(li2p-[a-z0-9-]+)", GLOBAL_CSS))
    seen_curated: set[str] = set()
    for category in TREND_SOURCE_CATEGORIES:
        cls = area_color_class(category)
        assert cls in defined_classes
        assert area_color_class(category.lower()) == cls
        seen_curated.add(cls)

    assert len(seen_curated) == len(TREND_SOURCE_CATEGORIES)
    assert area_color_class("") == area_color_class("Auto")
    assert area_color_class("Other") == area_color_class("Auto")
    assert area_color_class("Auto") in defined_classes
    assert area_color_class("Custom Niche") in defined_classes
