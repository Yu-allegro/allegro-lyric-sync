"""Tests for lightweight waveform generation and Windows MCI audio player."""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import pytest

from allegro_lyric_sync.audio_preview import (
    WaveAudioPlayer,
    compute_waveform_peaks,
    prepare_preview_audio,
    preview_cache_wav_path,
)


def _write_test_wav(path: Path, duration_sec: float = 0.4, sr: int = 16000) -> Path:
    n_samples = int(round(duration_sec * sr))
    frames = bytearray()
    for i in range(n_samples):
        if i < n_samples // 2:
            val = 0
        else:
            val = int(16000 * math.sin(2.0 * math.pi * 440.0 * i / sr))
        frames.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


def test_compute_waveform_peaks_and_direct_wav(tmp_path):
    wav = _write_test_wav(tmp_path / "sample.wav", duration_sec=0.4, sr=16000)
    wf = prepare_preview_audio(wav, cache_dir=tmp_path / "cache", bin_sec=0.01)
    assert wf.wav_path == wav.resolve()
    assert wf.duration == pytest.approx(0.4, abs=1e-3)
    assert len(wf.peaks) == 40
    # First half is silence, second half has 440Hz tone near 1.0 peak.
    assert float(wf.peaks[:18].max()) == 0.0
    assert float(wf.peaks[22:].max()) > 0.9

    direct = compute_waveform_peaks(wav, bin_sec=0.02)
    assert len(direct.peaks) == 20


def test_prepare_preview_audio_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        prepare_preview_audio(tmp_path / "missing.mp4")


def test_preview_cache_wav_path_deterministic(tmp_path):
    media = tmp_path / "song.mp4"
    media.write_bytes(b"fake-media")
    p1 = preview_cache_wav_path(media, cache_dir=tmp_path / "cache")
    p2 = preview_cache_wav_path(media, cache_dir=tmp_path / "cache")
    assert p1 == p2
    assert p1.suffix == ".wav"


def test_wave_audio_player_lifecycle(tmp_path):
    wav = _write_test_wav(tmp_path / "play.wav", duration_sec=0.2, sr=24000)
    player = WaveAudioPlayer()
    try:
        loaded = player.load(wav)
        if loaded:
            assert player.is_loaded
            assert player.duration == pytest.approx(0.2, abs=0.02)
            assert player.position() >= 0.0
    finally:
        player.close()
    assert not player.is_loaded
    assert player.duration == 0.0
