from __future__ import annotations

import logging
from pathlib import Path

from linkedin_post_studio.config import LoggingSettings
from linkedin_post_studio.logging_setup import configure_file_logging


def test_configure_file_logging_writes_rotates_and_replaces_managed_handler(
    tmp_path: Path,
) -> None:
    app_logger = logging.getLogger("linkedin_post_studio")
    original_handlers = list(app_logger.handlers)
    original_level = app_logger.level

    # Keep a non-managed sentinel handler to verify reconfigure only touches ours.
    sentinel = logging.NullHandler()
    app_logger.addHandler(sentinel)
    try:
        log_path_1 = tmp_path / "nested" / "app.log"
        configured = configure_file_logging(
            LoggingSettings(file_path=log_path_1, max_size_mb=1, backup_count=2),
            max_bytes_override=120,
        )
        assert configured == log_path_1
        assert log_path_1.parent.is_dir()

        child = logging.getLogger("linkedin_post_studio.test_child")
        for idx in range(5):
            child.info("entry %d %s", idx, "x" * 60)

        assert log_path_1.is_file()
        assert (tmp_path / "nested" / "app.log.1").is_file()

        # Reconfiguring to a second file must replace the first handler without duplicating.
        log_path_2 = tmp_path / "second" / "app.log"
        configure_file_logging(
            LoggingSettings(file_path=log_path_2, max_size_mb=2, backup_count=3)
        )
        child.info("single line after reload")

        content_2 = log_path_2.read_text(encoding="utf-8")
        assert content_2.count("single line after reload") == 1
        assert sentinel in app_logger.handlers
    finally:
        for handler in list(app_logger.handlers):
            if handler not in original_handlers:
                app_logger.removeHandler(handler)
                handler.close()
        app_logger.setLevel(original_level)
