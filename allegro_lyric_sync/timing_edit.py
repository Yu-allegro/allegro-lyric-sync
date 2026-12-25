"""Pure-Python lyric timing adjustment, Jianying-style gap filling, and undo history."""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_TS_HMS_RE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)$")
_TS_MS_RE = re.compile(r"^(\d+):(\d{1,2}(?:\.\d+)?)$")
_TS_SEC_RE = re.compile(r"^(\d+(?:\.\d+)?)$")


@dataclass
class GapFillReport:
    """Summary of a text-gap auto-fill preview or operation."""

    filled_count: int = 0
    skipped_long_count: int = 0
    skipped_overlap_count: int = 0
    total_filled_seconds: float = 0.0
    max_filled_gap: float = 0.0
    affected_indices: list[int] = field(default_factory=list)


def format_ms_ts(seconds: float) -> str:
    """Format finite non-negative seconds as ``MM:SS.mmm`` (or ``H:MM:SS.mmm``)."""
    val = float(seconds)
    if not math.isfinite(val):
        raise ValueError("时间必须是有效数字")
    total_ms = int(round(max(0.0, val) * 1000))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}.{ms:03d}"
    return f"{m:02d}:{s:02d}.{ms:03d}"


def parse_ts(text: str) -> float:
    """Parse ``HH:MM:SS.mmm``, ``MM:SS.mmm``, or seconds into rounded seconds."""
    cleaned = text.strip().replace(",", ".")
    if not cleaned:
        raise ValueError("时间不能为空，请输入如 01:23.450 或 83.45")

    m = _TS_HMS_RE.match(cleaned)
    if m:
        hours = int(m.group(1))
        minutes = int(m.group(2))
        secs = float(m.group(3))
        if minutes >= 60 or secs >= 60.0:
            raise ValueError("分和秒必须小于 60，例如 01:23.450")
        return round(hours * 3600.0 + minutes * 60.0 + secs, 3)

    m = _TS_MS_RE.match(cleaned)
    if m:
        minutes = int(m.group(1))
        secs = float(m.group(2))
        if secs >= 60.0:
            raise ValueError("秒数必须小于 60，例如 01:23.450")
        return round(minutes * 60.0 + secs, 3)

    m = _TS_SEC_RE.match(cleaned)
    if m:
        secs = float(m.group(1))
        if not math.isfinite(secs):
            raise ValueError("时间必须是有效数字")
        return round(secs, 3)

    raise ValueError("时间格式无效，请输入如 01:23.450 或 83.45")


def _iter_span_lists(seg: dict[str, Any]) -> list[list[dict[str, Any]]]:
    lists: list[list[dict[str, Any]]] = []
    for key in ("words", "pron_segments", "notes"):
        spans = seg.get(key)
        if isinstance(spans, list):
            lists.append(spans)
    pron_segs = seg.get("pron_segs")
    if isinstance(pron_segs, dict):
        for spans in pron_segs.values():
            if isinstance(spans, list):
                lists.append(spans)
    return lists


def _sync_segment_spans(
    seg: dict[str, Any],
    old_start: float,
    old_end: float,
    new_start: float,
    new_end: float,
    translate: bool | None = None,
) -> None:
    """Keep word/syllable span timings consistent with updated segment bounds."""
    old_dur = old_end - old_start
    new_dur = new_end - new_start
    delta = new_start - old_start
    if translate is None:
        translate = abs(new_dur - old_dur) <= 0.001 + 1e-6 and abs(delta) > 1e-9

    for spans in _iter_span_lists(seg):
        for span in spans:
            if not isinstance(span, dict):
                continue
            s = span.get("start")
            e = span.get("end")
            if type(s) not in (int, float) or type(e) not in (int, float):
                continue
            if not (math.isfinite(s) and math.isfinite(e)):
                continue
            if translate:
                ns = float(s) + delta
                ne = float(e) + delta
            else:
                ns = float(s)
                ne = float(e)
            ns = min(new_end, max(new_start, round(ns, 3)))
            ne = min(new_end, max(ns, round(ne, 3)))
            span["start"] = ns
            span["end"] = ne


def update_segment_timing(
    segments: list[dict[str, Any]],
    index: int,
    start: float,
    end: float,
    *,
    prevent_overlap: bool = True,
    min_duration: float = 0.05,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Return a deep-copied segment list with ``index`` bounds updated."""
    if not (0 <= index < len(segments)):
        raise IndexError(f"行号超出范围: {index}")
    if not (math.isfinite(start) and math.isfinite(end)):
        raise ValueError("时间必须是有效数字")

    result = copy.deepcopy(segments)
    seg = result[index]
    old_start = float(seg["start"])
    old_end = float(seg["end"])

    if strict:
        new_start = round(float(start), 3)
        new_end = round(float(end), 3)
        if new_start < 0.0:
            raise ValueError("开始时间不能早于 00:00.000")
        if new_end <= new_start:
            raise ValueError("结束时间必须晚于开始时间")
        if prevent_overlap:
            if index > 0 and new_start < round(float(result[index - 1]["end"]), 3) - 1e-6:
                raise ValueError("开始时间不能早于上一句的结束时间")
            if (
                index + 1 < len(result)
                and new_end > round(float(result[index + 1]["start"]), 3) + 1e-6
            ):
                raise ValueError("结束时间不能晚于下一句的开始时间")
    else:
        new_start = max(0.0, round(float(start), 3))
        new_end = round(float(end), 3)
        lo = round(float(result[index - 1]["end"]), 3) if (prevent_overlap and index > 0) else 0.0
        hi = (
            round(float(result[index + 1]["start"]), 3)
            if (prevent_overlap and index + 1 < len(result))
            else math.inf
        )
        if prevent_overlap and index > 0 and lo <= new_end - min_duration + 1e-6:
            new_start = max(new_start, lo)
        if prevent_overlap and index + 1 < len(result) and hi >= new_start + min_duration - 1e-6:
            new_end = min(new_end, hi)
        if new_end < new_start + min_duration:
            if not prevent_overlap or new_start + min_duration <= hi + 1e-6:
                new_end = round(new_start + min_duration, 3)
            elif new_end - min_duration >= lo - 1e-6:
                new_start = round(max(0.0, new_end - min_duration), 3)
            else:
                new_end = max(new_start, new_end)

    _sync_segment_spans(seg, old_start, old_end, new_start, new_end)
    seg["start"] = new_start
    seg["end"] = new_end
    return result


def nudge_segment(
    segments: list[dict[str, Any]],
    index: int,
    *,
    start_delta: float = 0.0,
    end_delta: float = 0.0,
    prevent_overlap: bool = True,
    min_duration: float = 0.05,
) -> list[dict[str, Any]]:
    """Nudge a single line's start, end, or whole interval (preserving duration on move)."""
    if not (0 <= index < len(segments)):
        raise IndexError(f"行号超出范围: {index}")
    if not (math.isfinite(start_delta) and math.isfinite(end_delta)):
        raise ValueError("偏移量必须是有效数字")

    old_s = float(segments[index]["start"])
    old_e = float(segments[index]["end"])

    if abs(start_delta - end_delta) < 1e-9 and abs(start_delta) > 1e-9:
        result = copy.deepcopy(segments)
        seg = result[index]
        dur = max(0.0, round(old_e - old_s, 3))
        lo = round(float(result[index - 1]["end"]), 3) if (prevent_overlap and index > 0) else 0.0
        hi = (
            round(float(result[index + 1]["start"]), 3)
            if (prevent_overlap and index + 1 < len(result))
            else math.inf
        )
        new_s = max(lo, round(old_s + start_delta, 3))
        if math.isfinite(hi) and hi >= lo + dur - 1e-6:
            new_s = max(lo, min(new_s, round(hi - dur, 3)))
        new_e = round(new_s + dur, 3)
        _sync_segment_spans(seg, old_s, old_e, new_s, new_e, translate=True)
        seg["start"] = new_s
        seg["end"] = new_e
        return result

    return update_segment_timing(
        segments,
        index,
        old_s + start_delta,
        old_e + end_delta,
        prevent_overlap=prevent_overlap,
        min_duration=min_duration,
    )


def format_index_range(indices: Sequence[int]) -> str:
    """Format 0-based indices into compact 1-based Chinese line ranges."""
    ordered = sorted({int(i) for i in indices if int(i) >= 0})
    if not ordered:
        return ""
    runs: list[tuple[int, int]] = []
    start = end = ordered[0]
    for idx in ordered[1:]:
        if idx == end + 1:
            end = idx
        else:
            runs.append((start, end))
            start = end = idx
    runs.append((start, end))
    parts = [f"{a + 1}" if a == b else f"{a + 1}–{b + 1}" for a, b in runs]
    return f"第 {'、'.join(parts)} 行"


def shift_segments(
    segments: list[dict[str, Any]],
    delta: float,
    *,
    start_index: int = 0,
    end_index: int | None = None,
    indices: Sequence[int] | None = None,
) -> list[dict[str, Any]]:
    """Shift selected or ranged segments by ``delta`` seconds, clamping starts at ``0.0``."""
    if not math.isfinite(delta):
        raise ValueError("偏移量必须是有效数字")
    result = copy.deepcopy(segments)
    if indices is not None:
        targets = sorted({int(i) for i in indices if 0 <= int(i) < len(result)})
    else:
        lo = max(0, start_index)
        hi = min(len(result), len(result) if end_index is None else end_index)
        targets = list(range(lo, hi))
    selected = set(targets)
    for i in targets:
        if delta < 0:
            floor = float(result[i - 1]["end"]) if i and i - 1 not in selected else 0.0
            delta = max(delta, min(0.0, floor - float(result[i]["start"])))
        elif delta > 0 and i + 1 < len(result) and i + 1 not in selected:
            gap = float(result[i + 1]["start"]) - float(result[i]["end"])
            delta = min(delta, max(0.0, gap))
    if not delta:
        return result
    for i in targets:
        seg = result[i]
        old_s = float(seg["start"])
        old_e = float(seg["end"])
        new_s = max(0.0, round(old_s + delta, 3))
        new_e = max(new_s, round(old_e + delta, 3))
        # Rounding to milliseconds can cross a fixed four-decimal boundary.
        if i and i - 1 not in selected:
            floor = float(result[i - 1]["end"])
            if old_s >= floor:
                new_s = max(new_s, floor)
        if i + 1 < len(result) and i + 1 not in selected:
            ceil = float(result[i + 1]["start"])
            if old_e <= ceil:
                new_e = min(new_e, ceil)
        new_e = max(new_s, new_e)
        _sync_segment_spans(seg, old_s, old_e, new_s, new_e, translate=True)
        seg["start"] = new_s
        seg["end"] = new_e
    return result


def _scan_fill_gaps(
    segments: list[dict[str, Any]],
    *,
    max_gap: float | None,
    keep_gap: float,
    start_index: int,
    end_index: int | None,
    indices: Sequence[int] | None,
    mutate: bool,
) -> tuple[list[dict[str, Any]], GapFillReport]:
    if max_gap is not None and (not math.isfinite(max_gap) or max_gap <= 0.0):
        raise ValueError("最大空隙阈值必须大于 0 秒")
    if not math.isfinite(keep_gap) or keep_gap < 0.0:
        raise ValueError("保留间隔不能为负数")

    target = copy.deepcopy(segments) if mutate else segments
    report = GapFillReport()
    if indices is not None:
        ordered = sorted({int(i) for i in indices if 0 <= int(i) < len(target)})
        pair_indices = [a for a, b in zip(ordered, ordered[1:], strict=False) if b == a + 1]
    else:
        lo = max(0, start_index)
        hi = min(len(target) - 1, (len(target) if end_index is None else end_index) - 1)
        pair_indices = list(range(lo, hi))

    for i in pair_indices:
        seg = target[i]
        nxt = target[i + 1]
        old_s = float(seg["start"])
        old_e = float(seg["end"])
        next_s = float(nxt["start"])
        gap = round(next_s - old_e, 6)
        if gap < -1e-6:
            report.skipped_overlap_count += 1
            continue
        if gap <= keep_gap + 1e-6:
            continue
        if max_gap is not None and gap > max_gap + 1e-6:
            report.skipped_long_count += 1
            continue
        new_end = round(next_s - keep_gap, 3)
        if new_end <= old_e + 1e-6:
            continue
        added = round(new_end - old_e, 6)
        if mutate:
            _sync_segment_spans(seg, old_s, old_e, old_s, new_end)
            seg["end"] = new_end
        report.filled_count += 1
        report.total_filled_seconds = round(report.total_filled_seconds + added, 6)
        report.max_filled_gap = max(report.max_filled_gap, gap)
        report.affected_indices.append(i)
    return target, report


def preview_fill_text_gaps(
    segments: list[dict[str, Any]],
    *,
    max_gap: float | None = 0.5,
    keep_gap: float = 0.0,
    start_index: int = 0,
    end_index: int | None = None,
    indices: Sequence[int] | None = None,
) -> GapFillReport:
    """Preview Jianying-style text gap filling without modifying ``segments``."""
    _segs, report = _scan_fill_gaps(
        segments,
        max_gap=max_gap,
        keep_gap=keep_gap,
        start_index=start_index,
        end_index=end_index,
        indices=indices,
        mutate=False,
    )
    return report


def fill_text_gaps(
    segments: list[dict[str, Any]],
    *,
    max_gap: float | None = 0.5,
    keep_gap: float = 0.0,
    start_index: int = 0,
    end_index: int | None = None,
    indices: Sequence[int] | None = None,
) -> tuple[list[dict[str, Any]], GapFillReport]:
    """Extend line ends toward the next line start to eliminate subtitle flicker gaps."""
    return _scan_fill_gaps(
        segments,
        max_gap=max_gap,
        keep_gap=keep_gap,
        start_index=start_index,
        end_index=end_index,
        indices=indices,
        mutate=True,
    )


def find_gaps(
    segments: list[dict[str, Any]],
    *,
    max_gap: float | None = None,
) -> list[tuple[int, float, float, float]]:
    """Return ``(index, end_i, start_next, gap)`` for positive gaps between lines."""
    gaps: list[tuple[int, float, float, float]] = []
    for i in range(max(0, len(segments) - 1)):
        end_i = float(segments[i]["end"])
        start_next = float(segments[i + 1]["start"])
        gap = round(start_next - end_i, 6)
        if gap <= 1e-3:
            continue
        if max_gap is not None and gap > max_gap + 1e-6:
            continue
        gaps.append((i, end_i, start_next, gap))
    return gaps


class TimingHistory:
    """Bounded undo/redo stack for timeline segment edits."""

    def __init__(self, max_steps: int = 60) -> None:
        self._max_steps = max(1, int(max_steps))
        self._undo: list[tuple[str, list[dict[str, Any]]]] = []
        self._redo: list[tuple[str, list[dict[str, Any]]]] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    @property
    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, label: str, before_segments: list[dict[str, Any]]) -> None:
        self._undo.append((label, copy.deepcopy(before_segments)))
        if len(self._undo) > self._max_steps:
            del self._undo[0 : len(self._undo) - self._max_steps]
        self._redo.clear()

    def undo(
        self, current_segments: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]] | None:
        if not self._undo:
            return None
        label, previous = self._undo.pop()
        self._redo.append((label, copy.deepcopy(current_segments)))
        return label, copy.deepcopy(previous)

    def redo(
        self, current_segments: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]] | None:
        if not self._redo:
            return None
        label, nxt = self._redo.pop()
        self._undo.append((label, copy.deepcopy(current_segments)))
        return label, copy.deepcopy(nxt)
