"""Generate a single preview candidate without changing the source project."""

from __future__ import annotations

import json
import math
import sys
import wave
from bisect import bisect_left, bisect_right
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np

from allegro_lyric_sync.env import load_env
from allegro_lyric_sync.qwen_rescue import (
    _normalize_match_text,
    find_qwen_model_path,
    is_qwen_rescue_available,
    map_aligned_items_to_lines,
    normalize_qwen_language,
)


class PronunciationPreservationError(ValueError):
    """A timed reading cannot be represented on the candidate timeline."""


def _boundaries(seg_start, seg_end, words):
    points = [seg_start]
    for word in words:
        points.extend((float(word["start"]), float(word["end"])))
    points.append(seg_end)
    if not all(a <= b for a, b in zip(points, points[1:], strict=False)):
        raise PronunciationPreservationError
    return points


def remap_pronunciation_tracks(
    original_seg, new_start, new_end, new_words
) -> tuple[dict[str, Any], bool]:
    fields = {
        key: deepcopy(original_seg[key])
        for key in ("pron", "pron_segments", "pron_segs")
        if key in original_seg
    }
    tracks = [fields.get("pron_segments"), *(fields.get("pron_segs") or {}).values()]
    if not any(tracks):
        return {}, False

    try:
        old_start, old_end = float(original_seg["start"]), float(original_seg["end"])
        if not (old_start < old_end and new_start < new_end) or not all(
            map(math.isfinite, (old_start, old_end, new_start, new_end))
        ):
            raise PronunciationPreservationError

        def tokens(words):
            return [_normalize_match_text(w.get("word", w.get("text", ""))) for w in words]

        old_words = original_seg.get("words") or []
        labels = tokens(old_words)
        if labels and all(labels) and labels == tokens(new_words):
            src = _boundaries(old_start, old_end, old_words)
            dst = _boundaries(new_start, new_end, new_words)
        else:
            src, dst = [old_start, old_end], [new_start, new_end]

        def project(value, is_end):
            t = float(value)
            if not math.isfinite(t):
                raise PronunciationPreservationError
            # A shared old boundary can open into a gap between two new words.
            i = bisect_left(src, t) if is_end else bisect_right(src, t)
            if i == 0:
                return new_start
            if i == len(src):
                return new_end
            ratio = (t - src[i - 1]) / (src[i] - src[i - 1])
            return dst[i - 1] + ratio * (dst[i] - dst[i - 1])

        for track in tracks:
            cursor = new_start
            for span in track or []:
                start = round(max(cursor, project(span["start"], False)), 4)
                end = round(max(start, project(span["end"], True)), 4)
                if not (new_start - 1e-4 <= start <= end <= new_end + 1e-4):
                    raise PronunciationPreservationError
                span.update(start=start, end=end)
                cursor = end
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise PronunciationPreservationError from exc
    return fields, True


def load_pcm16_wav_window(
    wav_path: Path, start_sec: float, end_sec: float
) -> tuple[np.ndarray, int, float]:
    with wave.open(str(wav_path), "rb") as stream:
        if stream.getsampwidth() != 2 or stream.getcomptype() != "NONE":
            raise ValueError("需要 16 位 PCM WAV 音频。")
        rate, frames = stream.getframerate(), stream.getnframes()
        first = min(frames, max(0, math.floor(start_sec * rate)))
        last = min(frames, math.ceil(end_sec * rate))
        stream.setpos(first)
        data = np.frombuffer(stream.readframes(max(0, last - first)), dtype="<i2")
        mono = data.reshape(-1, stream.getnchannels()).mean(axis=1, dtype=np.float32)
        return mono / 32768.0, rate, frames / rate


def realign_single_segment(
    segment,
    audio,
    *,
    floor_sec=0.0,
    ceil_sec=None,
    pad_sec=0.6,
    language="ja",
    min_token_sec=0.03,
    aligner_fn=None,
) -> dict[str, Any]:
    if isinstance(audio, tuple):
        wav, rate = audio
        duration = len(wav) / rate
    else:
        with wave.open(str(audio), "rb") as stream:
            duration = stream.getnframes() / stream.getframerate()

    floor = max(0.0, float(floor_sec))
    ceil = duration if ceil_sec is None else min(duration, float(ceil_sec))
    if ceil - floor < 0.15:
        return {"status": "failed", "message": "相邻歌词之间可用窗口过短，无法局部重算。"}
    old_start, old_end = float(segment["start"]), float(segment["end"])
    left, right = max(floor, old_start - pad_sec), min(ceil, old_end + pad_sec)
    if right - left < 0.15:
        width = min(ceil - floor, max(0.4, old_end - old_start + 2 * pad_sec))
        left = max(floor, min(ceil - width, (old_start + old_end - width) / 2))
        right = min(ceil, left + width)

    if isinstance(audio, tuple):
        samples = wav[math.floor(left * rate) : math.ceil(right * rate)]
    else:
        samples, rate, _ = load_pcm16_wav_window(Path(audio), left, right)
    text = segment["text"].strip()
    lang = normalize_qwen_language(language)
    if aligner_fn is None:
        model = find_qwen_model_path() if is_qwen_rescue_available() else None
        if model is None:
            return {
                "status": "unavailable",
                "message": "未检测到本地 Qwen3-ForcedAligner 模型，"
                "请先在「模型管理与向导」中下载后再试。",
            }
        from allegro_lyric_sync.qwen_rescue import _QwenAlignerRunner

        runner = _QwenAlignerRunner(model)
        try:
            items = runner(samples, rate, text, lang)
        finally:
            runner.close()
    else:
        items = aligner_fn(samples, rate, text, lang)

    failed = {"status": "failed", "message": "未能生成有效的单句时间轴。"}
    if not all(math.isfinite(t) for _, a, b in items for t in (a, b)):
        return failed
    words = map_aligned_items_to_lines([text], items, left, right, min_token_sec=min_token_sec)[0]
    if not words:
        return failed
    for word in words:
        for key in ("start", "end"):
            if not math.isfinite(word[key]):
                return failed
            word[key] = max(floor, min(ceil, word[key]))
    start, end = words[0]["start"], words[-1]["end"]
    if end < start + min_token_sec:
        return failed

    try:
        readings, preserved = remap_pronunciation_tracks(segment, start, end, words)
    except PronunciationPreservationError:
        return {
            "status": "failed",
            "message": "候选结果无法安全保留原有读音时间轨，已放弃本次重算。",
        }
    candidate = deepcopy(segment)
    candidate.update(
        start=start, end=end, words=words, rescued_by="qwen3-forced-aligner", **readings
    )
    return {
        "status": "ok",
        "message": "已生成候选时间轴，请先试听确认。",
        "candidate": candidate,
        "oldStart": round(old_start, 4),
        "oldEnd": round(old_end, 4),
        "newStart": round(start, 4),
        "newEnd": round(end, 4),
        "windowStart": round(left, 4),
        "windowEnd": round(right, 4),
        "wordCount": len(words),
        "pronPreserved": preserved,
    }


def main() -> None:
    try:
        load_env()
        request = json.load(sys.stdin.buffer)
        result = realign_single_segment(
            request["segment"],
            request["audioPath"],
            floor_sec=request.get("floorSec", 0.0),
            ceil_sec=request.get("ceilSec"),
            pad_sec=request.get("padSec", 0.6),
            language=request.get("language", "ja"),
        )
        result["audioSource"] = request["audioSource"]
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except Exception as exc:
        payload = json.dumps(
            {"status": "error", "message": f"单句重算失败，请检查音频和模型配置：{exc}"},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    print("@@REALIGN@@" + payload)


if __name__ == "__main__":
    main()
