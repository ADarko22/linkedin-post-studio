from __future__ import annotations

from dataclasses import dataclass, field

from linkedin_idea_to_post.domain.post import Post
from linkedin_idea_to_post.use_case.linkedin_ingestion.model import (
    CsvImporterPrepareResult,
)

LINKEDIN_DATA_EXPORT_URL = "https://www.linkedin.com/mypreferences/d/download-my-data"


@dataclass
class ImportState:
    """Pure in-memory selection and upload-buffer state for the CSV import view."""

    prepared: CsvImporterPrepareResult | None = None
    selected_indices: set[int] = field(default_factory=set)
    uploaded_filename: str | None = None
    uploaded_csv_text: str | None = None

    def set_uploaded(self, filename: str, csv_text: str) -> None:
        """Store uploaded CSV contents in memory without writing temporary files."""
        self.uploaded_filename = filename
        self.uploaded_csv_text = csv_text

    def clear_upload(self) -> None:
        """Clear any buffered uploaded CSV file."""
        self.uploaded_filename = None
        self.uploaded_csv_text = None

    def set_prepared(self, res: CsvImporterPrepareResult) -> None:
        self.prepared = res
        self.selected_indices = set(range(len(res.posts)))

    def toggle(self, idx: int, selected: bool) -> None:
        if self.prepared is None or not (0 <= idx < len(self.prepared.posts)):
            return
        if selected:
            self.selected_indices.add(idx)
        else:
            self.selected_indices.discard(idx)

    def select_all(self) -> None:
        if self.prepared is None:
            return
        self.selected_indices = set(range(len(self.prepared.posts)))

    def select_none(self) -> None:
        self.selected_indices.clear()

    def selected_posts(self) -> list[Post]:
        if self.prepared is None:
            return []
        return [
            post
            for idx, post in enumerate(self.prepared.posts)
            if idx in self.selected_indices
        ]

    def reset(self) -> None:
        self.prepared = None
        self.selected_indices.clear()
        self.uploaded_filename = None
        self.uploaded_csv_text = None
