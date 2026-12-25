"""정렬 파이프라인 — 원본 ``everyric2/server/worker.py``의 새 스택 라우팅을 재현한다.

**무엇을 가져왔고 무엇을 버렸는가**

원본 ``worker.py``는 6,025줄이고 그 대부분이 웹 서버 계층이다: DB 세션·잡 큐·진행률
보고·ETA·리스 스윕·yt-dlp 다운로드·미디어 캐시·번역 레이어 persist·API 키 한도.
이 프로젝트는 "mp4 + 日文歌词 → 打好轴的中日双语字幕"라는 단일 목적이므로 그 계층을
아예 만들지 않는다.

**정렬 알고리즘 자체는 복사하지 않았다.** 전부 ``allegro_lyric_sync`` 패키지 안의 실제 모듈을
그대로 부른다(``alignment.factory``·``audio.separator``·``melody.extractor`` 등).
여기서 다시 구현한 것은 원본에서는 worker.py가 하던 **단계 배선**뿐이다:

    fast(무분리 omniASR) → [라인 신뢰도 미달이면] deep(분리 + owsm 앵커 + 2패스)

라우팅 규칙·문턱값은 ``worker._run_new_stack_alignment``와 동일하게 유지했다 —
근거가 실측 문서에 묶여 있는 값들이라(``docs/research/2026-07-30-model-replacement/``)
임의로 바꾸면 이 프로젝트만 다른 결과를 낸다.
"""
from __future__ import annotations

import logging
import math
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _mms_directory() -> Path | None:
    """Resolve only explicitly installed, local safetensors assets."""
    override = os.getenv("ALLEGRO_MMS_MODEL_DIR", "").strip()
    if override.lower() in {"off", "0"}:
        return None
    roots = [Path(__file__).resolve().parents[1]]
    if env_file := os.getenv("ALLEGRO_SYNC_ENV"):
        roots.insert(0, Path(env_file).resolve().parent)
    candidates = [Path(override)] if override else [p / ".models" / "mms-karaoke" for p in roots]
    for folder in candidates:
        if all((folder / name).is_file() for name in ("config.json", "vocab.json", "model.safetensors")):
            return folder
    return None


def _use_mms(lang, lyric_lines, min_depth):
    if lang != "ja" or min_depth == "fast":
        return False
    return any(re.search(r"[ぁ-ゖァ-ヺ]", line.text) for line in lyric_lines) and _mms_directory() is not None


# 원본 worker.py의 깊이 어휘 그대로. 값을 바꾸지 마라 — 라우팅 문턱값이 이 이름에 묶여 있다.
_DEPTH_FAST = "fast"
_DEPTH_MEDIUM = "medium"
_DEPTH_HEAVY = "heavy"

# 원본 worker.py의 _ROUTE_THRESHOLD와 **같은 값**이어야 한다. 이건 튜닝 파라미터가 아니라
# 라우팅 어휘 자체다 — 원본 주석: "난이도 라우팅 상수 (scripts/bench_adapters/routed.py
# 이식, 전곡 74곡 감사로 확정 — 바꾸지 마라)".
#
# 실수 이력: 처음에 -0.35로 적었다(라인 logConf 중앙값이 늘 음수라 "적당히 낮은 값"으로
# 보였다). 그런데 원본은 -11.0이다 — logConf는 log(확률)이라 정상곡도 -1~-3이 흔하고,
# -0.35면 **거의 모든 곡이 승급**해 fast 경로의 존재 이유(분리·2패스 비용 회피)가 사라진다.
# 결과 자체는 heavy가 더 정확하므로 틀리진 않지만, 원본과 다른 곡 분류를 하게 된다 —
# 그리고 이 프로젝트의 목표는 "원본과 같은 결과"다.
_ROUTE_THRESHOLD = -11.0


class SyncCancelled(RuntimeError):
    """用户在安全阶段边界请求停止。与真正的算法失败分开呈现。"""


def _check_cancel(cancel_check: Callable[[], bool] | None) -> None:
    if cancel_check is not None and cancel_check():
        raise SyncCancelled("已请求停止")


@dataclass
class SyncOutcome:
    """정렬 한 곡의 결과 — CLI가 그대로 소비한다."""

    segments: list[dict[str, Any]]
    """한 줄 = ``{text, start, end, confidence?, words?, pron, pron_segs, pronunciation}``.

    원본 서버가 와이어로 내보내던 세그먼트와 같은 모양을 유지한다 — 그래야
    ``output/formatters.py``의 SRT/ASS/LRC 포맷터와 ``text.pron_style`` 표기 선택을
    손대지 않고 그대로 쓸 수 있다.
    """

    depth: str
    """실제로 채택된 깊이 (fast / medium / heavy)."""

    engine: str
    alignment_text: str
    quality_score: float | None = None
    key: dict[str, Any] | None = None
    tempo: dict[str, Any] | None = None
    vad_regions: list[tuple[float, float]] | None = None
    routing: dict[str, Any] = field(default_factory=dict)


class _PathBridgedRefiner:
    """``refine_window.SyllableRefiner`` 协议与 ``BaseAlignmentEngine.emission_for`` 之间的接线层。

    两个契约对 ``emission_for`` 的**入参类型**要求不同，这是原项目里就存在的落差：
    ``refine_window.refine_lines`` 传的是 **Path**（``SyllableRefiner`` 协议 +
    ``tests/test_refine_window.py`` 的 ``_FakeRefiner.emission_for(self, audio_path: Path)``
    把这条契约钉死了），而 ``OmniASREngine.emission_for`` 继承自
    ``BaseAlignmentEngine``、要的是 **AudioData**。把引擎直接当 refiner 传进去，Path 会
    落到 AudioData 的位置上，``AudioLoader.prepare_for_alignment`` 立刻炸。

    两边各有测试固定契约，所以谁都不能改 —— 由这层适配器吸收，与原项目同一做法。
    """

    def __init__(self, engine: Any, loader: Any) -> None:
        self._engine = engine
        self._loader = loader

    def emission_for(self, audio_path: Path) -> Any:
        audio = self._loader.load(audio_path)
        return self._engine.emission_for(audio)


def _geomean(values: list[Any]) -> float | None:
    """원본 worker._geomean과 같은 공식 — 라인 신뢰도 집계."""
    nums = [float(v) for v in values if v is not None and float(v) > 0]
    if not nums:
        return None
    return math.exp(sum(math.log(v) for v in nums) / len(nums))


def _line_log_conf_median(results: list[Any]) -> float | None:
    """라인별 log 확률의 중앙값 — 라우팅 판정 입력(원본과 동일)."""
    vals: list[float] = []
    for r in results:
        conf = r.confidence
        if conf is None and r.word_segments:
            conf = _geomean([w.confidence for w in r.word_segments])
        if conf is not None and conf > 0:
            vals.append(math.log(conf))
    if not vals:
        return None
    vals.sort()
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _pron_seg_to_wire(span: Any) -> dict[str, Any]:
    """PronSegmentSpan → 와이어 dict (원본 worker._pron_seg_to_wire와 같은 키)."""
    out: dict[str, Any] = {"text": span.text, "start": span.start, "end": span.end}
    if getattr(span, "resolved", None) is not None:
        out["resolved"] = span.resolved
    if getattr(span, "confidence", None) is not None:
        out["confidence"] = span.confidence
    return out


def _stranded_count(results: list[Any], activity: Any) -> int:
    """좌초 시그니처 개수 — heavy 승급 채택 여부 판정(원본과 동일한 정의)."""
    if activity is None:
        return 0
    from allegro_lyric_sync.alignment.display_fixes import _stranded_sites

    return _stranded_sites(results, activity.regions)


def _write_vocal_preview(source: Path, target: Path) -> None:
    import subprocess

    try:
        subprocess.run(
            [_ffmpeg_executable(), "-v", "error", "-nostdin", "-y", "-i", str(source),
             "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(target)],
            check=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        target.unlink(missing_ok=True)
        logger.warning("无法生成纯人声试听，仍可使用原曲", exc_info=True)


def _write_stems_for_two_pass(sep_result: Any, temp_dir: Path) -> tuple[Path, Path]:
    """2패스가 쓰는 vocals/inst wav를 임시 디렉터리에 쓴다 (원본과 동일한 배치).

    ``_dominance_curve``가 ``vocals.wav`` 옆의 ``inst.wav``를 찾으므로 **이름과 동배치가
    계약이다** — 바꾸면 늘이기 게이트가 조용히 꺼진다(원본 주석의 경고 그대로).
    """
    from allegro_lyric_sync.config.paths import create_unique_dir

    stems_dir = create_unique_dir(temp_dir, "twopass_")
    vocals_path = stems_dir / "vocals.wav"
    sep_result.vocals.to_file(vocals_path)
    sep_result.accompaniment.to_file(stems_dir / "inst.wav")
    return stems_dir, vocals_path


_AUDIO_EXTS = {".m4a", ".wav", ".flac", ".ogg", ".opus", ".wma", ".mp3", ".aac"}


def _ffmpeg_executable() -> str:
    """ffmpeg 路径 —— 优先 PATH，其次 .env 里的显式覆盖。

    为什么需要它：``AudioLoader`` 只认音频扩展名（m4a/wav/flac/mp3/…），**不认 mp4**。
    原服务器能处理视频是因为它走 yt-dlp 下载 → 媒体缓存转码那条路；把一个 mp4 直接交给
    ``/api/sync/local`` 同样会报 UnsupportedFormatError（实测）。本项目的输入契约就是
    成片 mp4，所以抽音轨这一步必须自己做。
    """
    import shutil as _shutil

    found = _shutil.which("ffmpeg")
    if found:
        return found
    override = getattr(self_settings(), "ffmpeg_path", None)
    if override and Path(override).is_file():
        return str(override)
    raise RuntimeError(
        "找不到 ffmpeg —— 视频输入（mp4/mkv…）需要它抽取音轨。"
        "请把 ffmpeg 放进 PATH，或在 .env 设置 EVERYRIC_AUDIO_FFMPEG_PATH。"
    )


def self_settings() -> Any:
    from allegro_lyric_sync.config.settings import get_settings

    return get_settings().audio


def _prune_audio_cache(cache_dir: Path, keep: int = 5) -> None:
    """保留最近使用的若干份音轨缓存，避免临时目录无限增长。"""
    import os as _os

    entries: list[tuple[float, Path]] = []
    try:
        for item in cache_dir.iterdir():
            if item.suffix.lower() != ".wav" or item.name.endswith(".tmp.wav"):
                continue
            try:
                entries.append((item.stat().st_mtime, item))
            except OSError:
                continue
    except OSError:
        return
    entries.sort(key=lambda pair: pair[0], reverse=True)
    for _mtime, stale in entries[keep:]:
        try:
            _os.unlink(stale)
        except OSError:
            pass


def _ensure_readable_audio(
    media_path: Path,
    temp_dir: Path,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[Path, Path | None]:
    """媒体文件 → ``AudioLoader`` 能读的音频文件。

    视频转码用可轮询的子进程：每 200ms 响应一次停止请求；任何失败/取消都清理预创建
    的 WAV。已经是音频扩展名时原样返回，不做有损转码；视频按文件指纹短时缓存抽出的
    24kHz WAV，避免同一首歌反复调试时重复转码。
    """
    if media_path.suffix.lower() in _AUDIO_EXTS:
        return media_path, None

    import hashlib
    import os as _os
    import subprocess
    import tempfile
    import time

    _check_cancel(cancel_check)
    try:
        st = media_path.stat()
        raw_id = f"{_os.path.normcase(str(media_path.resolve()))}|{st.st_size}|{st.st_mtime_ns}"
        cache_key = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:16]
    except OSError:
        cache_key = None

    cached: Path | None = None
    work_dir = temp_dir
    if cache_key is not None:
        work_dir = temp_dir / "audio_cache"
        cached = work_dir / f"{cache_key}.wav"
        try:
            if cached.is_file() and cached.stat().st_size > 0:
                try:
                    _os.utime(cached, None)
                except OSError:
                    pass
                logger.info("复用已抽取音轨缓存: %s → %s", media_path.name, cached.name)
                return cached, None
        except OSError:
            pass

    executable = _ffmpeg_executable()  # 在创建临时文件前先确认，避免失败路径泄漏空文件
    work_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{cache_key}." if cache_key is not None else f"{media_path.stem}."
    suffix = ".tmp.wav" if cached is not None else ".src.wav"
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=work_dir)
    _os.close(fd)
    target = Path(tmp_name)
    cmd = [
        executable, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(media_path),
        "-vn",
        "-ac", "1",
        "-ar", "24000",
        str(target),
    ]
    logger.info("抽取音轨: %s → %s", media_path.name, cached.name if cached is not None else target.name)
    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        started = time.monotonic()
        stderr = ""
        while True:
            if cancel_check is not None and cancel_check():
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate(timeout=5)
                raise SyncCancelled("已请求停止")
            if time.monotonic() - started > 1800:
                proc.kill()
                _stdout, stderr = proc.communicate(timeout=5)
                raise RuntimeError("ffmpeg 抽取音轨超时（30 分钟）")
            try:
                _stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
        if proc.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError(
                f"ffmpeg 抽取音轨失败（退出码 {proc.returncode}）: {stderr.strip()[:400]}"
            )
        if cached is not None:
            try:
                _os.replace(target, cached)
            except PermissionError:
                if not cached.is_file() or cached.stat().st_size <= 44:
                    raise
                target.unlink()
            _prune_audio_cache(work_dir)
            return cached, None
        return target, target
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        if proc is not None and proc.stderr is not None:
            proc.stderr.close()


class LyricSyncPipeline:
    """Single-job desktop pipeline; release models at stage and job boundaries."""

    def __init__(self, settings: Any | None = None) -> None:
        self._settings = settings
        self.vocal_preview: Path | None = None
        self.progress: Callable[[str, int, str], None] = lambda *_: None

    @property
    def settings(self) -> Any:
        if self._settings is None:
            from allegro_lyric_sync.config.settings import get_settings

            self._settings = get_settings()
        return self._settings

    # ---------------------------------------------------------------- 공개 진입점
    def sync_file(
        self,
        media_path: Path | str,
        lyric_texts: list[str],
        language: str | None = None,
        *,
        min_depth: str | None = None,
        with_melody: bool = True,
        spectral_snap: bool = False,
        qwen_rescue: bool = True,
        mms_enabled: bool = True,
        cancel_check: Callable[[], bool] | None = None,
    ) -> SyncOutcome:
        """미디어 파일(영상/오디오) + 가사 줄 → 정렬 결과.

        ``media_path``는 ffmpeg가 읽을 수 있으면 무엇이든 된다(mp4/mkv/wav/m4a…).
        오디오 확장자가 아니면 **ffmpeg로 음원을 뽑아 임시 wav로 만든 뒤** 로더에 넘긴다
        (``_ensure_readable_audio`` 참고 — 로더가 mp4를 모르기 때문이다).
        """
        from allegro_lyric_sync.audio.loader import AudioLoader
        from allegro_lyric_sync.inference.prompt import LyricLine

        _check_cancel(cancel_check)
        media_path = Path(media_path)
        if not media_path.is_file():
            raise FileNotFoundError(f"미디어 파일이 없다: {media_path}")

        lines = [
            LyricLine(text=t.strip(), line_number=i + 1)
            for i, t in enumerate(lyric_texts)
            if t.strip()
        ]
        if not lines:
            raise ValueError("가사가 비어 있다 — 정렬할 줄이 하나도 없다")

        self.progress("read", 6, "提取音频")
        readable, cleanup = _ensure_readable_audio(
            media_path, Path(self.settings.audio.temp_dir), cancel_check
        )
        try:
            _check_cancel(cancel_check)
            audio = AudioLoader().load(readable)
        finally:
            if cleanup is not None:
                cleanup.unlink(missing_ok=True)
        _check_cancel(cancel_check)
        return self.sync_audio(
            audio,
            lines,
            language=language,
            min_depth=min_depth,
            with_melody=with_melody,
            spectral_snap=spectral_snap,
            qwen_rescue=qwen_rescue, mms_enabled=mms_enabled,
            cancel_check=cancel_check,
        )

    def sync_audio(
        self,
        audio: Any,
        lyric_lines: list[Any],
        language: str | None = None,
        *,
        min_depth: str | None = None,
        with_melody: bool = True,
        spectral_snap: bool = False,
        qwen_rescue: bool = True,
        mms_enabled: bool = True,
        cancel_check: Callable[[], bool] | None = None,
    ) -> SyncOutcome:
        """이미 로드된 ``AudioData`` + ``LyricLine`` 목록 → 정렬 결과."""
        from allegro_lyric_sync.memory import release_models

        try:
            return self._sync_audio(
                audio, lyric_lines, language, min_depth=min_depth,
                with_melody=with_melody, spectral_snap=spectral_snap,
                qwen_rescue=qwen_rescue, mms_enabled=mms_enabled,
                cancel_check=cancel_check,
            )
        finally:
            release_models()

    def _sync_audio(
        self, audio: Any, lyric_lines: list[Any], language: str | None = None,
        *, min_depth: str | None = None, with_melody: bool = True,
        spectral_snap: bool = False,
        qwen_rescue: bool = True,
        mms_enabled: bool = True,
        cancel_check: Callable[[], bool] | None = None,
    ) -> SyncOutcome:
        from allegro_lyric_sync.memory import release_models

        _check_cancel(cancel_check)
        settings = self.settings
        lang = language or settings.alignment.language or "ja"
        votes = settings.alignment

        # ---- 1단계: fast(무분리 omniASR) -------------------------------------
        from allegro_lyric_sync.alignment.factory import EngineFactory

        # Forced deep runs never use the preview alignment or its score.
        use_mms = mms_enabled and _use_mms(lang, lyric_lines, min_depth)
        want_deep = min_depth in (_DEPTH_MEDIUM, _DEPTH_HEAVY) or use_mms
        score = None
        if not want_deep:
            self.progress("preview", 16, "快速对齐")
            logger.info("快速对齐歌词")
            anchor = EngineFactory.get_engine("omniasr", votes)
            if not anchor.is_available():
                raise RuntimeError("omniasr 不可用，请检查模型和运行环境")
            try:
                fast_results = anchor.align(audio, lyric_lines, language=lang)
            finally:
                anchor.release_model()
                release_models()
            _check_cancel(cancel_check)
            score = _line_log_conf_median(fast_results)
        routing: dict[str, Any] = {
            "route": _DEPTH_FAST,
            "language": lang,
            "line_log_conf_median": None if score is None else round(score, 3),
            "threshold": _ROUTE_THRESHOLD,
        }

        # 사용자가 깊이를 강제하면 그대로 따른다(원본 /api/sync/local의 min_depth와 같은 뜻).
        if not want_deep and min_depth is None and (score is None or score < _ROUTE_THRESHOLD):
            want_deep = True
            routing["escalated_by"] = "line_log_conf_median"
        if min_depth is not None:
            routing["forced_min_depth"] = min_depth

        if not want_deep:
            # fast로 끝 — 분리를 아예 안 한 것 자체가 이 라우팅의 이득이다.
            return self._finish(
                fast_results, {}, _DEPTH_FAST, anchor, audio, lang, routing,
                with_melody=with_melody, spectral_snap=spectral_snap,
                qwen_rescue=qwen_rescue,
                cancel_check=cancel_check,
            )

        # ---- 2단계: deep(분리 → owsm 앵커 → 2패스 리파인) ---------------------
        from allegro_lyric_sync.audio.separator import get_shared_separator

        _check_cancel(cancel_check)
        self.progress("separate", 24, "分离人声")
        logger.info("分离人声")
        sep_result = get_shared_separator(settings.audio).separate(audio, use_gpu=True)
        _check_cancel(cancel_check)
        depth = _DEPTH_HEAVY if (min_depth == _DEPTH_HEAVY or lang != "en") else _DEPTH_MEDIUM
        routing["route"] = depth

        release_models()
        logger.info("已释放分离阶段的模型和缓存")

        deep = self._run_deep_stage(
            audio, sep_result, lyric_lines, lang, depth, use_mms=use_mms, cancel_check=cancel_check
        )

        # heavy 승급 판정 — medium 결과에 좌초 시그니처가 남을 때만, 개선될 때만 채택
        if depth == _DEPTH_MEDIUM:
            before = _stranded_count(deep["results"], deep["activity"])
            if before > 0:
                escalated = self._run_deep_stage(
                    audio, sep_result, lyric_lines, lang, _DEPTH_HEAVY,
                    cancel_check=cancel_check,
                )
                after = _stranded_count(escalated["results"], escalated["activity"])
                if after < before:
                    logger.info("heavy 승급 채택: 좌초 %d → %d", before, after)
                    routing.update(route=_DEPTH_HEAVY, stranded_before=before, stranded_after=after)
                    return self._finish(
                        escalated["results"], escalated["pron_data"], _DEPTH_HEAVY,
                        escalated["engine"], audio, lang, routing,
                        with_melody=with_melody, vocals=sep_result.vocals,
                        spectral_snap=spectral_snap,
                        qwen_rescue=qwen_rescue,
                        cancel_check=cancel_check,
                    )
                logger.info("heavy 승급 기각(개선 없음): %d → %d", before, after)

        return self._finish(
            deep["results"], deep["pron_data"], depth, deep["engine"], audio, lang, routing,
            mms_anchors=deep.get("mms_anchors") if use_mms else None,
            with_melody=with_melody, vocals=sep_result.vocals,
            spectral_snap=spectral_snap,
            qwen_rescue=qwen_rescue,
            cancel_check=cancel_check,
        )

    # ---------------------------------------------------------------- 내부 단계
    def _run_deep_stage(
        self,
        audio: Any,
        sep_result: Any,
        lyric_lines: list[Any],
        lang: str,
        depth: str,
        *,
        use_mms: bool = False,
        cancel_check: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """분리 스템 위에서 owsm 앵커로 정렬한 뒤 omniASR 2패스로 음절 타이밍을 잡는다.

        원본 ``worker._run_deep_stage``의 핵심 순서를 그대로 따른다:
        앵커 정렬 → 우세도 기반 병리 라인 클램프 → VAD 후처리 → 2패스 리파인.
        """
        from allegro_lyric_sync.alignment import display_fixes as df
        from allegro_lyric_sync.alignment.factory import EngineFactory
        from allegro_lyric_sync.alignment.refine_window import TwoPassRefineConfig, refine_lines
        from allegro_lyric_sync.audio.loader import AudioLoader
        from allegro_lyric_sync.audio.vad import VocalActivityDetector

        _check_cancel(cancel_check)
        settings = self.settings
        vocals = sep_result.vocals

        # Also applies when medium escalates to heavy: no refiner may remain
        # resident while the separate OWSM process loads its weights.
        from allegro_lyric_sync.memory import release_models

        release_models()
        self.progress("anchor", 45, "OWSM 锚点对齐")
        logger.info("OWSM 对齐歌词")
        anchor = EngineFactory.get_engine("owsm", settings.alignment)
        if not anchor.is_available():
            raise RuntimeError(
                "owsm 앵커를 쓸 수 없다 — 깊은 단계(medium/heavy)의 필수 구성요소다. "
                "EVERYRIC_ALIGNMENT_OWSM_PYTHON_PATH가 올바른 .venv-owsm를 가리키는지 확인해라."
            )
        results = anchor.align(vocals, lyric_lines, language=lang)
        mms_anchors = None
        if depth == _DEPTH_HEAVY and use_mms:
            mms_anchors = [round(r.start_time * 1000) for r in results]
        _check_cancel(cancel_check)

        # 우세도 활동 곡선 — VAD가 못 가르는 자리를 이 신호가 가른다.
        activity = df.dominance_activity_from_waveforms(
            vocals.waveform, sep_result.accompaniment.waveform, vocals.sample_rate
        )
        if activity is not None:
            df._clamp_pathological(results, activity.regions)

        # VAD 후처리 (원본과 동일하게 extend_to_vocal=False — 그 연장은 아래 문장 끝
        # 연장이 담당한다. 둘을 같이 켜면 서로를 덮어쓴다.)
        vad_regions: list[tuple[float, float]] | None = None
        vad_result = None
        try:
            from allegro_lyric_sync.alignment.timing_postprocess import TimingPostProcessor

            self.progress("vad", 58, "分析人声区间")
            vad_result = VocalActivityDetector().detect(vocals)
            pp = TimingPostProcessor(settings.segmentation, extend_to_vocal=False).process(
                results, vad_result, "line"
            )
            results = pp.results
            vad_regions = [(round(r.start, 2), round(r.end, 2)) for r in vad_result.regions]
        except Exception:
            logger.exception("VAD 후처리 실패 — 앵커 타이밍을 그대로 쓴다")
        _check_cancel(cancel_check)

        # ── 소절 끝 라인의 꼬리 연장 ─────────────────────────────────────────
        #
        # **이 단계를 빠뜨리면 정렬 결과가 통째로 짧아진다.** CTC는 마지막 음절을 온셋에서
        # 끊어 늘임음의 감쇠를 따라가지 않는다 — 실측(원본 주석): phrase-final 라인의
        # 86~100%가 median 0.4~0.66초 일찍 끝난다. 이 프로젝트에서도 똑같이 재현됐다:
        # 이 호출 없이 돌린 첫 end-to-end는 손수정 축 대비 median 0.438초 짧았고,
        # 원본(이 호출 포함)은 0.060초였다 — 7배 차이다.
        #
        # 순서가 계약이다: 2패스 리파인은 "앵커가 확정한 라인 경계" 위에서만 음절을
        # 배치하므로, 경계를 움직이는 이 연장은 반드시 refine_lines **이전**에 끝나야 한다.
        if vad_result is not None:
            from allegro_lyric_sync.alignment.phrase_tails import extend_phrase_final_tails

            before = [(r.start_time, r.end_time) for r in results]
            extend_phrase_final_tails(results, vad_result, set())
            moved = sum(
                1 for (_, b), r in zip(before, results, strict=False) if abs(r.end_time - b) > 1e-6
            )
            if moved:
                logger.info("문장 끝 꼬리 연장: %d/%d줄", moved, len(results))

        if activity is not None:
            df.apply_stranded_corrections(results, activity)

        # ---- 2패스 리파인: 음절 단위 실측 타이밍 ----------------------------
        _check_cancel(cancel_check)
        refiner = (
            anchor
            if getattr(anchor, "ENGINE_TYPE", None) == "omniasr"
            else EngineFactory.get_engine("omniasr", settings.alignment)
        )
        if not refiner.is_available():
            raise RuntimeError(
                "omniasr 리파이너를 쓸 수 없다 — 2패스 음절 타이밍의 필수 구성요소다."
            )

        stems_dir: Path | None = None
        self.progress("refine", 70, "omniASR 细化音节")
        logger.info("细化音节时间")
        try:
            stems_dir, vocals_path = _write_stems_for_two_pass(sep_result, settings.audio.temp_dir)
            bridged = _PathBridgedRefiner(refiner, AudioLoader())
            refined = refine_lines(
                results,
                [ln.text for ln in lyric_lines],
                bridged,
                vocals_path,
                language=lang,
                config=TwoPassRefineConfig(
                    apply_line_tails=settings.alignment.two_pass_apply_line_tails
                ),
            )
            _check_cancel(cancel_check)
            if self.vocal_preview is not None:
                _write_vocal_preview(vocals_path, self.vocal_preview)
        finally:
            refiner.release_model()
            release_models()
            if stems_dir is not None:
                shutil.rmtree(stems_dir, ignore_errors=True)

        pron_data: dict[int, dict[str, Any]] = {}
        fallbacks: dict[str, int] = {}
        for i, rl in enumerate(refined):
            entry: dict[str, Any] = {}
            if rl.pron.get("hangul"):
                entry["pronunciation"] = rl.pron["hangul"]
            if rl.pron_segs.get("hangul"):
                entry["pron_segments"] = [_pron_seg_to_wire(s) for s in rl.pron_segs["hangul"]]
            if rl.pron:
                entry["pron"] = dict(rl.pron)
            if rl.pron_segs:
                entry["pron_segs"] = {
                    k: [_pron_seg_to_wire(s) for s in segs] for k, segs in rl.pron_segs.items()
                }
            if entry:
                pron_data[i] = entry
            elif rl.fallback_reason:
                fallbacks[rl.fallback_reason] = fallbacks.get(rl.fallback_reason, 0) + 1
        if fallbacks:
            logger.warning(
                "2패스가 %d/%d줄에서 앵커 세그먼트로 폴백했다(실측 음절 타이밍 없음): %s",
                sum(fallbacks.values()), len(refined),
                ", ".join(f"{k}={v}" for k, v in sorted(fallbacks.items())),
            )

        # 늘인 라인 꼬리를 line.end에 되돌려 반영(원본의 두 패스 설정과 같은 스위치).
        if settings.alignment.two_pass_apply_line_tails:
            moved = _tail_extended_lines(results, refined)
            if moved:
                logger.info("늘임 반영: %d/%d줄의 line.end 갱신", len(moved), len(results))

        return {
            "results": results,
            "pron_data": pron_data,
            "engine": anchor,
            "mms_anchors": mms_anchors,
            "activity": activity,
            "vad_regions": vad_regions,
        }

    # ---------------------------------------------------------------- 조립
    def _finish(
        self,
        results: list[Any],
        pron_data: dict[int, dict[str, Any]],
        depth: str,
        engine: Any,
        audio: Any,
        lang: str,
        routing: dict[str, Any],
        with_melody: bool = True,
        vocals: Any = None,
        spectral_snap: bool = False,
        qwen_rescue: bool = True,
        cancel_check: Callable[[], bool] | None = None,
        mms_anchors: list[int] | None = None,
    ) -> SyncOutcome:
        """정렬 결과 → 와이어 세그먼트. 원본 worker의 직렬화 꼬리와 같은 모양을 만든다."""
        _check_cancel(cancel_check)
        segments: list[dict[str, Any]] = []
        for i, r in enumerate(results):
            seg: dict[str, Any] = {"text": r.text, "start": r.start_time, "end": r.end_time}
            line_conf = r.confidence
            if line_conf is None and r.word_segments:
                line_conf = _geomean([w.confidence for w in r.word_segments])
            if line_conf is not None:
                seg["confidence"] = round(line_conf, 6)
            if r.word_segments:
                seg["words"] = [
                    {"word": w.word, "start": w.start, "end": w.end, "confidence": w.confidence}
                    for w in r.word_segments
                ]
            pd = pron_data.get(i) or {}
            for key in ("pronunciation", "pron_segments", "pron", "pron_segs"):
                if pd.get(key):
                    seg[key] = pd[key]
            segments.append(seg)

        # 표기 다중 산출 — 2패스가 이미 낸 줄은 그대로 두고, 못 낸 줄만 원문에서 근사 생성한다.
        #
        # 원본은 이 자리에서 ``worker.attach_pron_variants``를 부르는데 그건 서버 계층
        # 함수라 여기 없다(이 프로젝트가 버린 계층). 대신 같은 재료를 직접 조합한다 —
        # 재료 자체는 전부 ``text/`` 안의 실제 모듈이다:
        #   かな = ja_reading.kana_reading()   (한자 독음)
        #   한글 = kana_hangul.kana_to_hangul()
        #   로마자 = kana_romaji.kana_to_romaji()
        # 즉 "서버가 하던 언어별 분기"만 뺀 것이고, 읽기·표기 변환 로직은 복사하지 않았다.
        from allegro_lyric_sync.memory import cuda_exhausted

        def note_oom(exc, name):
            if cuda_exhausted(exc):
                routing.setdefault("cuda_skipped", []).append(name)
                logger.warning("显存不足，跳过 %s，保留已有时间轴", name)

        if qwen_rescue:
            _check_cancel(cancel_check)
            try:
                self.progress("rescue", 82, "检查低置信行")
                from allegro_lyric_sync.qwen_rescue import rescue_low_confidence_lines

                rescue_audio = vocals if vocals is not None else audio
                rescue_stats = rescue_low_confidence_lines(
                    segments,
                    rescue_audio,
                    depth=depth,
                    language=lang,
                    cancel_check=cancel_check,
                )
                if rescue_stats.candidate_lines > 0 or rescue_stats.rescued_lines > 0:
                    routing["qwen_rescue"] = {
                        "candidate_lines": rescue_stats.candidate_lines,
                        "rescued_lines": rescue_stats.rescued_lines,
                        "windows_run": rescue_stats.windows_run,
                        "skipped_reason": rescue_stats.skipped_reason,
                    }
                if rescue_stats.rescued_lines > 0:
                    logger.info(
                        "Qwen3 低置信兜底: 修正 %d/%d 行 (%d 个窗口)",
                        rescue_stats.rescued_lines,
                        rescue_stats.candidate_lines,
                        rescue_stats.windows_run,
                    )
                elif rescue_stats.skipped_reason == "unavailable" and rescue_stats.candidate_lines > 0:
                    logger.info(
                        "发现 %d 行低置信/回退行，但未检测到本地 Qwen3-ForcedAligner，跳过兜底",
                        rescue_stats.candidate_lines,
                    )
            except SyncCancelled:
                raise
            except Exception as exc:
                note_oom(exc, "Qwen3")
                logger.warning("Qwen3 低置信兜底失败，保留原对齐时间轴", exc_info=True)

        self._derive_pron_variants(segments, lang)

        try:
            from allegro_lyric_sync.word_projection import project_segments_words

            projected = project_segments_words(segments, language=lang)
            if projected > 0:
                routing["word_projection_lines"] = projected
                logger.info("2-pass 逐字投影: %d/%d 行已回填至原文 words", projected, len(segments))
        except Exception:
            logger.warning("2-pass 逐字投影失败，保留原 words 时间轴", exc_info=True)

        if mms_anchors is not None:
            _check_cancel(cancel_check)
            try:
                from allegro_lyric_sync.memory import release_models
                from allegro_lyric_sync.mms_karaoke import refine

                release_models()
                self.progress("mms", 85, "MMS 日文歌唱时间校准")
                logger.info("MMS 日文歌唱时间校准")
                segments = refine(
                    segments, vocals, mms_anchors, _mms_directory(),
                    _ffmpeg_executable(), lambda: _check_cancel(cancel_check),
                )
                routing["mms_karaoke"] = "applied"
                logger.info("MMS 校准完成")
            except SyncCancelled:
                raise
            except Exception as exc:
                note_oom(exc, "MMS")
                routing["mms_karaoke"] = "fallback"
                logger.warning("MMS 对齐失败，保留原时间轴", exc_info=True)

        if spectral_snap:
            _check_cancel(cancel_check)
            try:
                self.progress("snap", 88, "字级声谱吸附")
                from allegro_lyric_sync.audio.spectral_snap import snap_segments_to_spectrum

                snap_audio = vocals if vocals is not None else audio
                snap_source = "vocals" if vocals is not None else "audio"
                snap_stats = snap_segments_to_spectrum(segments, snap_audio)
                routing["spectral_snap"] = {
                    "source": snap_source,
                    "total_boundaries": snap_stats.total_boundaries,
                    "snapped_boundaries": snap_stats.snapped_boundaries,
                    "mean_shift_ms": snap_stats.mean_shift_ms,
                    "max_shift_ms": snap_stats.max_shift_ms,
                }
                logger.info(
                    "字级声谱吸附(%s): %d/%d 边界微调 (均移 %.2fms, 最大 %.2fms)",
                    snap_source,
                    snap_stats.snapped_boundaries,
                    snap_stats.total_boundaries,
                    snap_stats.mean_shift_ms,
                    snap_stats.max_shift_ms,
                )
            except SyncCancelled:
                raise
            except Exception as exc:
                note_oom(exc, "声谱吸附")
                logger.warning("字级声谱吸附失败，保留原对齐时间轴", exc_info=True)

        # 멜로디(키 추정 + 음절별 음표) — **기본 꺼짐**.
        #
        # 원본 서버는 매 곡마다 f0를 뽑아 노트·키·템포를 붙였다(가라오케 음정 바용).
        # 이 프로젝트의 목적은 "축 + 读音 + 번역"이라 그 계산은 순수 부가 비용이다.
        # 필요하면 SyncOptions(with_melody=True)로 켠다.
        key_info = tempo_info = None
        if with_melody:
            _check_cancel(cancel_check)
            try:
                self.progress("melody", 94, "分析音高与调性")
                from allegro_lyric_sync.melody.extractor import MelodyExtractor

                extractor = MelodyExtractor()
                if extractor.is_available():
                    annotated = extractor.annotate_timestamps(audio, segments, vocals=vocals)
                    key_info = getattr(extractor, "last_key", None)
                    logger.info("멜로디 주석: %d개 구간, 키=%s", annotated, key_info)
            except SyncCancelled:
                raise
            except Exception as exc:
                note_oom(exc, "音高分析")
                logger.info("멜로디 분석 실패 — 정렬 결과는 그대로 유효하다", exc_info=True)
        _check_cancel(cancel_check)

        quality = None
        confs = [s["confidence"] for s in segments if s.get("confidence")]
        if confs:
            quality = _geomean(confs)

        return SyncOutcome(
            segments=segments,
            depth=depth,
            engine=getattr(engine, "ENGINE_TYPE", type(engine).__name__),
            alignment_text=f"{depth}-2pass" if pron_data else depth,
            quality_score=quality,
            key=key_info,
            tempo=tempo_info,
            vad_regions=None,
            routing=routing,
        )


    # ---------------------------------------------------------------- 표기 파생
    def _derive_pron_variants(self, segments: list[dict[str, Any]], lang: str) -> None:
        """가나/한글/로마자 표기를 채운다 — 이미 있는 줄은 건드리지 않는다.

        세 표기를 모두 내는 이유는 이 프로젝트의 산출물이 "日罗中英" 4줄 자막이기
        때문이다(사용자의 실제 워크플로). 2패스가 실측 음절 타이밍까지 낸 줄에는
        ``pron``/``pron_segs``가 이미 다 들어 있으므로 여기서는 **비어 있는 줄만**
        근사로 채운다 — 실측을 근사로 덮어쓰면 정밀도가 내려간다.
        """
        if not lang.startswith("ja"):
            return
        try:
            from allegro_lyric_sync.text.ja_reading import kana_reading
            from allegro_lyric_sync.text.kana_hangul import kana_to_hangul
            from allegro_lyric_sync.text.kana_romaji import kana_to_romaji
        except Exception:
            logger.warning("표기 변환 모듈을 불러오지 못했다 — 원문만 출력한다", exc_info=True)
            return

        filled = 0
        for seg in segments:
            text = seg.get("text") or ""
            if not text:
                continue
            pron = seg.get("pron")
            if isinstance(pron, dict) and pron.get("hangul") and pron.get("romaji"):
                continue  # 실측 표기가 이미 있다
            try:
                kana = kana_reading(text)
                if not kana:
                    continue
                derived = {
                    "kana": kana,
                    "hangul": kana_to_hangul(kana),
                    "romaji": kana_to_romaji(kana),
                }
            except Exception:
                logger.debug("표기 파생 실패: %r", text, exc_info=True)
                continue
            merged = dict(pron) if isinstance(pron, dict) else {}
            for k, v in derived.items():
                if v and not merged.get(k):
                    merged[k] = v
            seg["pron"] = merged
            if not seg.get("pronunciation") and merged.get("hangul"):
                seg["pronunciation"] = merged["hangul"]
            filled += 1
        if filled:
            logger.info("표기 근사 파생: %d줄(2패스 실측이 없던 줄)", filled)


def _tail_extended_lines(results: list[Any], refined: list[Any], key: str = "hangul") -> list[int]:
    """``refine_lines``가 늘인 라인 꼬리를 ``line.end``에 되돌려 반영한다.

    원본 ``worker._tail_extended_lines``와 같은 규칙이다. 다음 라인 시작에서 자르는
    이유도 같다: ``_extend_segments``가 라인 경계를 넘겨 늘여 둔 세그먼트를 그대로
    옮기면 자막이 다음 줄과 겹친다.
    """
    moved: list[int] = []
    for index, (result, line) in enumerate(zip(results, refined, strict=False)):
        segs = line.pron_segs.get(key)
        if not segs:
            continue
        last_end = max(
            (float(s.end) for s in segs if getattr(s, "end", None) is not None), default=None
        )
        if last_end is None or last_end <= result.end_time + 1e-6:
            continue
        if index + 1 < len(results):
            last_end = min(last_end, float(results[index + 1].start_time))
        if last_end <= result.end_time + 1e-6:
            continue
        result.end_time = float(last_end)
        moved.append(index)
    return moved
