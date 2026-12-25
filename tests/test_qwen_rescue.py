"""Unit tests for Qwen3-ForcedAligner low-confidence rescue and pipeline wiring."""
from __future__ import annotations

import numpy as np

from allegro_lyric_sync.cli import build_parser
from allegro_lyric_sync.inference.prompt import SyncResult, WordSegment
from allegro_lyric_sync.pipeline import LyricSyncPipeline
from allegro_lyric_sync.qwen_rescue import (
    QwenRescueConfig,
    _has_model_files,
    build_rescue_windows,
    find_qwen_model_path,
    map_aligned_items_to_lines,
    rescue_low_confidence_lines,
    select_rescue_indices,
)


def test_desktop_qwen_directory_priority(tmp_path, monkeypatch) -> None:
    model = tmp_path / ".models" / "qwen3-forced-aligner-0.6b"
    model.mkdir(parents=True)
    (model / "config.json").write_text("{}")
    assert not _has_model_files(model)
    (model / "model.safetensors").touch()
    monkeypatch.setenv("ALLEGRO_SYNC_ENV", str(tmp_path / "settings.env"))
    monkeypatch.delenv("ALLEGRO_QWEN_ALIGNER_DIR", raising=False)
    assert find_qwen_model_path() == model

    override = tmp_path / "custom"
    override.mkdir()
    (override / "config.json").write_text("{}")
    monkeypatch.setenv("ALLEGRO_QWEN_ALIGNER_DIR", str(override))
    assert find_qwen_model_path() is None
    (override / "model.safetensors").touch()
    assert find_qwen_model_path() == override


def test_select_rescue_indices_identifies_bad_and_skips_good() -> None:
    cfg = QwenRescueConfig(low_confidence_threshold=0.01, min_line_sec=0.08)
    segments = [
        {"text": "良好", "start": 0.0, "end": 1.0, "confidence": 0.85, "pron_segs": {"kana": [{}]}},
        {"text": "低分", "start": 1.2, "end": 2.0, "confidence": 0.002, "pron_segs": {"kana": [{}]}},
        {"text": "缺失", "start": 2.2, "end": 3.0, "confidence": 0.50},
        {"text": "过短", "start": 3.2, "end": 3.23, "confidence": 0.90, "pron_segs": {"kana": [{}]}},
    ]

    assert select_rescue_indices(segments, depth="heavy", config=cfg) == [1, 2, 3]
    # In fast mode, missing pron_segs alone does not trigger rescue
    assert select_rescue_indices(segments, depth="fast", config=cfg) == [1, 3]


def test_build_rescue_windows_groups_clamps_and_splits() -> None:
    cfg = QwenRescueConfig(window_pad_sec=0.5, max_window_sec=10.0)
    segments = [
        {"text": "0", "start": 0.0, "end": 2.0},
        {"text": "1", "start": 2.5, "end": 4.0},
        {"text": "2", "start": 4.5, "end": 6.0},
        {"text": "3", "start": 7.0, "end": 9.0},
        {"text": "4", "start": 10.0, "end": 22.0},
        {"text": "5", "start": 22.5, "end": 35.0},
    ]

    windows = build_rescue_windows(segments, [1, 2, 4, 5], audio_duration=40.0, config=cfg)
    # First run [1, 2] spans [2.5, 6.0] padded by 0.5 -> [2.0, 6.5] (inside [2.0, 7.0])
    assert windows[0] == ([1, 2], 2.0, 6.5)
    # Second run [4, 5] exceeds max_window_sec=10.0, so split into [4] and [5] (each clamped <=10s)
    assert all(win_end - win_start <= 10.0 + 1e-6 for _, win_start, win_end in windows)
    covered = [idx for run, _, _ in windows for idx in run]
    assert covered == [1, 2, 4, 5]


def test_map_aligned_items_to_lines_offsets_and_repairs_zero_spans() -> None:
    items = [
        ("あ", 0.20, 0.20),  # zero duration
        ("か", 0.45, 0.70),
        ("い", 0.65, 0.90),  # non-monotonic relative start < prev end
        ("う", 0.95, 1.20),
    ]
    mapped = map_aligned_items_to_lines(
        ["あか", "いう"], items, win_start=10.0, win_end=12.0, min_token_sec=0.04
    )
    assert len(mapped) == 2
    assert mapped[0] is not None and mapped[1] is not None
    assert [w["word"] for w in mapped[0]] == ["あ", "か"]
    assert [w["word"] for w in mapped[1]] == ["い", "う"]

    flat = mapped[0] + mapped[1]
    for i, w in enumerate(flat):
        assert 10.0 <= w["start"] < w["end"] <= 12.0
        assert w["end"] - w["start"] >= 0.04 - 1e-4
        if i > 0:
            assert w["start"] >= flat[i - 1]["end"] - 1e-6


def test_rescue_low_confidence_lines_with_fake_aligner() -> None:
    sr = 16000
    wav = np.zeros(sr * 5, dtype=np.float32)
    segments = [
        {
            "text": "最初",
            "start": 0.2,
            "end": 1.0,
            "confidence": 0.9,
            "words": [{"word": "最初", "start": 0.2, "end": 1.0, "confidence": 0.9}],
            "pron_segs": {"kana": [{"text": "さいしょ", "start": 0.2, "end": 1.0}]},
        },
        {
            "text": "あか",
            "start": 1.5,
            "end": 2.2,
            "confidence": 0.001,
            "words": [{"word": "あか", "start": 1.5, "end": 2.2, "confidence": 0.001}],
            "pron_segs": {"kana": [{"text": "あか", "start": 1.5, "end": 2.2}]},
        },
        {
            "text": "最後",
            "start": 3.5,
            "end": 4.5,
            "confidence": 0.95,
            "words": [{"word": "最後", "start": 3.5, "end": 4.5, "confidence": 0.95}],
            "pron_segs": {"kana": [{"text": "さいご", "start": 3.5, "end": 4.5}]},
        },
    ]

    calls: list[str] = []

    def fake_aligner(audio_slice: np.ndarray, sample_rate: int, text: str, lang: str):
        calls.append(text)
        assert sample_rate == sr
        assert lang == "Japanese"
        return [("あ", 0.3, 0.7), ("か", 0.7, 1.2)]

    stats = rescue_low_confidence_lines(
        segments, (wav, sr), depth="heavy", language="ja", aligner_fn=fake_aligner
    )
    assert stats.candidate_lines == 1
    assert stats.rescued_lines == 1
    assert stats.windows_run == 1
    assert calls == ["あか"]

    # Untouched trusted lines
    assert segments[0]["start"] == 0.2 and segments[0]["end"] == 1.0
    assert "rescued_by" not in segments[0]
    assert segments[2]["start"] == 3.5 and segments[2]["end"] == 4.5

    # Rescued line: window start is max(1.0, 1.5 - 0.6) = 1.0
    assert segments[1]["start"] == 1.3
    assert segments[1]["end"] == 2.2
    assert segments[1]["rescued_by"] == "qwen3-forced-aligner"
    assert "pron_segs" not in segments[1]


def test_rescue_skips_model_when_no_candidates() -> None:
    wav = np.zeros(16000, dtype=np.float32)
    segments = [
        {"text": "ok", "start": 0.1, "end": 0.9, "confidence": 0.9, "pron_segs": {"kana": [{}]}}
    ]
    stats = rescue_low_confidence_lines(segments, (wav, 16000), depth="heavy", language="ja")
    assert stats.candidate_lines == 0
    assert stats.rescued_lines == 0
    assert stats.windows_run == 0


def test_pipeline_finish_qwen_rescue_refreshes_pron_and_degrades_gracefully(monkeypatch) -> None:
    sr = 16000
    wav = np.zeros(sr * 3, dtype=np.float32)

    class FakeAudio:
        waveform = wav
        sample_rate = sr

    class FakeEngine:
        ENGINE_TYPE = "fake"

    def make_results() -> list[SyncResult]:
        return [
            SyncResult(
                text="あか",
                start_time=0.5,
                end_time=1.5,
                confidence=0.001,
                word_segments=[WordSegment(word="あか", start=0.5, end=1.5, confidence=0.001)],
            )
        ]

    pipeline = LyricSyncPipeline(settings=object())

    # 1. Unavailable Qwen3 degrades gracefully without crashing
    monkeypatch.setattr("allegro_lyric_sync.qwen_rescue.is_qwen_rescue_available", lambda: False)
    off_outcome = pipeline._finish(
        make_results(), {}, "fast", FakeEngine(), FakeAudio(), "ja", {},
        with_melody=False, qwen_rescue=True,
    )
    assert off_outcome.routing["qwen_rescue"]["skipped_reason"] == "unavailable"
    assert off_outcome.segments[0]["start"] == 0.5

    # 2. When rescue runs and updates segments, _derive_pron_variants rebuilds pron_segs
    def fake_rescue(segments, audio, *, depth, language="ja", cancel_check=None):
        from allegro_lyric_sync.qwen_rescue import QwenRescueStats

        segments[0]["start"] = 0.7
        segments[0]["end"] = 1.6
        segments[0]["words"] = [
            {"word": "あ", "start": 0.7, "end": 1.1, "confidence": None},
            {"word": "か", "start": 1.1, "end": 1.6, "confidence": None},
        ]
        segments[0].pop("pron_segs", None)
        segments[0]["rescued_by"] = "qwen3-forced-aligner"
        return QwenRescueStats(candidate_lines=1, rescued_lines=1, windows_run=1)

    monkeypatch.setattr("allegro_lyric_sync.qwen_rescue.rescue_low_confidence_lines", fake_rescue)
    on_outcome = pipeline._finish(
        make_results(), {}, "fast", FakeEngine(), FakeAudio(), "ja", {},
        with_melody=False, qwen_rescue=True,
    )
    assert on_outcome.routing["qwen_rescue"]["rescued_lines"] == 1
    assert on_outcome.segments[0]["start"] == 0.7
    assert on_outcome.segments[0]["end"] == 1.6
    assert "romaji" in on_outcome.segments[0]["pron"]


def test_cli_parses_no_qwen_rescue_flag() -> None:
    parser = build_parser()
    default_args = parser.parse_args(["run", "song.mp4", "lyrics.txt"])
    assert default_args.no_qwen_rescue is False

    disabled_args = parser.parse_args(["run", "song.mp4", "lyrics.txt", "--no-qwen-rescue"])
    assert disabled_args.no_qwen_rescue is True


def test_resync_after_partial_match():
    items = [("a", 0, 1), ("x", 1, 2), ("c", 2, 3), ("d", 3, 4)]
    first, blank, last = map_aligned_items_to_lines(["ab", "", "cd"], items, 0, 4)
    assert first is blank is None
    assert [w["word"] for w in last] == ["c", "d"]


def test_consecutive_collapsed_lines_use_rescued_bounds():
    rows = [dict(text=t, start=s, end=e, confidence=c) for t, s, e, c in (
        ("a", 0, 1, 1), ("b", 1, 1.1, 0), ("c", 1.1, 1.2, 0), ("d", 5, 6, 1)
    )]
    stats = rescue_low_confidence_lines(
        rows, (np.zeros(6000), 1000), depth="fast",
        config=QwenRescueConfig(window_pad_sec=5),
        aligner_fn=lambda *_: [("b", 0, 2), ("c", 2.1, 4)],
    )
    assert stats.rescued_lines == 2
    assert [(r["start"], r["end"]) for r in rows] == [(0, 1), (1, 3), (3.1, 5), (5, 6)]
