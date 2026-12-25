"""Lightweight waveform extraction and Windows MCI playback for timing adjustment."""
from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


@dataclass
class WaveformData:
    """Normalized mono peak envelope used by the timeline canvas."""

    peaks: np.ndarray
    bin_sec: float
    duration: float
    wav_path: Path


def _default_cache_dir() -> Path:
    try:
        from allegro_lyric_sync.config.settings import get_settings

        return get_settings().audio.temp_dir / "audio_cache"
    except Exception:  # noqa: BLE001
        return Path(tempfile.gettempdir()) / "allegro_lyric_sync_preview"


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        from allegro_lyric_sync.config.settings import get_settings

        override = getattr(get_settings().audio, "ffmpeg_path", None)
        if override and Path(override).is_file():
            return str(override)
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError("未找到 ffmpeg，无法抽取视频音轨用于波形预览")


def preview_cache_wav_path(media_path: Path, cache_dir: Path | None = None) -> Path:
    """Return deterministic cache path matching ``pipeline._ensure_readable_audio``."""
    base_dir = cache_dir if cache_dir is not None else _default_cache_dir()
    resolved = media_path.expanduser().resolve()
    st = resolved.stat()
    raw_id = f"{os.path.normcase(str(resolved))}|{st.st_size}|{st.st_mtime_ns}"
    digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:16]
    return base_dir / f"{digest}.wav"


def compute_waveform_peaks(wav_path: Path, bin_sec: float = 0.01) -> WaveformData:
    """Read a 16-bit PCM WAV file and compute normalized peak amplitudes."""
    import numpy as np

    if bin_sec <= 0:
        raise ValueError("bin_sec must be positive")
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sr = wf.getframerate()
        nframes = wf.getnframes()
        comptype = wf.getcomptype()
        if comptype != "NONE" or sampwidth != 2 or sr <= 0 or channels <= 0:
            raise ValueError(f"不支持的 WAV 格式: width={sampwidth}, comp={comptype}")
        raw = wf.readframes(nframes)

    duration = nframes / float(sr)
    if nframes == 0 or not raw:
        return WaveformData(
            peaks=np.zeros(0, dtype=np.float32),
            bin_sec=float(bin_sec),
            duration=duration,
            wav_path=wav_path,
        )

    samples = np.frombuffer(raw, dtype=np.int16)
    usable = (len(samples) // channels) * channels
    samples = samples[:usable]
    if channels > 1:
        mono = samples.reshape(-1, channels).astype(np.float32).mean(axis=1)
    else:
        mono = samples.astype(np.float32)

    abs_mono = np.abs(mono)
    bin_samples = max(1, int(round(sr * bin_sec)))
    full_bins = len(abs_mono) // bin_samples
    chunks: list[np.ndarray] = []
    if full_bins > 0:
        trimmed = abs_mono[: full_bins * bin_samples].reshape(full_bins, bin_samples)
        chunks.append(trimmed.max(axis=1))
    rem = len(abs_mono) - full_bins * bin_samples
    if rem > 0:
        chunks.append(np.array([float(abs_mono[full_bins * bin_samples :].max())], dtype=np.float32))
    peaks = np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, dtype=np.float32)

    peak_max = float(peaks.max()) if peaks.size else 0.0
    scale = peak_max if peak_max > 1.0 else 32768.0
    peaks = np.clip(peaks / scale, 0.0, 1.0).astype(np.float32)
    return WaveformData(peaks=peaks, bin_sec=float(bin_sec), duration=duration, wav_path=wav_path)


def _is_pcm16_wav(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as wf:
            return wf.getcomptype() == "NONE" and wf.getsampwidth() == 2 and wf.getframerate() > 0
    except (OSError, wave.Error, EOFError):
        return False


def prepare_preview_audio(
    media_path: Path,
    cache_dir: Path | None = None,
    bin_sec: float = 0.01,
) -> WaveformData:
    """Prepare a playable 16-bit PCM WAV and return its waveform peaks."""
    source = Path(media_path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"找不到音频/视频文件: {source}")

    if source.suffix.lower() == ".wav" and _is_pcm16_wav(source):
        return compute_waveform_peaks(source, bin_sec=bin_sec)

    cached = preview_cache_wav_path(source, cache_dir=cache_dir)
    if cached.is_file() and cached.stat().st_size > 44 and _is_pcm16_wav(cached):
        with suppress(OSError):
            os.utime(cached, None)
        return compute_waveform_peaks(cached, bin_sec=bin_sec)

    ffmpeg = _find_ffmpeg()
    cached.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{cached.stem}.", suffix=".tmp.wav", dir=cached.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "24000",
        "-c:a",
        "pcm_s16le",
        str(tmp_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=180,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"抽取预览音频失败: {(proc.stderr or '').strip()[:300]}")
        try:
            tmp_path.replace(cached)
        except PermissionError:
            if not (cached.is_file() and cached.stat().st_size > 44 and _is_pcm16_wav(cached)):
                raise
    finally:
        tmp_path.unlink(missing_ok=True)
    return compute_waveform_peaks(cached, bin_sec=bin_sec)


class WaveAudioPlayer:
    """Windows MCI ``waveaudio`` player with millisecond seek and range playback."""

    def __init__(self) -> None:
        self._alias = f"als_{os.getpid()}_{id(self) & 0xFFFFF}"
        self._loaded = False
        self._duration_ms = 0
        self._winmm = getattr(getattr(ctypes, "windll", None), "winmm", None) if sys.platform == "win32" else None

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    @property
    def duration(self) -> float:
        return self._duration_ms / 1000.0

    def _mci(self, command: str) -> tuple[int, str]:
        if self._winmm is None:
            return -1, ""
        buf = ctypes.create_unicode_buffer(256)
        rc = int(self._winmm.mciSendStringW(command, buf, 255, 0))
        return rc, buf.value

    def load(self, wav_path: Path) -> bool:
        self.close()
        if self._winmm is None or not Path(wav_path).is_file():
            return False
        path_str = str(Path(wav_path).resolve()).replace('"', "")
        rc, _ = self._mci(f'open "{path_str}" type waveaudio alias {self._alias}')
        if rc != 0:
            return False
        self._mci(f"set {self._alias} time format milliseconds")
        rc_len, length_str = self._mci(f"status {self._alias} length")
        if rc_len != 0:
            self._mci(f"close {self._alias}")
            return False
        try:
            self._duration_ms = max(0, int(length_str.strip()))
        except ValueError:
            self._duration_ms = 0
        self._loaded = True
        return True

    def play(self, start_sec: float, end_sec: float | None = None) -> bool:
        if not self._loaded:
            return False
        from_ms = max(0, min(self._duration_ms, int(round(max(0.0, start_sec) * 1000))))
        if end_sec is not None:
            to_ms = min(self._duration_ms, max(from_ms + 20, int(round(end_sec * 1000))))
            rc, _ = self._mci(f"play {self._alias} from {from_ms} to {to_ms}")
        else:
            rc, _ = self._mci(f"play {self._alias} from {from_ms}")
        return rc == 0

    def pause(self) -> None:
        if self._loaded:
            self._mci(f"pause {self._alias}")

    def resume(self) -> None:
        if self._loaded:
            self._mci(f"resume {self._alias}")

    def stop(self) -> None:
        if self._loaded:
            self._mci(f"stop {self._alias}")

    def close(self) -> None:
        if self._winmm is not None and self._loaded:
            self._mci(f"stop {self._alias}")
            self._mci(f"close {self._alias}")
        self._loaded = False
        self._duration_ms = 0

    def position(self) -> float:
        if not self._loaded:
            return 0.0
        rc, val = self._mci(f"status {self._alias} position")
        if rc != 0:
            return 0.0
        try:
            return max(0.0, int(val.strip()) / 1000.0)
        except ValueError:
            return 0.0

    def is_playing(self) -> bool:
        if not self._loaded:
            return False
        rc, mode = self._mci(f"status {self._alias} mode")
        return rc == 0 and mode.strip().lower() == "playing"
