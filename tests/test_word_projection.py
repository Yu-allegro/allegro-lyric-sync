"""Unit tests for projecting 2-pass kana timings onto original Japanese words."""
from __future__ import annotations

import numpy as np

from allegro_lyric_sync.caption_out import CaptionBlock, to_karaoke_ass
from allegro_lyric_sync.inference.prompt import SyncResult, WordSegment
from allegro_lyric_sync.pipeline import LyricSyncPipeline
from allegro_lyric_sync.word_projection import (
    project_kana_segs_to_words,
    project_segments_words,
)


def test_projects_real_pjsk_line_with_continuous_spans() -> None:
    # Real 2-pass kana timings from 星を探して♭♭ ("見つめた影は居ない")
    kana_segs = [
        {"text": "み", "start": 32.065, "end": 32.286},
        {"text": "つ", "start": 32.286, "end": 32.786},
        {"text": "め", "start": 32.786, "end": 33.026},
        {"text": "た", "start": 33.026, "end": 33.587},
        {"text": "か", "start": 33.587, "end": 33.787},
        {"text": "げ", "start": 33.787, "end": 34.307},
        {"text": "わ", "start": 34.307, "end": 34.587},
        {"text": "い", "start": 34.587, "end": 35.088},
        {"text": "な", "start": 35.088, "end": 35.348},
        {"text": "い", "start": 35.348, "end": 36.130},
    ]
    text = "見つめた影は居ない"
    words = project_kana_segs_to_words(text, kana_segs, 32.065, 36.130)
    assert words is not None
    assert "".join(w["word"] for w in words) == text
    assert [w["word"] for w in words] == ["見", "つ", "め", "た", "影", "は", "居", "な", "い"]

    # Multi-mora kanji "影" spans both か and げ continuously
    kage = next(w for w in words if w["word"] == "影")
    assert abs(kage["start"] - 33.587) < 1e-3
    assert abs(kage["end"] - 34.307) < 1e-3

    # No dead gaps between syllables
    for idx in range(1, len(words)):
        gap = words[idx]["start"] - words[idx - 1]["end"]
        assert 0.0 <= gap <= 0.005


def test_preserves_multi_kanji_compounds_and_punctuation_losslessly() -> None:
    text = "約束ってさ、月じゃない　星でしょう？"
    reading = "やくそくってさつきじゃないほしでしょう"
    t = 10.0
    kana_segs = []
    for ch in reading:
        kana_segs.append({"text": ch, "start": round(t, 3), "end": round(t + 0.2, 3)})
        t += 0.2

    words = project_kana_segs_to_words(text, kana_segs, 10.0, t)
    assert words is not None
    assert "".join(w["word"] for w in words) == text

    surfaces = [w["word"] for w in words]
    assert "約束" in surfaces
    assert "、" in surfaces
    assert "　" in surfaces
    assert "？" in surfaces

    yakusoku = next(w for w in words if w["word"] == "約束")
    assert abs(yakusoku["start"] - 10.0) < 1e-3
    assert abs(yakusoku["end"] - 10.8) < 1e-3

    for idx, w in enumerate(words):
        assert 10.0 <= w["start"] <= w["end"] <= t + 1e-4
        if idx > 0:
            assert w["start"] >= words[idx - 1]["end"] - 1e-6


def test_skips_qwen_rescued_lines() -> None:
    segments = [
        {
            "text": "あか",
            "start": 1.0,
            "end": 2.0,
            "rescued_by": "qwen3-forced-aligner",
            "words": [{"word": "あか", "start": 1.1, "end": 1.9}],
            "pron_segs": {
                "kana": [
                    {"text": "あ", "start": 1.0, "end": 1.5},
                    {"text": "か", "start": 1.5, "end": 2.0},
                ]
            },
        }
    ]
    upgraded = project_segments_words(segments, language="ja")
    assert upgraded == 0
    assert segments[0]["words"] == [{"word": "あか", "start": 1.1, "end": 1.9}]


def test_pipeline_finish_projects_2pass_words_into_karaoke_ass() -> None:
    class FakeAudio:
        waveform = np.zeros(16000 * 3, dtype=np.float32)
        sample_rate = 16000

    class FakeEngine:
        ENGINE_TYPE = "owsm"

    results = [
        SyncResult(
            text="あか",
            start_time=0.5,
            end_time=1.5,
            confidence=0.9,
            # Sparse 1-pass spikes with a huge 800ms dead gap
            word_segments=[
                WordSegment(word="あ", start=0.5, end=0.55, confidence=0.9),
                WordSegment(word="か", start=1.4, end=1.45, confidence=0.9),
            ],
        )
    ]
    pron_data = {
        0: {
            "pron": {"kana": "あか", "romaji": "aka", "hangul": "아카"},
            "pron_segs": {
                "kana": [
                    {"text": "あ", "start": 0.5, "end": 1.0},
                    {"text": "か", "start": 1.0, "end": 1.5},
                ],
                "romaji": [
                    {"text": "a", "start": 0.5, "end": 1.0},
                    {"text": "ka", "start": 1.0, "end": 1.5},
                ],
            },
        }
    }

    pipeline = LyricSyncPipeline(settings=object())
    outcome = pipeline._finish(
        results, pron_data, "heavy", FakeEngine(), FakeAudio(), "ja", {},
        with_melody=False, spectral_snap=False, qwen_rescue=False,
    )
    assert outcome.routing["word_projection_lines"] == 1
    assert outcome.segments[0]["words"] == [
        {"word": "あ", "start": 0.5, "end": 1.0, "confidence": None},
        {"word": "か", "start": 1.0, "end": 1.5, "confidence": None},
    ]

    ass = to_karaoke_ass([CaptionBlock(index=1, start=0.5, end=1.5, ja="あか")], ("ja",), outcome)
    assert r"{\kf50}あ{\kf50}か" in ass
