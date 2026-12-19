from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from linkedin_post_studio.adapters.embedding import embedding_generator
from linkedin_post_studio.config import EmbeddingSettings


def _make_fake_torch(
    *, cuda_available: bool, mps_available: bool | None
) -> SimpleNamespace:
    cuda = SimpleNamespace(is_available=lambda: cuda_available)
    backends = (
        SimpleNamespace()
        if mps_available is None
        else SimpleNamespace(mps=SimpleNamespace(is_available=lambda: mps_available))
    )
    return SimpleNamespace(cuda=cuda, backends=backends)


def _patch_torch(monkeypatch: pytest.MonkeyPatch, fake_torch: SimpleNamespace) -> None:
    monkeypatch.setitem(sys.modules, "torch", fake_torch)


class _RecordingSentenceTransformer:
    def __init__(
        self,
        init_calls: list[tuple[tuple[Any, ...], dict[str, Any]]],
        saved_paths: list[str],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self._saved_paths = saved_paths
        init_calls.append((args, kwargs))

    def save(self, path: str) -> None:
        self._saved_paths.append(path)
        (Path(path) / "config.json").write_text("{}", encoding="utf-8")

    def encode(self, _text: str, **_kwargs: Any) -> list[float]:
        return [0.1, 0.2]


def _patch_recording_transformer(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[tuple[tuple[Any, ...], dict[str, Any]]], list[str]]:
    init_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    saved_paths: list[str] = []
    monkeypatch.setattr(
        embedding_generator,
        "SentenceTransformer",
        lambda *args, **kwargs: _RecordingSentenceTransformer(
            init_calls, saved_paths, *args, **kwargs
        ),
    )
    return init_calls, saved_paths


@pytest.mark.parametrize(
    ("cuda_available", "mps_available", "expected_device"),
    [
        (True, True, "cuda"),
        (False, True, "mps"),
        (False, False, "cpu"),
        (False, None, "cpu"),
    ],
)
def test_resolve_torch_device_auto_fallback(
    monkeypatch: pytest.MonkeyPatch,
    cuda_available: bool,
    mps_available: bool | None,
    expected_device: str,
) -> None:
    _patch_torch(
        monkeypatch,
        _make_fake_torch(cuda_available=cuda_available, mps_available=mps_available),
    )
    assert embedding_generator.resolve_torch_device("auto") == expected_device


@pytest.mark.parametrize("explicit_device", ["cpu", "mps", "cuda"])
def test_resolve_torch_device_explicit_passthrough(explicit_device: str) -> None:
    assert embedding_generator.resolve_torch_device(explicit_device) == explicit_device


def test_is_embedding_model_cached_distinguishes_missing_empty_populated_and_file(
    tmp_path: Path,
) -> None:
    missing_dir = tmp_path / "missing"
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    populated_dir = tmp_path / "populated"
    populated_dir.mkdir()
    (populated_dir / "config.json").write_text("{}", encoding="utf-8")
    regular_file = tmp_path / "not_a_dir"
    regular_file.write_text("data", encoding="utf-8")

    assert not embedding_generator.is_embedding_model_cached(
        EmbeddingSettings(local_model_path=missing_dir)
    )
    assert not embedding_generator.is_embedding_model_cached(
        EmbeddingSettings(local_model_path=empty_dir)
    )
    assert embedding_generator.is_embedding_model_cached(
        EmbeddingSettings(local_model_path=populated_dir)
    )
    assert not embedding_generator.is_embedding_model_cached(
        EmbeddingSettings(local_model_path=regular_file)
    )


def test_embedding_generator_loads_lazily_and_reuses_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    init_calls, _saved_paths = _patch_recording_transformer(monkeypatch)
    local_model_path = tmp_path / "models" / "all-MiniLM-L6-v2"
    local_model_path.mkdir(parents=True)
    (local_model_path / "config.json").write_text("{}", encoding="utf-8")
    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=local_model_path,
        device="cpu",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)

    assert init_calls == []
    assert generator.is_loaded is False

    first = generator.embed_text("hello")
    assert len(init_calls) == 1
    assert generator.is_loaded is True
    assert first.dimensions == 2

    second = generator.embed_text("world")
    assert len(init_calls) == 1
    assert generator.is_loaded is True
    assert second.dimensions == 2


def test_embedding_generator_cache_miss_downloads_once_and_saves_weights(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_torch(
        monkeypatch, _make_fake_torch(cuda_available=False, mps_available=True)
    )
    init_calls, saved_paths = _patch_recording_transformer(monkeypatch)

    local_model_path = tmp_path / "nested" / "models" / "all-MiniLM-L6-v2"
    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=local_model_path,
        device="auto",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)
    assert generator.is_loaded is False
    assert init_calls == []

    generator.embed_text("hello")

    assert generator.is_loaded is True
    assert init_calls == [(("all-MiniLM-L6-v2",), {"device": "mps"})]
    assert len(saved_paths) == 1
    assert embedding_generator.is_embedding_model_cached(settings)
    assert list(local_model_path.parent.iterdir()) == [local_model_path]


@pytest.mark.parametrize("use_symlink", [False, True])
def test_embedding_generator_failed_save_leaves_no_partial_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, use_symlink: bool
) -> None:
    class _FailingSaveTransformer:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def save(self, path: str) -> None:
            (Path(path) / "partial.bin").write_text("incomplete", encoding="utf-8")
            raise OSError("disk full")

        def encode(self, _text: str, **_kwargs: Any) -> list[float]:
            return [0.1, 0.2]

    monkeypatch.setattr(
        embedding_generator, "SentenceTransformer", _FailingSaveTransformer
    )

    models_root = tmp_path / "models"
    local_model_path = models_root / "all-MiniLM-L6-v2"
    target_dir = tmp_path / "external-target"
    if use_symlink:
        models_root.mkdir(parents=True)
        target_dir.mkdir()
        local_model_path.symlink_to(target_dir, target_is_directory=True)

    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=local_model_path,
        device="cpu",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)
    with pytest.raises(OSError, match="disk full"):
        generator.embed_text("hello")

    assert generator.is_loaded is False
    assert not embedding_generator.is_embedding_model_cached(settings)
    if use_symlink:
        assert local_model_path.is_symlink()
        assert list(target_dir.iterdir()) == []
    else:
        assert not models_root.exists() or list(models_root.iterdir()) == []


def test_embedding_generator_cache_hit_loads_from_local_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    init_calls, saved_paths = _patch_recording_transformer(monkeypatch)

    local_model_path = tmp_path / "models" / "all-MiniLM-L6-v2"
    local_model_path.mkdir(parents=True)
    (local_model_path / "config.json").write_text("{}", encoding="utf-8")
    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=local_model_path,
        device="cpu",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)
    generator.embed_text("hello")

    assert generator.is_loaded is True
    assert init_calls == [
        ((), {"model_name_or_path": str(local_model_path), "device": "cpu"})
    ]
    assert saved_paths == []


def test_embedding_generator_cache_miss_fails_fast_on_regular_file_before_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    init_calls, saved_paths = _patch_recording_transformer(monkeypatch)

    regular_file = tmp_path / "models" / "all-MiniLM-L6-v2"
    regular_file.parent.mkdir(parents=True)
    regular_file.write_text("not a directory", encoding="utf-8")
    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=regular_file,
        device="cpu",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)
    with pytest.raises(NotADirectoryError):
        generator.embed_text("hello")

    assert generator.is_loaded is False
    assert init_calls == []
    assert saved_paths == []


def test_embedding_generator_cache_miss_saves_into_symlink_to_empty_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    init_calls, _saved_paths = _patch_recording_transformer(monkeypatch)

    target_dir = tmp_path / "real_storage" / "all-MiniLM-L6-v2"
    target_dir.mkdir(parents=True)
    symlink_path = tmp_path / "models" / "all-MiniLM-L6-v2"
    symlink_path.parent.mkdir(parents=True)
    symlink_path.symlink_to(target_dir, target_is_directory=True)
    settings = EmbeddingSettings(
        model_name="all-MiniLM-L6-v2",
        local_model_path=symlink_path,
        device="cpu",
    )

    generator = embedding_generator.PyTorchEmbeddingGenerator(settings)
    generator.embed_text("hello")

    assert generator.is_loaded is True
    assert init_calls == [(("all-MiniLM-L6-v2",), {"device": "cpu"})]
    assert symlink_path.is_symlink()
    assert embedding_generator.is_embedding_model_cached(settings)
    assert (target_dir / "config.json").exists()
