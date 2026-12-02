"""Word/syllable-level spectral boundary snapping post-processor.

Refines internal word/syllable boundaries within each aligned line using
vocal-band energy dips and spectral flux onset peaks on the separated vocal
stem (or source audio when fast-path was used), without touching ``alignment/``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class SpectralSnapConfig:
    """Configuration for word/syllable spectral boundary snapping."""

    max_shift_sec: float = 0.10
    min_seg_sec: float = 0.03
    fmin_hz: float = 150.0
    fmax_hz: float = 4000.0
    hop_sec: float = 0.010
    win_sec: float = 0.025
    flux_weight: float = 0.65
    dip_weight: float = 0.35
    min_peak_score: float = 0.25


@dataclass
class SpectralSnapStats:
    """Summary metrics for a spectral boundary snapping pass."""

    total_boundaries: int = 0
    snapped_boundaries: int = 0
    mean_shift_ms: float = 0.0
    max_shift_ms: float = 0.0


def _rolling_mean(arr: np.ndarray, radius: int) -> np.ndarray:
    """Compute centered rolling mean with edge padding."""
    if arr.size == 0 or radius <= 0:
        return arr.astype(np.float64, copy=True)
    padded = np.pad(arr.astype(np.float64, copy=False), (radius, radius), mode="edge")
    csum = np.empty(padded.size + 1, dtype=np.float64)
    csum[0] = 0.0
    np.cumsum(padded, out=csum[1:])
    width = 2 * radius + 1
    return (csum[width:] - csum[:-width]) / float(width)


def _local_peaks_mask(arr: np.ndarray) -> np.ndarray:
    """Boolean mask of 1D local maxima (including plateau centers/edges)."""
    n = arr.size
    if n == 0:
        return np.zeros(0, dtype=bool)
    if n == 1:
        return arr > 0
    left = np.empty(n, dtype=bool)
    right = np.empty(n, dtype=bool)
    left[0] = True
    left[1:] = arr[1:] >= arr[:-1]
    right[-1] = True
    right[:-1] = arr[:-1] >= arr[1:]
    strict_neighbor = np.zeros(n, dtype=bool)
    strict_neighbor[1:] |= arr[1:] > arr[:-1]
    strict_neighbor[:-1] |= arr[:-1] > arr[1:]
    return (arr > 0) & left & right & strict_neighbor


def compute_vocal_boundary_curve(
    waveform: np.ndarray,
    sample_rate: int,
    config: SpectralSnapConfig | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute frame timestamps and combined onset/energy-dip boundary score."""
    cfg = config or SpectralSnapConfig()
    if sample_rate <= 0:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    wav = np.asarray(waveform, dtype=np.float64)
    if wav.ndim == 2:
        wav = np.mean(wav, axis=0 if wav.shape[0] <= wav.shape[1] else 1)
    elif wav.ndim > 2:
        wav = wav.reshape(-1)

    if wav.size == 0 or not np.any(np.isfinite(wav)):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    wav = np.nan_to_num(wav, nan=0.0, posinf=0.0, neginf=0.0)
    peak_amp = float(np.max(np.abs(wav)))
    if peak_amp < 1e-7:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    hop = max(1, int(round(cfg.hop_sec * sample_rate)))
    win = max(16, int(round(cfg.win_sec * sample_rate)))
    if wav.size < win:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    n_fft = 1 << (win - 1).bit_length()
    frames = np.lib.stride_tricks.sliding_window_view(wav, win)[::hop]
    n_frames = frames.shape[0]
    if n_frames < 3:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    hann = np.hanning(win)
    spec = np.fft.rfft(frames * hann, n=n_fft, axis=1)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sample_rate)

    fmax = min(cfg.fmax_hz, sample_rate * 0.5)
    band_mask = (freqs >= cfg.fmin_hz) & (freqs <= fmax)
    if not np.any(band_mask):
        band_mask = freqs > 0.0
    if not np.any(band_mask):
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    mag = np.abs(spec[:, band_mask])

    # 1. Vocal-band energy dip score
    log_e = np.log(np.mean(mag * mag, axis=1) + 1e-10)
    smooth_e = _rolling_mean(log_e, 1)
    radius = max(2, int(round(0.08 / max(cfg.hop_sec, 1e-4))))
    local_ref = _rolling_mean(smooth_e, radius)
    dip_raw = np.maximum(0.0, local_ref - smooth_e)

    dip_norm = np.zeros(n_frames, dtype=np.float64)
    if float(np.max(dip_raw)) >= 0.15:
        dip_peaks = dip_raw * _local_peaks_mask(dip_raw)
        pos_dips = dip_peaks[dip_peaks > 0.0]
        if pos_dips.size > 0:
            scale = max(float(np.percentile(pos_dips, 95)), 1e-6)
            dip_norm = np.clip(dip_peaks / scale, 0.0, 2.0)

    # 2. Spectral flux onset score
    log_mag = np.log1p(mag * 100.0)
    flux = np.zeros(n_frames, dtype=np.float64)
    flux[1:] = np.mean(np.maximum(0.0, log_mag[1:] - log_mag[:-1]), axis=1)
    flux_excess = np.maximum(0.0, flux - _rolling_mean(flux, radius))

    flux_norm = np.zeros(n_frames, dtype=np.float64)
    if float(np.max(flux_excess)) >= 0.02:
        pos_flux = flux_excess[flux_excess > 0.0]
        if pos_flux.size > 0:
            scale = max(float(np.percentile(pos_flux, 95)), 1e-6)
            flux_norm = np.clip(flux_excess / scale, 0.0, 2.0)

    scores = cfg.flux_weight * flux_norm + cfg.dip_weight * dip_norm
    times = (np.arange(n_frames, dtype=np.float64) * hop + win * 0.5) / float(sample_rate)
    return times, scores


def _pick_best_peak(
    t0: float,
    lo: float,
    hi: float,
    times: np.ndarray,
    scores: np.ndarray,
    cfg: SpectralSnapConfig,
) -> float | None:
    """Return best peak timestamp in [lo, hi] weighted by a Gaussian prior around t0."""
    if hi <= lo or times.size == 0:
        return None

    idx_lo = int(np.searchsorted(times, lo, side="left"))
    idx_hi = int(np.searchsorted(times, hi, side="right"))
    if idx_hi <= idx_lo:
        return None

    win_times = times[idx_lo:idx_hi]
    win_scores = scores[idx_lo:idx_hi]
    if win_scores.size == 0 or float(np.max(win_scores)) < cfg.min_peak_score:
        return None

    sigma = max(cfg.max_shift_sec * 0.7, 1e-3)
    prior = np.exp(-0.5 * ((win_times - t0) / sigma) ** 2)
    weighted = win_scores * prior

    # Prefer local peaks within the window; fall back to max weighted point if needed.
    peaks = _local_peaks_mask(win_scores)
    if np.any(peaks):
        cand_idx = np.flatnonzero(peaks)
        best_rel = cand_idx[int(np.argmax(weighted[cand_idx]))]
    else:
        best_rel = int(np.argmax(weighted))

    raw_best = float(win_scores[best_rel])
    if raw_best < cfg.min_peak_score:
        return None

    score_at_t0 = float(np.interp(t0, times, scores))
    if float(weighted[best_rel]) <= score_at_t0 + 1e-6:
        return None

    t_best = float(win_times[best_rel])
    return min(hi, max(lo, t_best))


def _snap_span_list(
    spans: list[dict[str, Any]],
    line_start: float,
    line_end: float,
    times: np.ndarray,
    scores: np.ndarray,
    cfg: SpectralSnapConfig,
    shifts_out: list[float],
) -> int:
    """Snap internal boundaries of a span list in-place. Returns boundary count checked."""
    if len(spans) < 2:
        return 0

    checked = 0
    for k in range(1, len(spans)):
        prev = spans[k - 1]
        curr = spans[k]
        if not isinstance(prev, dict) or not isinstance(curr, dict):
            continue
        if "start" not in prev or "end" not in prev or "start" not in curr or "end" not in curr:
            continue

        checked += 1
        prev_start = float(prev["start"])
        prev_end = float(prev["end"])
        t0 = float(curr["start"])
        curr_end = float(curr["end"])
        contiguous = abs(t0 - prev_end) <= 0.02

        if contiguous:
            lo = max(line_start, prev_start + cfg.min_seg_sec, t0 - cfg.max_shift_sec)
            hi = min(line_end, curr_end - cfg.min_seg_sec, t0 + cfg.max_shift_sec)
            best = _pick_best_peak(t0, lo, hi, times, scores, cfg)
            if best is not None:
                snapped = round(best, 4)
                if snapped >= prev_start + cfg.min_seg_sec and snapped <= curr_end - cfg.min_seg_sec:
                    prev["end"] = snapped
                    curr["start"] = snapped
                    shifts_out.append(abs(snapped - t0))
        else:
            lo = max(line_start, prev_end, t0 - cfg.max_shift_sec)
            hi = min(line_end, curr_end - cfg.min_seg_sec, t0 + cfg.max_shift_sec)
            best = _pick_best_peak(t0, lo, hi, times, scores, cfg)
            if best is not None:
                snapped = round(best, 4)
                if snapped >= prev_end and snapped <= curr_end - cfg.min_seg_sec:
                    curr["start"] = snapped
                    shifts_out.append(abs(snapped - t0))
    return checked


def _extract_waveform_and_sr(audio: Any) -> tuple[np.ndarray, int]:
    """Extract (waveform, sample_rate) from AudioData or a (waveform, sample_rate) tuple."""
    if isinstance(audio, tuple) and len(audio) == 2:
        return np.asarray(audio[0]), int(audio[1])
    if hasattr(audio, "waveform") and hasattr(audio, "sample_rate"):
        return np.asarray(audio.waveform), int(audio.sample_rate)
    raise TypeError(f"Unsupported audio object for spectral snapping: {type(audio).__name__}")


def snap_segments_to_spectrum(
    segments: list[dict[str, Any]],
    audio: Any,
    config: SpectralSnapConfig | None = None,
) -> SpectralSnapStats:
    """Snap internal word/syllable boundaries in ``segments`` toward spectral boundaries."""
    if not segments or audio is None:
        return SpectralSnapStats()

    cfg = config or SpectralSnapConfig()
    waveform, sample_rate = _extract_waveform_and_sr(audio)
    times, scores = compute_vocal_boundary_curve(waveform, sample_rate, cfg)
    if times.size == 0 or scores.size == 0:
        return SpectralSnapStats()

    total_boundaries = 0
    shifts_sec: list[float] = []

    for seg in segments:
        if not isinstance(seg, dict) or "start" not in seg or "end" not in seg:
            continue
        line_start = float(seg["start"])
        line_end = float(seg["end"])
        if not (math.isfinite(line_start) and math.isfinite(line_end)) or line_end <= line_start:
            continue

        words = seg.get("words")
        if isinstance(words, list) and len(words) >= 2:
            total_boundaries += _snap_span_list(
                words, line_start, line_end, times, scores, cfg, shifts_sec
            )

        pron_segs = seg.get("pron_segs")
        if isinstance(pron_segs, dict):
            for spans in pron_segs.values():
                if isinstance(spans, list) and len(spans) >= 2:
                    total_boundaries += _snap_span_list(
                        spans, line_start, line_end, times, scores, cfg, shifts_sec
                    )

        pron_segments = seg.get("pron_segments")
        if isinstance(pron_segments, list) and len(pron_segments) >= 2:
            total_boundaries += _snap_span_list(
                pron_segments, line_start, line_end, times, scores, cfg, shifts_sec
            )

    snapped = len(shifts_sec)
    if snapped == 0:
        return SpectralSnapStats(total_boundaries=total_boundaries)

    shifts_ms = [s * 1000.0 for s in shifts_sec]
    return SpectralSnapStats(
        total_boundaries=total_boundaries,
        snapped_boundaries=snapped,
        mean_shift_ms=round(sum(shifts_ms) / snapped, 2),
        max_shift_ms=round(max(shifts_ms), 2),
    )
