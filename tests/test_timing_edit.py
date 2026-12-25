"""Tests for pure-Python timing adjustment, gap filling, and undo history."""
from __future__ import annotations

import subprocess
import sys

import pytest

from allegro_lyric_sync.timing_edit import (
    TimingHistory,
    fill_text_gaps,
    find_gaps,
    format_index_range,
    format_ms_ts,
    nudge_segment,
    parse_ts,
    preview_fill_text_gaps,
    shift_segments,
    update_segment_timing,
)


def _sample_segments():
    return [
        {
            "text": "星を探して",
            "start": 1.0,
            "end": 2.5,
            "confidence": 0.9,
            "words": [
                {"word": "星を", "start": 1.0, "end": 1.6},
                {"word": "探して", "start": 1.6, "end": 2.5},
            ],
            "pron_segs": {
                "romaji": [{"text": "hoshi wo sagashite", "start": 1.0, "end": 2.5}],
            },
        },
        {
            "text": "また会おう",
            "start": 2.8,
            "end": 4.0,
            "confidence": 0.8,
            "words": [{"word": "また会おう", "start": 2.8, "end": 4.0}],
        },
        {
            "text": "夜を越えて",
            "start": 6.5,
            "end": 8.0,
            "confidence": 0.7,
        },
    ]


def test_format_and_parse_ts_round_trip():
    assert format_ms_ts(0.0) == "00:00.000"
    assert format_ms_ts(83.45) == "01:23.450"
    assert format_ms_ts(3661.25) == "1:01:01.250"

    assert parse_ts("01:23.450") == 83.45
    assert parse_ts("00:01:23,450") == 83.45
    assert parse_ts("1:01:01.25") == 3661.25
    assert parse_ts("12.345") == 12.345
    assert parse_ts("45") == 45.0


@pytest.mark.parametrize("bad", ["", "abc", "-1.0", "01:65.000", "01:00:60.000", "nan", "inf"])
def test_parse_ts_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_ts(bad)


def test_nudge_whole_line_preserves_duration_and_shifts_words():
    segs = _sample_segments()
    moved = nudge_segment(segs, 0, start_delta=0.2, end_delta=0.2, prevent_overlap=True)
    assert moved[0]["start"] == 1.2
    assert moved[0]["end"] == 2.7
    assert moved[0]["words"][0]["start"] == 1.2
    assert moved[0]["words"][0]["end"] == 1.8
    assert moved[0]["pron_segs"]["romaji"][0]["start"] == 1.2

    # Pushing further right clamps against next line without squashing duration (1.5s).
    clamped = nudge_segment(segs, 0, start_delta=1.0, end_delta=1.0, prevent_overlap=True)
    assert clamped[0]["start"] == 1.3
    assert clamped[0]["end"] == 2.8


def test_update_segment_timing_strict_and_clamp():
    segs = _sample_segments()
    with pytest.raises(ValueError, match="结束时间"):
        update_segment_timing(segs, 0, 2.0, 2.0, strict=True)
    with pytest.raises(ValueError, match="下一句"):
        update_segment_timing(segs, 0, 1.0, 3.0, prevent_overlap=True, strict=True)

    clamped = update_segment_timing(segs, 0, 1.0, 3.0, prevent_overlap=True)
    assert clamped[0]["end"] == 2.8


def test_shift_segments_global_and_partial():
    segs = _sample_segments()
    shifted_all = shift_segments(segs, -1.5)
    assert shifted_all[0]["start"] == 0.0
    assert shifted_all[0]["end"] == 1.5
    assert shifted_all[1]["start"] == 1.8
    assert shifted_all[1]["end"] == 3.0

    shifted_tail = shift_segments(segs, 0.5, start_index=1)
    assert shifted_tail[0]["start"] == 1.0
    assert shifted_tail[1]["start"] == 3.3
    assert shifted_tail[2]["start"] == 7.0


def test_fill_text_gaps_jianying_threshold_and_preserve_long_breaks():
    segs = _sample_segments()
    # Gap 0->1 is 0.3s; gap 1->2 is 2.5s.
    preview = preview_fill_text_gaps(segs, max_gap=0.5, keep_gap=0.0)
    assert preview.filled_count == 1
    assert preview.skipped_long_count == 1
    assert preview.total_filled_seconds == pytest.approx(0.3)
    assert preview.affected_indices == [0]

    filled, report = fill_text_gaps(segs, max_gap=0.5, keep_gap=0.0)
    assert report == preview
    assert filled[0]["end"] == 2.8
    # Long instrumental break (4.0 -> 6.5) must stay intact.
    assert filled[1]["end"] == 4.0
    # Internal word timings remain valid inside extended bounds.
    assert filled[0]["words"][1]["end"] == 2.5

    # Unlimited mode fills both gaps, honoring keep_gap=0.05s.
    filled_all, report_all = fill_text_gaps(segs, max_gap=None, keep_gap=0.05)
    assert report_all.filled_count == 2
    assert filled_all[0]["end"] == 2.75
    assert filled_all[1]["end"] == 6.45


def test_fill_text_gaps_skips_overlaps_and_respects_start_index():
    segs = [
        {"text": "a", "start": 0.0, "end": 1.2},
        {"text": "b", "start": 1.0, "end": 2.0},
        {"text": "c", "start": 2.2, "end": 3.0},
    ]
    filled, report = fill_text_gaps(segs, max_gap=0.5, start_index=1)
    assert report.filled_count == 1
    assert filled[1]["end"] == 2.2

    _, full_report = fill_text_gaps(segs, max_gap=0.5, start_index=0)
    assert full_report.skipped_overlap_count == 1
    assert full_report.filled_count == 1


def test_find_gaps_and_history_undo_redo():
    segs = _sample_segments()
    gaps = find_gaps(segs)
    assert [(g[0], round(g[3], 3)) for g in gaps] == [(0, 0.3), (1, 2.5)]

    history = TimingHistory(max_steps=2)
    step1, _ = fill_text_gaps(segs, max_gap=0.5)
    history.push("填充空隙", segs)
    step2 = shift_segments(step1, 0.2)
    history.push("整体偏移", step1)
    step3 = nudge_segment(step2, 0, start_delta=0.1)
    history.push("微调", step2)

    # Bounded capacity = 2 -> oldest ('填充空隙') evicted.
    assert history.can_undo and history.undo_label == "微调"
    label, undone = history.undo(step3)
    assert label == "微调" and undone == step2
    assert history.can_redo and history.redo_label == "微调"
    label_r, redone = history.redo(undone)
    assert label_r == "微调" and redone == step3


def test_format_index_range_and_selected_fill_and_shift():
    assert format_index_range([]) == ""
    assert format_index_range([3]) == "第 4 行"
    assert format_index_range([2, 3, 4, 5]) == "第 3–6 行"
    assert format_index_range([5, 0, 1, 4]) == "第 1–2、5–6 行"

    segs = [
        {"text": "a", "start": 0.0, "end": 1.0},
        {"text": "b", "start": 1.3, "end": 2.0},
        {"text": "c", "start": 2.5, "end": 3.0},
        {"text": "d", "start": 4.2, "end": 5.0},
        {"text": "e", "start": 5.4, "end": 6.0},
    ]
    # Contiguous selection [0, 1, 2] fills 0->1 and 1->2, leaving 2->3 untouched.
    filled, report = fill_text_gaps(segs, max_gap=None, indices=[0, 1, 2])
    assert report.filled_count == 2
    assert filled[0]["end"] == 1.3
    assert filled[1]["end"] == 2.5
    assert filled[2]["end"] == 3.0

    # Disjoint selection [0, 1, 3, 4] fills (0,1) and (3,4) without bridging across line 2.
    disjoint, dis_report = fill_text_gaps(segs, max_gap=None, indices=[0, 1, 3, 4])
    assert dis_report.filled_count == 2
    assert disjoint[0]["end"] == 1.3
    assert disjoint[1]["end"] == 2.0
    assert disjoint[3]["end"] == 5.4

    shifted = shift_segments(segs, 0.25, indices=[1, 3])
    assert shifted[0]["start"] == 0.0
    assert shifted[1]["start"] == 1.55
    assert shifted[2]["start"] == 2.5
    assert shifted[3]["start"] == 4.45


def test_timing_edit_imports_no_torch_or_tk():
    code = (
        "import sys; import allegro_lyric_sync.timing_edit; import allegro_lyric_sync.project; "
        "assert 'torch' not in sys.modules and 'tkinter' not in sys.modules"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("move", [5.0, 0.05])
def test_translate_pipeline_spans(move):
    span = {"start": 1.2004, "end": 1.8004}
    rows = [{"start": 1.0004, "end": 2.5008, "words": [span.copy()],
             "pron_segs": {"kana": [span.copy()]}, "pron_segments": [span.copy()],
             "notes": [span.copy()]}]
    if move == 5:
        row = shift_segments(rows, move)[0]
    else:
        row = nudge_segment(rows, 0, start_delta=move, end_delta=move)[0]
    for track in (row["words"], row["pron_segs"]["kana"], row["pron_segments"], row["notes"]):
        assert track[0]["start"] == pytest.approx(1.2 + move)
        assert track[0]["end"] == pytest.approx(1.8 + move)


def test_subset_shift_respects_fixed_neighbors():
    rows = [{"start": i, "end": i + 1} for i in (0, 2, 5, 7, 10)]
    left = shift_segments(rows, -5, start_index=1, end_index=3)
    assert [r["start"] for r in left] == [0, 1, 4, 7, 10]
    right = shift_segments(rows, 5, indices=[0, 3])
    assert [r["end"] for r in right] == [2, 3, 6, 9, 11]


def test_subset_shift_preserves_preexisting_overlap():
    rows = [{"start": 0.0, "end": 5.0}, {"start": 1.0, "end": 2.0}]
    shifted = shift_segments(rows, -0.5, indices=[1])
    assert shifted[1]["start"] == 1.0 and shifted[1]["end"] == 2.0


def test_shift_rounds_shared_four_decimal_endpoints_consistently():
    rows = [{"start": 1.0006, "end": 2.0002}, {"start": 2.0002, "end": 3.0002}]
    shifted = shift_segments(rows, 1.0)
    assert shifted[0]["end"] == shifted[1]["start"] == 3.0
