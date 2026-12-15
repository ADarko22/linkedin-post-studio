import logging
import shutil
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sentence_transformers import SentenceTransformer

from linkedin_idea_to_post.config import EmbeddingSettings
from linkedin_idea_to_post.domain.embedding import EmbeddingGenerator, TextEmbedding
from linkedin_idea_to_post.domain.post import Post, PostEmbedding
from linkedin_idea_to_post.domain.post_helpers import sanitize_body

logger = logging.getLogger(__name__)


def resolve_torch_device(device: str) -> str:
    """Resolve 'auto' to the best available PyTorch accelerator; pass explicit devices through."""
    if device != "auto":
        return device

    import torch

    if torch.cuda.is_available():
        return "cuda"
    mps_backend = getattr(torch.backends, "mps", None)
    if mps_backend is not None and mps_backend.is_available():
        return "mps"
    return "cpu"


def is_embedding_model_cached(embedding_settings: EmbeddingSettings) -> bool:
    """Return True when the configured local embedding model directory is populated."""
    local_model_path = embedding_settings.local_model_path
    return local_model_path.is_dir() and any(local_model_path.iterdir())


def _cleanup_partial_model_dir(local_model_path: Path) -> None:
    """Remove partial artifacts so is_embedding_model_cached() never sees a broken dir."""
    if not local_model_path.is_symlink():
        shutil.rmtree(local_model_path, ignore_errors=True)
        return
    # Preserve the symlink itself and only remove partial files written into its target.
    with suppress(OSError):
        for child in local_model_path.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                with suppress(OSError):
                    child.unlink(missing_ok=True)


def _load_or_download_model(
    embedding_settings: EmbeddingSettings,
    resolved_device: str,
) -> SentenceTransformer:
    local_model_path = embedding_settings.local_model_path
    if is_embedding_model_cached(embedding_settings):
        return SentenceTransformer(
            model_name_or_path=str(local_model_path),
            device=resolved_device,
        )
    if local_model_path.exists(follow_symlinks=False) and not local_model_path.is_dir():
        raise NotADirectoryError(
            f"Embedding model path exists and is not a directory: {local_model_path}"
        )

    logger.info(
        "Downloading embedding model '%s' to %s...",
        embedding_settings.model_name,
        local_model_path,
    )
    model = SentenceTransformer(embedding_settings.model_name, device=resolved_device)
    local_model_path.mkdir(parents=True, exist_ok=True)
    try:
        model.save(str(local_model_path))
    except BaseException:
        _cleanup_partial_model_dir(local_model_path)
        raise
    return model


class PyTorchEmbeddingGenerator(EmbeddingGenerator):
    def __init__(
        self,
        embedding_settings: EmbeddingSettings,
        timestamp_provider: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._embedding_settings = embedding_settings
        self._timestamp_provider = timestamp_provider
        self._sentence_transformer: SentenceTransformer | None = None
        self._load_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._sentence_transformer is not None

    def _get_model(self) -> SentenceTransformer:
        if (model := self._sentence_transformer) is not None:
            return model
        with self._load_lock:
            if (model := self._sentence_transformer) is not None:
                return model
            resolved_device = resolve_torch_device(self._embedding_settings.device)
            model = _load_or_download_model(self._embedding_settings, resolved_device)
            self._sentence_transformer = model
            return model

    def generate(self, post: Post) -> PostEmbedding:
        # Embed NFKD-sanitized body so Unicode styling does not degrade semantic vectors
        embeddings = self._get_model().encode(
            sanitize_body(post.body), convert_to_numpy=True
        )
        embedding_vector = np.asarray(embeddings, dtype=np.float32).tolist()
        now = self._timestamp_provider()
        return PostEmbedding(
            post_id=post.id,
            embedding_model=self._embedding_settings.model_name,
            dimensions=len(embedding_vector),
            vector=embedding_vector,
            created_at=now,
            updated_at=now,
        )

    def embed_text(self, text: str) -> TextEmbedding:
        embeddings = self._get_model().encode(text, convert_to_numpy=True)
        embedding_vector = np.asarray(embeddings, dtype=np.float32).tolist()
        return TextEmbedding(
            vector=embedding_vector,
            embedding_model=self._embedding_settings.model_name,
            dimensions=len(embedding_vector),
        )

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        if not texts:
            return []
        embeddings = self._get_model().encode(list(texts), convert_to_numpy=True)
        matrix = np.atleast_2d(np.asarray(embeddings, dtype=np.float32))
        model_name = self._embedding_settings.model_name
        return [
            TextEmbedding(
                vector=vector,
                embedding_model=model_name,
                dimensions=len(vector),
            )
            for vector in matrix.tolist()
        ]
