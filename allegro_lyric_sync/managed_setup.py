"""Isolated Windows installer. Requires only the Python standard library."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name("model_catalog.json").read_text(encoding="utf8"))
MAIN = [
    "transformers==4.57.6", "librosa==0.11.0", "numpy==2.2.6", "soundfile", "pydantic>=2",
    "pydantic-settings>=2", "python-dotenv", "requests", "fugashi", "unidic-lite", "pykakasi",
    "pypinyin", "pyyaml", "torchfcpe==0.0.4", "imageio-ffmpeg==0.6.0",
]
FULL = [
    "audio-separator==0.44.1", "onnxruntime", "PoPE-pytorch==0.2.1", "beartype",
    "rotary-embedding-torch", "espnet==202609", "sentencepiece==0.2.1",
]
QWEN = ["qwen-asr==0.0.6"]
OWSM_FP32_NAME = "valid.total_count.ave_5best.till70epoch.pth"
OWSM_BF16_SUFFIX = ".bf16.pth"
BLOCK = 1024 * 1024

_CONVERT_OWSM_SCRIPT = """
import sys
from pathlib import Path
import torch

src = Path(sys.argv[1])
dst = Path(sys.argv[2])
part = dst.with_name(dst.name + ".part")
try:
    state = torch.load(src, map_location="cpu", weights_only=True)
    for key in sorted(state, key=lambda k: state[k].numel(), reverse=True):
        state[key] = state[key].to(torch.bfloat16)
    torch.save(state, part)
    check = torch.load(part, map_location="cpu", weights_only=True, mmap=True)
    if not state or state.keys() != check.keys() or any(
        check[k].dtype != state[k].dtype or not torch.equal(check[k], state[k]) for k in state
    ):
        raise ValueError("OWSM conversion verification failed")
    del check
    part.replace(dst)
except BaseException:
    part.unlink(missing_ok=True)
    raise
"""


def emit(label, done=0, total=0):
    print(json.dumps(dict(label=label, done=done, total=total), ensure_ascii=False), flush=True)


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(BLOCK), b""):
            checksum.update(block)
    return checksum.hexdigest()


def download(item, target, progress, opener=urllib.request.urlopen):
    """Only a complete pinned file is visible under the final filename."""
    target.parent.mkdir(parents=True, exist_ok=True)
    size, expected = item["size"], item["sha256"]
    if target.is_file() and target.stat().st_size == size and digest(target) == expected:
        progress(size)
        return
    part = target.with_name(target.name + ".part")
    for attempt in range(3):
        offset = part.stat().st_size if part.exists() else 0
        if offset >= size:
            if offset == size and digest(part) == expected:
                part.replace(target)
                progress(size)
                return
            part.unlink()
            offset = 0
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            request = urllib.request.Request(item["url"], headers=headers)
            with opener(request, timeout=60) as response:
                if response.status == 200:
                    offset = 0
                elif response.status != 206 or response.headers.get("Content-Range") != f"bytes {offset}-{size-1}/{size}":
                    raise ValueError("服务器返回的续传范围不匹配")
                with part.open("ab" if offset else "wb") as stream:
                    last = 0
                    while block := response.read(BLOCK):
                        offset += len(block)
                        if offset > size:
                            raise ValueError("下载超出预期大小")
                        stream.write(block)
                        if time.monotonic() - last >= 0.3:
                            progress(offset)
                            last = time.monotonic()
            if offset != size:
                raise ConnectionError("文件传输中断")
        except (OSError, urllib.error.URLError) as exc:
            if attempt == 2:
                raise RuntimeError(f"{target.name} 下载失败，重新选择同一目录可以续传：{exc}") from exc
            time.sleep(2 ** attempt)
            continue
        if digest(part) != expected:
            part.unlink()
            raise ValueError(f"{target.name} SHA-256 校验失败，未启用")
        part.replace(target)
        progress(size)
        return


def is_owsm_fp32(item):
    return Path(item["path"]).name == OWSM_FP32_NAME


def owsm_bf16_path(fp32_path):
    return fp32_path.with_name(fp32_path.name + OWSM_BF16_SUFFIX)


def verified_bf16(fp32_path, source_hash):
    bf16 = owsm_bf16_path(fp32_path)
    record = _read_marker(bf16.with_suffix(".json"))
    return bool(record and record.get("source") == source_hash
                and bf16.is_file() and bf16.stat().st_size > 0
                and record.get("sha256") == digest(bf16))


def convert_owsm_bf16(python, fp32_path):
    bf16 = owsm_bf16_path(fp32_path)
    part = bf16.with_name(bf16.name + ".part")
    marker = bf16.with_suffix(".json")
    staged = marker.with_suffix(".json.part")
    try:
        source = digest(fp32_path)
        run(python, "-I", "-c", _CONVERT_OWSM_SCRIPT, fp32_path, bf16)
        record = {"source": source, "sha256": digest(bf16)}
        staged.write_text(json.dumps(record), encoding="utf8")
        staged.replace(marker)
        if not verified_bf16(fp32_path, source):
            raise ValueError("OWSM bf16 校验失败")
        fp32_path.unlink()
        return True
    except Exception as exc:
        part.unlink(missing_ok=True)
        staged.unlink(missing_ok=True)
        if fp32_path.is_file():
            bf16.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
        emit(f"OWSM bf16 转换失败，保留原权重：{exc}")
        return False


def install_models(root, keys, convert_python=None):
    files = [entry for key in keys for entry in CATALOG[key]]
    total = sum(entry["size"] for entry in files)
    done = 0
    for item in files:
        path = root / item["path"]
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("模型路径越界")
        if is_owsm_fp32(item):
            bf16 = owsm_bf16_path(path)
            if verified_bf16(path, item["sha256"]):
                path.unlink(missing_ok=True)
                path.with_name(path.name + ".part").unlink(missing_ok=True)
                done += item["size"]
                emit(f"已存在轻量权重 {bf16.name}", done, total)
                continue
        emit(f"检查 {path.name}", done, total)
        download(item, path, lambda n, name=path.name, base=done: emit(name, base + n, total))
        done += item["size"]
        if is_owsm_fp32(item):
            # Only discard an untrusted copy once download() has verified the original.
            bf16.unlink(missing_ok=True)
            if convert_python and Path(convert_python).is_file():
                emit("压缩 OWSM 权重为 bf16（节省约 1.9 GiB 空间）", done, total)
                convert_owsm_bf16(Path(convert_python), path)


def run(*args):
    subprocess.run(list(map(str, args)), check=True, stdin=subprocess.DEVNULL,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _clear_cache(root):
    shutil.rmtree(root / "cache", ignore_errors=True)


def _write_marker(marker, data):
    staged = marker.with_name(marker.name + ".part")
    staged.write_text(json.dumps(data), encoding="utf8")
    staged.replace(marker)


def _read_marker(marker):
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def packages(profile, include_qwen=False):
    build = "cpu" if profile == "cpu" else "cu128"
    wheels = [
        f"https://download.pytorch.org/whl/{build}/{name}-{version}%2B{build}-cp313-cp313-win_amd64.whl"
        for name, version in (("torch", "2.8.0"), ("torchaudio", "2.8.0"))
    ]
    extra = (FULL if profile == "cuda" else []) + (QWEN if include_qwen else [])
    return wheels + MAIN + extra


def runtime_ready(root, profile, include_qwen=False):
    runtime = root / ("runtime-" + profile)
    required = [runtime / "main/Scripts/python.exe", runtime / "main/Scripts/ffmpeg.exe"]
    data = _read_marker(runtime / ".verified")
    if not data:
        return False
    return (data.get("script") == digest(Path(__file__))
            and (not include_qwen or bool(data.get("qwen")))
            and all(p.is_file() for p in required))


def ensure_managed_qwen(root):
    python = Path(sys.executable).resolve()
    uv = root / "uv.exe"
    if not python.is_relative_to(root.resolve()) or not uv.is_file():
        return
    try:
        run(python, "-I", "-c", "import qwen_asr")
        return
    except (OSError, subprocess.CalledProcessError):
        pass
    emit("按需安装 Qwen3 依赖（qwen-asr）")
    run(uv, "pip", "install", "--python", python, "--index-url", "https://pypi.org/simple", *QWEN)
    _clear_cache(root)
    run(python, "-I", "-c", "import qwen_asr")
    marker = python.parents[2] / ".verified"
    data = _read_marker(marker)
    if data is not None:
        _write_marker(marker, {**data, "qwen": True})


def install_runtime(root, profile, include_qwen=False):
    if profile not in {"cpu", "cuda"}:
        raise ValueError("未知环境")
    uv = root / "uv.exe"
    runtime = root / ("runtime-" + profile)
    marker = runtime / ".verified"
    prev = _read_marker(marker)
    saved_qwen = bool(prev and prev.get("qwen")) or include_qwen
    reuse = runtime_ready(root, profile, include_qwen=saved_qwen)
    folder = runtime / "main"
    python = folder / "Scripts/python.exe"
    if not python.is_file():
        emit("创建独立 Python 3.13 环境")
        run(uv, "venv", "--managed-python", "--python", "3.13", folder)
    if not reuse:
        emit("安装 PyTorch 和打轴依赖")
        run(uv, "pip", "install", "--python", python, "--index-url", "https://pypi.org/simple",
            *packages(profile, include_qwen=saved_qwen))
        _clear_cache(root)
    emit("验证依赖")
    verify = (
        "from torchaudio.functional import forced_align; "
        "import torch, transformers, librosa, pydantic_settings, soundfile, fugashi, imageio_ffmpeg"
    )
    if profile == "cuda":
        verify += (
            "; import audio_separator, PoPE_pytorch; "
            "from espnet2.bin.s2t_inference_ctc import Speech2TextGreedySearch"
        )
    if saved_qwen:
        verify += "; import qwen_asr"
    run(python, "-I", "-c", verify)
    emit("检查 FFmpeg")
    binary = next((runtime / "main/Lib/site-packages/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"))
    ffmpeg = runtime / "main/Scripts/ffmpeg.exe"
    if not ffmpeg.is_file() or digest(binary) != digest(ffmpeg):
        staged = ffmpeg.with_suffix(".part")
        staged.unlink(missing_ok=True)
        try:
            os.link(binary, staged)
        except OSError:
            shutil.copyfile(binary, staged)
        staged.replace(ffmpeg)
    run(ffmpeg, "-version")
    _write_marker(marker, {"script": digest(Path(__file__)), "qwen": saved_qwen})


def main(args):
    root = Path(args[0]).resolve()
    profile, *keys = args[1:]
    if not set(keys).issubset(CATALOG):
        raise ValueError("未知资源")
    include_qwen = "qwen" in keys
    reserve = {"models": 0, "cpu": 2, "cuda": 12}[profile]
    required = 0 if runtime_ready(root, profile, include_qwen=include_qwen) else reserve * 1024**3
    for key in keys:
        for item in CATALOG[key]:
            path = root / "models" / item["path"]
            if is_owsm_fp32(item):
                if verified_bf16(path, item["sha256"]):
                    continue
            if not path.is_file() or path.stat().st_size != item["size"]:
                part = path.with_name(path.name + ".part")
                required += max(0, item["size"] - (part.stat().st_size if part.is_file() else 0))
            if is_owsm_fp32(item):
                required += item["size"] // 2
    if shutil.disk_usage(root).free < required + 256 * BLOCK:
        raise RuntimeError(f"可用空间不足，请预留至少 {required / 1024**3 + 0.25:.1f} GiB")
    if profile != "models":
        install_runtime(root, profile, include_qwen=include_qwen)
        convert_python = root / f"runtime-{profile}" / "main/Scripts/python.exe"
    else:
        if include_qwen:
            ensure_managed_qwen(root)
        convert_python = Path(sys.executable)
    install_models(root / "models", keys, convert_python=convert_python)
    (root / "uv.whl").unlink(missing_ok=True)
    if profile != "models":
        _clear_cache(root)
    emit("所选资源已通过检查")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
