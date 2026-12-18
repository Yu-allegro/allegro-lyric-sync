import shutil
import wave

import pytest

from allegro_lyric_sync import pipeline


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg unavailable")
def test_preview_preserves_duration(tmp_path):
    source = tmp_path / "source.wav"
    target = tmp_path / "preview.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setparams((2, 2, 44100, 0, "NONE", ""))
        audio.writeframes(bytes(44100 * 4))
    pipeline._write_vocal_preview(source, target)
    with wave.open(str(target), "rb") as audio:
        assert audio.getparams()[:4] == (1, 2, 16000, 16000)


def test_preview_failure_is_optional(tmp_path, monkeypatch):
    target = tmp_path / "preview.wav"
    monkeypatch.setattr(pipeline, "_ffmpeg_executable", lambda: str(tmp_path / "missing.exe"))
    pipeline._write_vocal_preview(tmp_path / "source.wav", target)
    assert not target.exists()
