from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from linkedin_post_studio.use_case.linkedin_ingestion.csv_importer import CsvImporter
from linkedin_post_studio.use_case.linkedin_ingestion.csv_parser import CsvParser


def test_prepare_text_matches_prepare_file_and_handles_utf8_bom_and_errors(
    tmp_path: Path,
) -> None:
    raw_csv = (
        "\ufeffDate,ShareLink,ShareCommentary\n"
        "2026-03-15 10:00:00,https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7523857626154266624,Hello #python\n"
        "2026-03-16 10:00:00,,Missing URL\n"
        "2026-03-17 10:00:00,https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7519088365242253312\n"
        "not-a-date,https://example.com/bad-url,Bad row\n"
    )
    csv_file = tmp_path / "shares.csv"
    csv_file.write_text(raw_csv, encoding="utf-8")

    importer = CsvImporter(parser=CsvParser(), post_store_manager=MagicMock())
    from_file = importer.prepare(csv_file)
    from_text = importer.prepare_text(raw_csv)

    assert len(from_text.posts) == 1
    assert from_text.posts[0].body == from_file.posts[0].body
    assert from_text.posts[0].id == from_file.posts[0].id
    assert from_text.parsing_errors == from_file.parsing_errors
    assert len(from_text.parsing_errors) == 2
    assert from_text.mapping_errors == from_file.mapping_errors
    assert len(from_text.mapping_errors) == 1


def test_prepare_text_missing_headers_matches_prepare_file(tmp_path: Path) -> None:
    raw_csv = "Date,WrongHeader\n2026-03-15 10:00:00,Hello\n"
    csv_file = tmp_path / "bad_headers.csv"
    csv_file.write_text(raw_csv, encoding="utf-8")

    importer = CsvImporter(parser=CsvParser(), post_store_manager=MagicMock())
    assert importer.prepare_text(raw_csv) == importer.prepare(csv_file)


def test_commit_posts_persists_only_selected_subset_and_commit_delegates() -> None:
    raw_csv = (
        "Date,ShareLink,ShareCommentary\n"
        "2026-03-15 10:00:00,https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7523857626154266624,First\n"
        "2026-03-16 10:00:00,https://www.linkedin.com/feed/update/urn%3Ali%3Ashare%3A7519088365242253312,Second\n"
    )
    manager = MagicMock()
    manager.save_posts.side_effect = lambda posts: len(posts)
    importer = CsvImporter(parser=CsvParser(), post_store_manager=manager)
    prepared = importer.prepare_text(raw_csv)
    assert len(prepared.posts) == 2

    empty_result = importer.commit_posts([])
    assert empty_result.committed_count == 0
    manager.save_posts.assert_called_once_with([])

    manager.reset_mock()
    subset_result = importer.commit_posts([prepared.posts[1]])
    assert subset_result.committed_count == 1
    manager.save_posts.assert_called_once_with([prepared.posts[1]])

    manager.reset_mock()
    full_result = importer.commit(prepared)
    assert full_result.committed_count == 2
    manager.save_posts.assert_called_once_with(prepared.posts)
