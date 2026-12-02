"""Unit tests for word/syllable spectral boundary snapping and pipeline wiring."""
from __future__ import annotations

import numpy as np

from allegro_lyric_sync.audio.spectral_snap import (
    SpectralSnapConfig,
    compute_vocal_boundary_curve,
    snap_segments_to_spectrum,
)
from allegro_lyric_sync.cli import build_parser
from allegro_lyric_sync.inference.prompt import SyncResult, WordSegment
from allegro_lyric_sync.pipeline import LyricSyncPipeline


def _tone(freq_hz: float, duration_sec: float, sr: int = 16000, amp: float = 0.4) -> np.ndarray:
    t = np.arange(int(round(duration_sec * sr)), dtype=np.float64) / float(sr)
    return amp * np.sin(2.0 * np.pi * freq_hz * t)


def test_spectral_flux_snaps_lagging_boundary() -> None:
    sr = 16000
    # True transition from 300 Hz vowel to 1500 Hz harmonic/consonant at 0.50 s
    wav = np.concatenate([_tone(300.0, 0.50, sr), _tone(1500.0, 0.50, sr)])
    # Initial CTC boundary lags behind at 0.56 s
    segments = [
        {
            "text": "あか",
            "start": 0.10,
            "end": 0.90,
            "words": [
                {"word": "あ", "start": 0.10, "end": 0.56},
                {"word": "か", "start": 0.56, "end": 0.90},
            ],
        }
    ]

    stats = snap_segments_to_spectrum(segments, (wav, sr))
    assert stats.total_boundaries == 1
    assert stats.snapped_boundaries == 1

    words = segments[0]["words"]
    assert abs(words[0]["end"] - 0.50) <= 0.025
    assert words[0]["end"] == words[1]["start"]
    assert segments[0]["start"] == 0.10
    assert segments[0]["end"] == 0.90


def test_energy_dip_snaps_lagging_boundary() -> None:
    sr = 16000
    # Two syllables at same 440 Hz pitch separated by a 30 ms energy dip centered at 0.50 s
    pre = _tone(440.0, 0.485, sr, amp=0.5)
    dip = _tone(440.0, 0.030, sr, amp=0.02)
    post = _tone(440.0, 0.485, sr, amp=0.5)
    wav = np.concatenate([pre, dip, post])

    segments = [
        {
            "text": "ああ",
            "start": 0.10,
            "end": 0.90,
            "words": [
                {"word": "あ", "start": 0.10, "end": 0.55},
                {"word": "あ", "start": 0.55, "end": 0.90},
            ],
        }
    ]

    stats = snap_segments_to_spectrum(segments, (wav, sr))
    assert stats.total_boundaries == 1
    assert stats.snapped_boundaries == 1
    assert abs(segments[0]["words"][0]["end"] - 0.50) <= 0.025
    assert segments[0]["words"][0]["end"] == segments[0]["words"][1]["start"]


def test_flat_steady_tone_never_snaps() -> None:
    sr = 16000
    wav = _tone(440.0, 1.0, sr, amp=0.4)
    segments = [
        {
            "text": "あいう",
            "start": 0.10,
            "end": 0.90,
            "words": [
                {"word": "あ", "start": 0.10, "end": 0.35},
                {"word": "い", "start": 0.35, "end": 0.65},
                {"word": "う", "start": 0.65, "end": 0.90},
            ],
        }
    ]

    stats = snap_segments_to_spectrum(segments, (wav, sr))
    assert stats.total_boundaries == 2
    assert stats.snapped_boundaries == 0
    assert segments[0]["words"][0]["end"] == 0.35
    assert segments[0]["words"][1]["end"] == 0.65


def test_empty_and_silent_audio_are_safe() -> None:
    segments = [
        {
            "text": "あか",
            "start": 0.10,
            "end": 0.90,
            "words": [
                {"word": "あ", "start": 0.10, "end": 0.50},
                {"word": "か", "start": 0.50, "end": 0.90},
            ],
        }
    ]

    times, scores = compute_vocal_boundary_curve(np.zeros(0), 16000)
    assert times.size == 0 and scores.size == 0

    stats_empty = snap_segments_to_spectrum(segments, (np.zeros(0), 16000))
    assert stats_empty.snapped_boundaries == 0

    stats_silent = snap_segments_to_spectrum(segments, (np.zeros(16000), 16000))
    assert stats_silent.snapped_boundaries == 0
    assert segments[0]["words"][0]["end"] == 0.50


def test_monotonicity_and_min_seg_duration_on_dense_syllables() -> None:
    sr = 16000
    # Dense transitions every 150 ms
    wav = np.concatenate(
        [
            _tone(300.0, 0.25, sr),
            _tone(1200.0, 0.15, sr),
            _tone(400.0, 0.15, sr),
            _tone(1600.0, 0.45, sr),
        ]
    )
    cfg = SpectralSnapConfig(min_seg_sec=0.04, max_shift_sec=0.10)
    words = [
        {"word": "1", "start": 0.10, "end": 0.22},
        {"word": "2", "start": 0.22, "end": 0.36},
        {"word": "3", "start": 0.36, "end": 0.52},
        {"word": "4", "start": 0.52, "end": 0.90},
    ]
    segments = [{"text": "1234", "start": 0.10, "end": 0.90, "words": words}]

    snap_segments_to_spectrum(segments, (wav, sr), cfg)
    for idx, w in enumerate(words):
        assert w["end"] - w["start"] >= cfg.min_seg_sec - 1e-4
        if idx > 0:
            assert w["start"] >= words[idx - 1]["end"] - 1e-6


def test_snaps_words_pron_segs_and_pron_segments() -> None:
    sr = 16000
    wav = np.concatenate([_tone(300.0, 0.50, sr), _tone(1500.0, 0.50, sr)])
    segments = [
        {
            "text": "あか",
            "start": 0.10,
            "end": 0.90,
            "words": [
                {"word": "あ", "start": 0.10, "end": 0.56},
                {"word": "か", "start": 0.56, "end": 0.90},
            ],
            "pron_segs": {
                "romaji": [
                    {"text": "a", "start": 0.10, "end": 0.56},
                    {"text": "ka", "start": 0.56, "end": 0.90},
                ]
            },
            "pron_segments": [
                {"text": "아", "start": 0.10, "end": 0.56},
                {"text": "카", "start": 0.56, "end": 0.90},
            ],
        }
    ]

    stats = snap_segments_to_spectrum(segments, (wav, sr))
    assert stats.total_boundaries == 3
    assert stats.snapped_boundaries == 3
    assert abs(segments[0]["words"][0]["end"] - 0.50) <= 0.025
    assert abs(segments[0]["pron_segs"]["romaji"][0]["end"] - 0.50) <= 0.025
    assert abs(segments[0]["pron_segments"][0]["end"] - 0.50) <= 0.025


def test_pipeline_finish_respects_spectral_snap_flag() -> None:
    sr = 16000
    vocals_wav = np.concatenate([_tone(300.0, 0.50, sr), _tone(1500.0, 0.50, sr)])
    # Flat mix audio vs. sharp transition vocals stem — verifies vocals takes precedence
    mix_wav = _tone(440.0, 1.0, sr)

    class FakeAudio:
        def __init__(self, waveform: np.ndarray, sample_rate: int) -> None:
            self.waveform = waveform
            self.sample_rate = sample_rate

    class FakeEngine:
        ENGINE_TYPE = "fake"

    def make_results() -> list[SyncResult]:
        return [
            SyncResult(
                text="あか",
                start_time=0.10,
                end_time=0.90,
                word_segments=[
                    WordSegment(word="あ", start=0.10, end=0.56, confidence=0.9),
                    WordSegment(word="か", start=0.56, end=0.90, confidence=0.9),
                ],
            )
        ]

    pipeline = LyricSyncPipeline(settings=object())

    off_outcome = pipeline._finish(
        make_results(), {}, "heavy", FakeEngine(), FakeAudio(mix_wav, sr), "ja",
        {}, with_melody=False, vocals=FakeAudio(vocals_wav, sr),
        spectral_snap=False, qwen_rescue=False,
    )
    assert "spectral_snap" not in off_outcome.routing
    assert off_outcome.segments[0]["words"][0]["end"] == 0.56

    on_outcome = pipeline._finish(
        make_results(), {}, "heavy", FakeEngine(), FakeAudio(mix_wav, sr), "ja",
        {}, with_melody=False, vocals=FakeAudio(vocals_wav, sr),
        spectral_snap=True, qwen_rescue=False,
    )
    snap_info = on_outcome.routing["spectral_snap"]
    assert snap_info["source"] == "vocals"
    assert snap_info["snapped_boundaries"] >= 1
    assert abs(on_outcome.segments[0]["words"][0]["end"] - 0.50) <= 0.025


def test_cli_parses_spectral_snap_flag() -> None:
    parser = build_parser()
    default_args = parser.parse_args(["run", "song.mp4", "lyrics.txt"])
    assert default_args.spectral_snap is False

    enabled_args = parser.parse_args(["run", "song.mp4", "lyrics.txt", "--spectral-snap"])
    assert enabled_args.spectral_snap is True
