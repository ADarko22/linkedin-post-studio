"""Rotating file-logging setup for GUI and desktop-launched sessions."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from linkedin_post_studio.config import LoggingSettings

_LOGGER_NAME = "linkedin_post_studio"
_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
_BYTES_PER_MB = 1024 * 1024
_MANAGED_HANDLER_ATTR = "_lips_managed_file_handler"


def configure_file_logging(
    settings: LoggingSettings,
    *,
    max_bytes_override: int | None = None,
) -> Path:
    """Attach (or replace) a rotating file handler on the app logger.

    Desktop launchers (macOS ``.app``, Linux ``.desktop``, Windows Start Menu)
    run without an attached terminal, so stderr logs are otherwise lost. Tagging
    the handler lets live config reloads swap paths or rotation sizes without
    duplicating log lines or disturbing console/pytest handlers.
    """
    log_path = settings.file_path.expanduser()
    log_path.parent.mkdir(parents=True, exist_ok=True)

    app_logger = logging.getLogger(_LOGGER_NAME)
    managed_handlers = [
        existing
        for existing in app_logger.handlers
        if getattr(existing, _MANAGED_HANDLER_ATTR, False)
    ]
    for existing in managed_handlers:
        app_logger.removeHandler(existing)
        existing.close()

    max_bytes = (
        max_bytes_override
        if max_bytes_override is not None
        else settings.max_size_mb * _BYTES_PER_MB
    )
    handler = RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=settings.backup_count,
        encoding="utf-8",
    )
    handler.setLevel(logging.INFO)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    setattr(handler, _MANAGED_HANDLER_ATTR, True)

    # Lower the package logger threshold only if unset/higher so INFO records reach the file.
    if app_logger.level == logging.NOTSET or app_logger.level > logging.INFO:
        app_logger.setLevel(logging.INFO)
    app_logger.addHandler(handler)
    return log_path
