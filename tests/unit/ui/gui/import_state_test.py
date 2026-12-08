from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

from linkedin_idea_to_post.domain.post import Post, PostOrigin, PostStatus
from linkedin_idea_to_post.ui.gui import import_state
from linkedin_idea_to_post.ui.gui.import_state import (
    LINKEDIN_DATA_EXPORT_URL,
    ImportState,
)
from linkedin_idea_to_post.use_case.linkedin_ingestion.model import (
    CsvImporterPrepareResult,
)


def _make_post(idx: int) -> Post:
    return Post(
        id=UUID(int=idx),
        url=None,
        body=f"Post body {idx}",
        hashtags=set(),
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
        updated_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
    )


def test_import_state_selection_upload_buffer_and_reset() -> None:
    posts = [_make_post(1), _make_post(2), _make_post(3)]
    res = CsvImporterPrepareResult(posts=posts, parsing_errors=[], mapping_errors=[])

    state = ImportState()
    assert state.selected_posts() == []
    state.select_all()
    assert state.selected_posts() == []
    state.toggle(0, True)
    assert state.selected_indices == set()

    state.set_uploaded("Shares.csv", "Date,ShareLink,ShareCommentary\n")
    assert state.uploaded_filename == "Shares.csv"
    assert state.uploaded_csv_text == "Date,ShareLink,ShareCommentary\n"
    state.clear_upload()
    assert state.uploaded_filename is None
    assert state.uploaded_csv_text is None
    state.set_uploaded("Shares.csv", "Date,ShareLink,ShareCommentary\n")

    state.set_prepared(res)
    assert state.selected_indices == {0, 1, 2}
    assert state.selected_posts() == posts

    state.toggle(1, False)
    assert state.selected_posts() == [posts[0], posts[2]]
    state.toggle(1, True)
    assert state.selected_posts() == posts
    state.toggle(99, True)
    assert state.selected_indices == {0, 1, 2}

    state.select_none()
    assert state.selected_posts() == []

    state.select_all()
    assert state.selected_posts() == posts

    state.reset()
    assert state.prepared is None
    assert state.selected_posts() == []
    assert state.uploaded_filename is None
    assert state.uploaded_csv_text is None


def test_linkedin_data_export_url_and_no_nicegui_imports() -> None:
    parsed = urlparse(LINKEDIN_DATA_EXPORT_URL)
    assert parsed.scheme == "https"
    assert parsed.netloc == "www.linkedin.com"
    assert "download-my-data" in parsed.path

    assert import_state.__file__ is not None
    tree = ast.parse(Path(import_state.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("nicegui")
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("nicegui")
            for alias in node.names:
                assert not f"{node.module}.{alias.name}".startswith("nicegui")
