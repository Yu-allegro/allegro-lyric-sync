"""Automatic low-confidence / 2-pass-fallback rescue using Qwen3-ForcedAligner-0.6B.

Keeps ``torch`` and ``qwen_asr`` lazily imported so importing this module,
running the GUI, or skipping rescue when all lines are confident adds zero
startup/runtime overhead.
"""
from __future__ import annotations

import gc
import importlib.util
import logging
import math
import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from allegro_lyric_sync.alignment.hf_cache import find_cached_file

logger = logging.getLogger(__name__)

QWEN_ALIGNER_MODEL_ID = "Qwen/Qwen3-ForcedAligner-0.6B"

_LANGUAGE_NAMES: dict[str, str] = {
    "ja": "Japanese",
    "jpn": "Japanese",
    "japanese": "Japanese",
    "zh": "Chinese",
    "zho": "Chinese",
    "cmn": "Chinese",
    "chinese": "Chinese",
    "en": "English",
    "eng": "English",
    "english": "English",
    "ko": "Korean",
    "kor": "Korean",
    "korean": "Korean",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "es": "Spanish",
    "pt": "Portuguese",
    "ru": "Russian",
}

_PUNCT_OR_SPACE_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


@dataclass
class QwenRescueConfig:
    """Thresholds and windowing rules for Qwen3 low-confidence rescue."""

    low_confidence_threshold: float = 0.01
    min_line_sec: float = 0.08
    window_pad_sec: float = 0.6
    max_window_sec: float = 240.0
    min_token_sec: float = 0.03


@dataclass
class QwenRescueStats:
    """Summary metrics for a Qwen3 rescue pass."""

    candidate_lines: int = 0
    rescued_lines: int = 0
    windows_run: int = 0
    skipped_reason: str | None = None


def default_qwen_model_dir() -> Path:
    """Default local directory for Qwen3-ForcedAligner-0.6B weights."""
    return Path(__file__).resolve().parents[1] / ".models" / "qwen3-forced-aligner-0.6b"


def _has_model_files(path: Path) -> bool:
    return (path / "config.json").is_file() and any(path.glob("*.safetensors"))


def find_qwen_model_path() -> Path | None:
    """Locate local Qwen3-ForcedAligner-0.6B directory without network I/O."""
    override = os.environ.get("ALLEGRO_QWEN_ALIGNER_DIR")
    if override:
        candidate = Path(override).expanduser()
        return candidate if _has_model_files(candidate) else None

    local_default = default_qwen_model_dir()
    # The desktop runtime is bundled separately from the user's model directory.
    if env_file := os.environ.get("ALLEGRO_SYNC_ENV"):
        candidate = Path(env_file).resolve().parent / ".models" / local_default.name
        if _has_model_files(candidate):
            return candidate

    if _has_model_files(local_default):
        return local_default

    cached = find_cached_file(QWEN_ALIGNER_MODEL_ID, "config.json")
    if cached is not None and _has_model_files(cached.parent):
        return cached.parent
    return None


def is_qwen_rescue_available() -> bool:
    """Return True when both ``qwen_asr`` and local Qwen3 weights are present."""
    return importlib.util.find_spec("qwen_asr") is not None and find_qwen_model_path() is not None


def normalize_qwen_language(language: str | None) -> str:
    """Map ISO / short language codes to Qwen3ForcedAligner language names."""
    if not language:
        return "Japanese"
    key = language.strip().lower()
    return _LANGUAGE_NAMES.get(key, language.strip().capitalize())


def select_rescue_indices(
    segments: list[dict[str, Any]],
    *,
    depth: str,
    config: QwenRescueConfig | None = None,
) -> list[int]:
    """Identify segment indices that need Qwen3 rescue."""
    cfg = config or QwenRescueConfig()
    selected: list[int] = []
    for i, seg in enumerate(segments):
        if not isinstance(seg, dict):
            continue
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", 0.0))
        conf = seg.get("confidence")
        low_conf = conf is not None and float(conf) < cfg.low_confidence_threshold
        missing_refinement = depth in ("medium", "heavy") and not seg.get("pron_segs")
        degenerate = (end - start) < cfg.min_line_sec
        if low_conf or missing_refinement or degenerate:
            selected.append(i)
    return selected


def _window_bounds_for_run(
    segments: list[dict[str, Any]],
    run: list[int],
    audio_duration: float,
    cfg: QwenRescueConfig,
) -> tuple[float, float]:
    first_idx = run[0]
    last_idx = run[-1]
    floor_t = float(segments[first_idx - 1]["end"]) if first_idx > 0 else 0.0
    ceil_t = (
        float(segments[last_idx + 1]["start"])
        if last_idx + 1 < len(segments)
        else audio_duration
    )
    floor_t = max(0.0, floor_t)
    ceil_t = min(audio_duration, ceil_t)

    raw_start = min(float(segments[idx]["start"]) for idx in run)
    raw_end = max(float(segments[idx]["end"]) for idx in run)
    win_start = max(floor_t, raw_start - cfg.window_pad_sec)
    win_end = min(ceil_t, raw_end + cfg.window_pad_sec)
    return win_start, win_end


def _split_long_run(
    segments: list[dict[str, Any]],
    run: list[int],
    audio_duration: float,
    cfg: QwenRescueConfig,
) -> list[tuple[list[int], float, float]]:
    win_start, win_end = _window_bounds_for_run(segments, run, audio_duration, cfg)
    if win_end - win_start < 0.20:
        return []
    if (win_end - win_start) <= cfg.max_window_sec:
        return [(run, win_start, win_end)]

    if len(run) == 1:
        # Single segment wider than max_window_sec: center around segment or clamp
        seg_start = float(segments[run[0]]["start"])
        seg_end = float(segments[run[0]]["end"])
        mid = 0.5 * (seg_start + seg_end)
        half = 0.5 * cfg.max_window_sec
        clamped_start = max(win_start, mid - half)
        clamped_end = min(win_end, clamped_start + cfg.max_window_sec)
        if clamped_end - clamped_start < 0.20:
            return []
        return [(run, clamped_start, clamped_end)]

    mid_idx = len(run) // 2
    left = _split_long_run(segments, run[:mid_idx], audio_duration, cfg)
    right = _split_long_run(segments, run[mid_idx:], audio_duration, cfg)
    return left + right


def build_rescue_windows(
    segments: list[dict[str, Any]],
    indices: list[int],
    audio_duration: float,
    config: QwenRescueConfig | None = None,
) -> list[tuple[list[int], float, float]]:
    """Group consecutive candidate indices into bounded audio windows <= max_window_sec."""
    if not indices or audio_duration <= 0.20:
        return []

    cfg = config or QwenRescueConfig()
    sorted_indices = sorted(set(indices))
    runs: list[list[int]] = []
    for idx in sorted_indices:
        if not runs or idx != runs[-1][-1] + 1:
            runs.append([idx])
        else:
            runs[-1].append(idx)

    windows: list[tuple[list[int], float, float]] = []
    for run in runs:
        windows.extend(_split_long_run(segments, run, audio_duration, cfg))
    return windows


def _normalize_match_text(text: str) -> str:
    """Normalize text for character-level alignment mapping (strip punctuation/whitespace)."""
    nfkc = unicodedata.normalize("NFKC", text).lower()
    # Keep alphanumeric and CJK/kana characters; strip punctuation/spaces
    chars: list[str] = []
    for ch in nfkc:
        cat = unicodedata.category(ch)
        if cat.startswith(("L", "N")):
            chars.append(ch)
    return "".join(chars)


def _repair_monotonic_items(
    items: list[tuple[str, float, float]],
    win_start: float,
    win_end: float,
    min_token_sec: float,
) -> list[tuple[str, float, float]]:
    """Offset relative timestamps by ``win_start`` and repair zero-duration/non-monotonic spans."""
    if not items:
        return []

    repaired: list[tuple[str, float, float]] = []
    cursor = win_start
    for text, rel_start, rel_end in items:
        start = max(cursor, min(win_end, win_start + float(rel_start)))
        end = max(start, min(win_end, win_start + float(rel_end)))
        if end - start < min_token_sec:
            end = min(win_end, start + min_token_sec)
        repaired.append((text, round(start, 4), round(end, 4)))
        cursor = end
    return repaired


def map_aligned_items_to_lines(
    line_texts: list[str],
    items: list[tuple[str, float, float]],
    win_start: float,
    win_end: float,
    min_token_sec: float = 0.03,
) -> list[list[dict[str, Any]] | None]:
    """Map sequential aligner items back onto ``line_texts``."""
    if not line_texts:
        return []
    repaired = _repair_monotonic_items(items, win_start, win_end, min_token_sec)
    if not repaired:
        return [None for _ in line_texts]

    item_norms = [_normalize_match_text(t) for t, _, _ in repaired]
    mapped: list[list[dict[str, Any]] | None] = []
    item_idx = 0
    n_items = len(repaired)

    targets = [_normalize_match_text(text) for text in line_texts]
    for line_idx, target in enumerate(targets):
        if not target:
            mapped.append(None)
            continue

        line_words: list[dict[str, Any]] = []
        matched_pos = 0
        target_len = len(target)

        while item_idx < n_items and matched_pos < target_len:
            raw_tok, st, ed = repaired[item_idx]
            norm_tok = item_norms[item_idx]
            if not norm_tok:
                item_idx += 1
                continue

            remaining = target[matched_pos:]
            if remaining.startswith(norm_tok):
                line_words.append({"word": raw_tok, "start": st, "end": ed, "confidence": None})
                matched_pos += len(norm_tok)
                item_idx += 1
            elif norm_tok.startswith(remaining):
                # Aligner merged end of this line with start of next line inside one token
                frac = len(remaining) / float(len(norm_tok))
                split_t = round(st + (ed - st) * frac, 4)
                split_t = max(st, min(ed, split_t))
                line_words.append(
                    {"word": remaining, "start": st, "end": split_t, "confidence": None}
                )
                leftover = norm_tok[len(remaining) :]
                repaired[item_idx] = (leftover, split_t, ed)
                item_norms[item_idx] = leftover
                matched_pos = target_len
            else:
                # Try single-char alignment inside token if punctuation/Kana normalization differs slightly
                matched_any = False
                for ch in norm_tok:
                    if matched_pos < target_len and target[matched_pos] == ch:
                        matched_pos += 1
                        matched_any = True
                if matched_any:
                    line_words.append(
                        {"word": raw_tok, "start": st, "end": ed, "confidence": None}
                    )
                    item_idx += 1
                else:
                    break

        if line_words and matched_pos == target_len:
            mapped.append(line_words)
        else:
            mapped.append(None)
            next_target = next((t for t in targets[line_idx + 1:] if t), None)
            if next_target:
                for j in range(item_idx, min(n_items, item_idx + 64)):
                    token = item_norms[j]
                    if token and (next_target.startswith(token) or token.startswith(next_target)):
                        item_idx = j
                        break

    return mapped


def _extract_waveform_and_sr(audio: Any) -> tuple[np.ndarray, int]:
    if isinstance(audio, tuple) and len(audio) == 2:
        return np.asarray(audio[0]), int(audio[1])
    if hasattr(audio, "waveform") and hasattr(audio, "sample_rate"):
        return np.asarray(audio.waveform), int(audio.sample_rate)
    raise TypeError(f"Unsupported audio object for Qwen3 rescue: {type(audio).__name__}")


def _extract_items_from_qwen_result(result: Any) -> list[tuple[str, float, float]]:
    """Normalize ``Qwen3ForcedAligner.align`` output into ``(text, start, end)`` tuples."""
    if not result:
        return []
    first = result[0]
    raw_items = getattr(first, "items", first)
    out: list[tuple[str, float, float]] = []
    for item in raw_items:
        text = str(getattr(item, "text", ""))
        start = float(getattr(item, "start_time", 0.0))
        end = float(getattr(item, "end_time", start))
        out.append((text, start, end))
    return out


class _QwenAlignerRunner:
    """Lazy-loaded Qwen3ForcedAligner wrapper with explicit VRAM cleanup."""

    def __init__(self, model_path: Path) -> None:
        self._model_path = model_path
        self._model: Any = None

    def _ensure_loaded(self) -> Any:
        if self._model is None:
            import torch
            from qwen_asr import Qwen3ForcedAligner

            use_cuda = torch.cuda.is_available()
            dtype = torch.bfloat16 if use_cuda else torch.float32
            device_map = "cuda:0" if use_cuda else "cpu"
            logger.info("加载 Qwen3-ForcedAligner-0.6B (%s, %s)", device_map, dtype)
            self._model = Qwen3ForcedAligner.from_pretrained(
                str(self._model_path),
                dtype=dtype,
                device_map=device_map,
            )
        return self._model

    def __call__(
        self,
        waveform: np.ndarray,
        sample_rate: int,
        text: str,
        language: str,
    ) -> list[tuple[str, float, float]]:
        model = self._ensure_loaded()
        wav = np.asarray(waveform, dtype=np.float32)
        if wav.ndim == 2:
            wav = np.mean(wav, axis=0 if wav.shape[0] <= wav.shape[1] else 1)
        result = model.align(audio=(wav, sample_rate), text=text, language=language)
        return _extract_items_from_qwen_result(result)

    def close(self) -> None:
        if self._model is not None:
            self._model = None
            gc.collect()
            try:
                import torch

                if torch.cuda.is_initialized():
                    torch.cuda.empty_cache()
            except Exception:
                pass


def rescue_low_confidence_lines(
    segments: list[dict[str, Any]],
    audio: Any,
    *,
    depth: str,
    language: str = "ja",
    config: QwenRescueConfig | None = None,
    aligner_fn: Callable[[np.ndarray, int, str, str], list[tuple[str, float, float]]] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> QwenRescueStats:
    """Rescue low-confidence or 2-pass-fallback lines in-place using Qwen3-ForcedAligner."""
    if not segments or audio is None:
        return QwenRescueStats()

    cfg = config or QwenRescueConfig()
    indices = select_rescue_indices(segments, depth=depth, config=cfg)
    if not indices:
        return QwenRescueStats()

    if aligner_fn is None and not is_qwen_rescue_available():
        return QwenRescueStats(candidate_lines=len(indices), skipped_reason="unavailable")

    waveform, sample_rate = _extract_waveform_and_sr(audio)
    if sample_rate <= 0 or waveform.size == 0:
        return QwenRescueStats(candidate_lines=len(indices), skipped_reason="empty_audio")

    wav_mono = np.asarray(waveform, dtype=np.float32)
    if wav_mono.ndim == 2:
        wav_mono = np.mean(wav_mono, axis=0 if wav_mono.shape[0] <= wav_mono.shape[1] else 1)

    audio_duration = float(wav_mono.shape[0]) / float(sample_rate)
    windows = build_rescue_windows(segments, indices, audio_duration, cfg)
    if not windows:
        return QwenRescueStats(candidate_lines=len(indices), skipped_reason="no_valid_windows")

    qwen_lang = normalize_qwen_language(language)
    runner: _QwenAlignerRunner | None = None
    if aligner_fn is None:
        model_path = find_qwen_model_path()
        if model_path is None:
            return QwenRescueStats(candidate_lines=len(indices), skipped_reason="unavailable")
        runner = _QwenAlignerRunner(model_path)
        fn = runner
    else:
        fn = aligner_fn

    rescued_lines = 0
    windows_run = 0
    try:
        for run, win_start, win_end in windows:
            if cancel_check is not None and cancel_check():
                break

            s_idx = max(0, int(math.floor(win_start * sample_rate)))
            e_idx = min(wav_mono.shape[0], int(math.ceil(win_end * sample_rate)))
            if e_idx - s_idx < int(0.15 * sample_rate):
                continue

            slice_wav = wav_mono[s_idx:e_idx]
            line_texts = [str(segments[idx].get("text", "")).strip() for idx in run]
            joined_text = "\n".join(t for t in line_texts if t)
            if not joined_text:
                continue

            windows_run += 1
            items = fn(slice_wav, sample_rate, joined_text, qwen_lang)
            mapped = map_aligned_items_to_lines(
                line_texts, items, win_start, win_end, min_token_sec=cfg.min_token_sec
            )

            candidates = {}
            for idx, words in zip(run, mapped, strict=True):
                if not words:
                    continue
                new_start = float(words[0]["start"])
                new_end = float(words[-1]["end"])
                if not (
                    math.isfinite(new_start)
                    and math.isfinite(new_end)
                    and new_end - new_start >= cfg.min_token_sec
                ):
                    continue

                floor_t = candidates[idx - 1][1] if idx - 1 in candidates else (
                    float(segments[idx - 1]["end"]) if idx > 0 else 0.0
                )
                if new_start < floor_t - 0.02:
                    continue
                new_start = max(floor_t, new_start)
                if new_end - new_start >= cfg.min_token_sec:
                    candidates[idx] = (new_start, new_end, words)

            # Commit backwards so a rejected successor keeps its original boundary.
            for idx in reversed(candidates):
                new_start, new_end, words = candidates[idx]
                ceil_t = (
                    float(segments[idx + 1]["start"])
                    if idx + 1 < len(segments)
                    else audio_duration
                )
                if new_end > ceil_t + 0.02:
                    continue
                new_end = min(ceil_t, new_end)
                if new_end - new_start < cfg.min_token_sec:
                    continue

                seg = segments[idx]
                seg["start"] = round(new_start, 4)
                seg["end"] = round(new_end, 4)
                seg["words"] = words
                seg.pop("pron_segs", None)
                seg.pop("pron_segments", None)
                seg["rescued_by"] = "qwen3-forced-aligner"
                rescued_lines += 1
    finally:
        if runner is not None:
            runner.close()

    return QwenRescueStats(
        candidate_lines=len(indices),
        rescued_lines=rescued_lines,
        windows_run=windows_run,
    )
