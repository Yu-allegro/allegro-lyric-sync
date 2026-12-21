"""Read-only local desktop inventory. Never load model weights or contact a hub."""
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from allegro_lyric_sync.env import load_env


def inspect_files(paths: list[Path | None]) -> tuple[int, list[str]]:
    size = 0
    missing = []
    for path in paths:
        try:
            length = path.stat().st_size if path and path.is_file() else 0
        except OSError:
            length = 0
        if length:
            size += length
        else:
            missing.append(path.name if path else "未定位文件")
    return size, missing


def probe() -> dict:
    load_env()
    rows = []
    gpu = ""
    errors = []
    for name in ("torch", "torchaudio.functional", "librosa", "soundfile", "numpy", "transformers"):
        try:
            module = importlib.import_module(name)
            if name == "torch" and module.cuda.is_available():
                gpu = module.cuda.get_device_name(0)
            if name == "torchaudio.functional" and not hasattr(module, "forced_align"):
                errors.append("torchaudio 缺少 forced_align，请使用兼容版本（<2.9）")
        except Exception as exc:
            errors.append(f"{name}: {str(exc)[:150]}")

    def add(key, title, tier, path, files, problems=()):
        size, missing = inspect_files(files)
        reasons = list(problems)
        if missing:
            reasons.append("缺少或为空：" + "、".join(missing))
        rows.append(dict(key=key, title=title, tier=tier, path=str(path or ""), bytes=size,
                         ok=not reasons, detail="；".join(reasons)))

    add("python", f"Python {sys.version.split()[0]} 与推理依赖", "base", sys.executable, [], errors)
    from allegro_lyric_sync.config.settings import get_settings
    from allegro_lyric_sync.pipeline import _ffmpeg_executable, _mms_directory

    settings = get_settings()
    try:
        exe = shutil.which(_ffmpeg_executable())
    except RuntimeError:
        exe = None
    add("ffmpeg", "FFmpeg", "base", exe, [Path(exe) if exe else None])
    if errors:
        return dict(rows=rows, gpu=gpu, fast=False, heavy=False)

    from allegro_lyric_sync.alignment import omniasr_engine as omni
    from allegro_lyric_sync.alignment import owsm_engine as owsm
    from allegro_lyric_sync.alignment.hf_cache import find_cached_file
    from allegro_lyric_sync.audio import polarformer_separator as sep
    from allegro_lyric_sync.qwen_rescue import find_qwen_model_path, is_qwen_rescue_available

    checkpoint = find_cached_file(omni.MODEL_ID, omni.CHECKPOINT_NAME)
    tokenizer = find_cached_file(omni.MODEL_ID, omni.TOKENIZER_NAME)
    add("omni", "omniASR-CTC-300M", "base", checkpoint.parent if checkpoint else None,
        [checkpoint, tokenizer], [] if checkpoint and tokenizer else ["请关联包含 omniASR 权重与分词器的 HF hub"])
    add("cuda", "CUDA 显卡", "heavy", gpu, [], [] if gpu else ["未检测到 CUDA，可尝试快速预览"])
    folder = Path(settings.audio.separator_model_dir)
    try:
        reasons = sep._missing_reasons(folder)
    except Exception as exc:
        reasons = [str(exc)[:180]]
    add("separator", "BS-PolarFormer", "heavy", folder, list(sep._asset_paths(folder)), reasons)
    snapshot = owsm._find_snapshot()
    files = []
    if snapshot:
        exp = snapshot / "exp" / owsm.EXP_DIR_NAME
        files = [owsm._resolve_weight_file(snapshot), exp / "config.yaml",
                 snapshot / "data/token_list/bpe_unigram50000/bpe.model"]
    add("owsm", "OWSM CTC v4 1B", "heavy", snapshot, files,
        [] if snapshot else ["请关联包含 espnet/owsm_ctc_v4_1B 的 HF hub"])
    worker = Path(settings.alignment.owsm_python_path or owsm._default_owsm_python())
    issues = []
    if worker.is_file():
        try:
            result = subprocess.run(
                [str(worker), "-c", "import espnet2, sentencepiece; from torchaudio.functional import forced_align"],
                capture_output=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode:
                issues.append("独立环境缺少可用的 ESPnet、SentencePiece 或 forced_align")
        except (OSError, subprocess.TimeoutExpired):
            issues.append("独立解释器无法启动或检测超时")
    add("worker", "OWSM 独立解释器", "heavy", worker, [worker], issues)
    mms = _mms_directory()
    add("mms", "MMS Karaoke", "optional", mms,
        [mms / f for f in ("config.json", "vocab.json", "model.safetensors")] if mms else [],
        [] if mms else ["未安装、已禁用或文件不全"])
    override = os.environ.get("ALLEGRO_QWEN_ALIGNER_DIR")
    qwen = Path(override).expanduser() if override else find_qwen_model_path()
    weights = list(qwen.glob("*.safetensors")) if qwen else []
    add("qwen", "Qwen3 ForcedAligner", "optional", qwen, [qwen / "config.json", *weights] if qwen else [],
        [] if weights and is_qwen_rescue_available() else ["请检查本地权重与 qwen-asr"])
    pitch = Path(settings.melody.rmvpe_model_path)
    add("pitch", "RMVPE", "optional", pitch, [pitch])
    fast = all(row["ok"] for row in rows if row["tier"] == "base")
    heavy = fast and all(row["ok"] for row in rows if row["tier"] == "heavy")
    return dict(rows=rows, gpu=gpu, fast=fast, heavy=heavy)


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        print("@@PROBE@@" + json.dumps(probe(), ensure_ascii=False))
    except Exception as exc:
        print(f"模型检测失败：{exc}", file=sys.stderr)
        sys.exit(1)
