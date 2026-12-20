"""Crew subclass that disables CrewAI's on-disk task-output SQLite cache."""

from __future__ import annotations

from typing import Any

from crewai import Crew
from pydantic import PrivateAttr


class _NoopTaskOutputStorageHandler:
    """In-memory no-op replacement for CrewAI's SQLite task-output storage.

    CrewAI's default ``TaskOutputStorageHandler`` unconditionally creates
    ``latest_kickoff_task_outputs.db`` inside the OS app-data directory on every
    crew initialization and kickoff. LinkedIn Post Studio never replays CrewAI
    runs from that database, so disabling it avoids stray SQLite files and lock
    contention in ``APP_DIR``.
    """

    def update(self, task_index: int, log: dict[str, Any]) -> None:
        return None

    def add(
        self,
        task: Any,
        output: dict[str, Any],
        task_index: int,
        inputs: dict[str, Any] | None = None,
        was_replayed: bool = False,
    ) -> None:
        return None

    def reset(self) -> None:
        return None

    def load(self) -> list[dict[str, Any]]:
        return []


class EphemeralCrew(Crew):
    """CrewAI ``Crew`` that keeps task outputs ephemeral instead of writing to disk."""

    _task_output_handler: Any = PrivateAttr(
        default_factory=_NoopTaskOutputStorageHandler
    )
