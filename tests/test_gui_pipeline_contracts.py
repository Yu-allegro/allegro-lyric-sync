"""GUI 与 pipeline 之间最容易静默接错的参数契约。"""
from __future__ import annotations

from pathlib import Path

import pytest

from allegro_lyric_sync.gui import pipeline_min_depth
from allegro_lyric_sync.pipeline import (
    LyricSyncPipeline,
    SyncCancelled,
    _ensure_readable_audio,
)


def test_gui_auto_maps_to_pipeline_none() -> None:
    """pipeline 只有收到 None 才按 -11.0 阈值自动路由。"""
    assert pipeline_min_depth("auto") is None
    assert pipeline_min_depth("fast") == "fast"
    assert pipeline_min_depth("heavy") == "heavy"


def test_pipeline_honours_cancel_before_touching_input() -> None:
    pipeline = LyricSyncPipeline(settings=object())
    with pytest.raises(SyncCancelled):
        pipeline.sync_file("missing.mp4", ["歌"], cancel_check=lambda: True)


def test_ffmpeg_lookup_failure_leaves_no_temp_file(tmp_path: Path, monkeypatch) -> None:
    media = tmp_path / "song.mp4"
    media.write_bytes(b"not a real video")
    temp_dir = tmp_path / "temp"

    def unavailable() -> str:
        raise RuntimeError("ffmpeg missing")

    monkeypatch.setattr("allegro_lyric_sync.pipeline._ffmpeg_executable", unavailable)
    with pytest.raises(RuntimeError, match="ffmpeg missing"):
        _ensure_readable_audio(media, temp_dir)
    assert not temp_dir.exists() or list(temp_dir.iterdir()) == []


def test_ensure_readable_audio_caches_by_file_identity(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    media = tmp_path / "song.mp4"
    media.write_bytes(b"video-v1")
    temp_dir = tmp_path / "temp"
    calls = 0

    class FakeProc:
        def __init__(self, out_path: Path) -> None:
            self.returncode = 0
            self.stderr = None
            out_path.write_bytes(b"RIFFfakewav")

        def communicate(self, timeout=None):
            return "", ""

    def fake_popen(cmd, **kwargs):
        nonlocal calls
        calls += 1
        return FakeProc(Path(cmd[-1]))

    monkeypatch.setattr("allegro_lyric_sync.pipeline._ffmpeg_executable", lambda: "ffmpeg")
    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    first, cleanup1 = _ensure_readable_audio(media, temp_dir)
    second, cleanup2 = _ensure_readable_audio(media, temp_dir)
    assert calls == 1
    assert first == second
    assert cleanup1 is None and cleanup2 is None
    assert first.is_file()

    media.write_bytes(b"video-v2-changed-size")
    third, cleanup3 = _ensure_readable_audio(media, temp_dir)
    assert calls == 2
    assert third != first
    assert cleanup3 is None
    assert third.is_file()
