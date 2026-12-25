import hashlib
import io
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from allegro_lyric_sync import job_process, managed_setup
from allegro_lyric_sync.alignment.hf_cache import find_cached_file
from allegro_lyric_sync.memory import cuda_exhausted
from allegro_lyric_sync.pipeline import SyncCancelled


def asset(data=b"abcdef"):
    return dict(size=len(data), url="https://example.invalid/model", sha256=hashlib.sha256(data).hexdigest())


def response(data, status=200, span=""):
    stream = io.BytesIO(data)
    stream.status = status
    stream.headers = {"Content-Range": span}
    return stream


@pytest.mark.parametrize("resume", [True, False])
def test_resumable_download_accepts_range_or_full_restart(tmp_path, resume):
    target = tmp_path / "model"
    part = tmp_path / "model.part"
    part.write_bytes(b"abc")

    def fetch(request, timeout):
        assert request.get_header("Range") == "bytes=3-"
        return response(b"def", 206, "bytes 3-5/6") if resume else response(b"abcdef")

    managed_setup.download(asset(), target, Mock(), fetch)
    assert target.read_bytes() == b"abcdef" and not part.exists()
    never = Mock(side_effect=AssertionError)
    managed_setup.download(asset(), target, Mock(), never)
    never.assert_not_called()


def test_invalid_hash_or_range_preserves_existing_file(tmp_path):
    dest = tmp_path / "model"
    dest.write_bytes(b"old")
    with pytest.raises(ValueError, match="SHA-256"):
        managed_setup.download(asset(), dest, Mock(), Mock(return_value=response(b"123456")))
    assert dest.read_bytes() == b"old"
    with pytest.raises(ValueError, match="范围"):
        managed_setup.download(asset(), dest, Mock(), Mock(return_value=response(b"abc", 206, "bytes 3-5/6")))
    assert dest.read_bytes() == b"old"


def test_catalog_has_pinned_https_and_local_destinations():
    assert set(managed_setup.CATALOG) == {"omni", "owsm", "mms", "qwen", "pitch", "separator"}
    for files in managed_setup.CATALOG.values():
        assert files
        for item in files:
            path = Path(item["path"])
            assert not path.anchor and ".." not in path.parts
            assert re.fullmatch(r"[\da-f]{64}", item["sha256"]) and item["size"] > 0
            assert item["url"].startswith(("https://huggingface.co/", "https://raw.githubusercontent.com/"))
            assert re.search(r"/[\da-f]{40}/", item["url"])


def test_low_space_refuses_install_before_writing(tmp_path, monkeypatch):
    monkeypatch.setattr(managed_setup.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(RuntimeError, match="空间不足"):
        managed_setup.main([str(tmp_path), "cuda", "omni"])
    assert not list(tmp_path.iterdir())


def test_managed_hub_does_not_hide_other_models(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.delenv("TRANSFORMERS_CACHE", raising=False)
    monkeypatch.delenv("ALLEGRO_OWSM_HUB", raising=False)
    monkeypatch.setenv("ALLEGRO_OMNI_HUB", str(tmp_path / "managed"))
    for folder, repo in (("managed", "facebook/omniASR-CTC-300M"), ("hub", "espnet/owsm_ctc_v4_1B")):
        weight = tmp_path / folder / ("models--" + repo.replace("/", "--")) / "snapshots/revision/model"
        weight.parent.mkdir(parents=True)
        weight.touch()
        assert find_cached_file(repo, "model") == weight


@pytest.mark.parametrize("text", ["CUDA out of memory", "CUDA error: out of memory", "CUBLAS_STATUS_ALLOC_FAILED"])
def test_oom_retries_only_once_on_cpu(monkeypatch, text):
    monkeypatch.delenv("ALLEGRO_CPU_RETRY", raising=False)
    engine = Mock()
    engine.sync_file.side_effect = RuntimeError(text)
    retry = Mock(return_value=SimpleNamespace(routing={}))
    monkeypatch.setattr(job_process, "sync_file_isolated", retry)
    result = job_process.run_resilient(engine, media_path="song", lyric_texts=["歌"], min_depth="heavy")
    assert result.routing == dict(cuda_fallback="cpu_fast", requested_depth="heavy")
    assert retry.call_args.kwargs["_cpu_only"]
    assert retry.call_args.kwargs["min_depth"] == "fast"
    assert not retry.call_args.kwargs["with_melody"] and not retry.call_args.kwargs["qwen_rescue"]
    monkeypatch.setenv("ALLEGRO_CPU_RETRY", "1")
    with pytest.raises(RuntimeError):
        job_process.run_resilient(engine)
    retry.assert_called_once()


def test_oom_does_not_override_cancel_or_hide_other_errors(monkeypatch):
    assert not cuda_exhausted(MemoryError("CPU out of memory"))
    assert not cuda_exhausted(RuntimeError("CUDA driver unavailable"))
    retry = Mock()
    monkeypatch.setattr(job_process, "sync_file_isolated", retry)
    engine = Mock()
    engine.sync_file.side_effect = RuntimeError("CUDA out of memory")
    with pytest.raises(SyncCancelled):
        job_process.run_resilient(engine, cancel_check=lambda: True)
    engine.sync_file.side_effect = ValueError("missing song")
    with pytest.raises(ValueError, match="missing song"):
        job_process.run_resilient(engine)
    retry.assert_not_called()


def test_packages_drop_torchvision_merge_espnet_and_gate_qwen():
    cuda_base = managed_setup.packages("cuda", include_qwen=False)
    assert not any("torchvision" in p for p in cuda_base)
    assert "espnet==202609" in cuda_base
    assert "sentencepiece==0.2.1" in cuda_base
    assert "qwen-asr==0.0.6" not in cuda_base

    cuda_qwen = managed_setup.packages("cuda", include_qwen=True)
    assert "qwen-asr==0.0.6" in cuda_qwen

    cpu_base = managed_setup.packages("cpu", include_qwen=False)
    assert not any("torchvision" in p for p in cpu_base)
    assert "espnet==202609" not in cpu_base
    assert "qwen-asr==0.0.6" not in cpu_base


def test_runtime_ready_uses_json_marker_and_tracks_qwen(tmp_path):
    import json

    runtime = tmp_path / "runtime-cuda"
    (runtime / "main/Scripts").mkdir(parents=True)
    (runtime / "main/Scripts/python.exe").write_bytes(b"py")
    (runtime / "main/Scripts/ffmpeg.exe").write_bytes(b"ff")
    marker = runtime / ".verified"
    script_hash = managed_setup.digest(Path(managed_setup.__file__))

    # Old non-JSON marker format should trigger re-verify
    marker.write_text(script_hash, encoding="ascii")
    assert not managed_setup.runtime_ready(tmp_path, "cuda")

    marker.write_text(json.dumps({"script": script_hash, "qwen": False}), encoding="utf8")
    assert managed_setup.runtime_ready(tmp_path, "cuda", include_qwen=False)
    assert not managed_setup.runtime_ready(tmp_path, "cuda", include_qwen=True)

    marker.write_text(json.dumps({"script": script_hash, "qwen": True}), encoding="utf8")
    assert managed_setup.runtime_ready(tmp_path, "cuda", include_qwen=True)


def test_owsm_bf16_skips_fp32_download_and_space(tmp_path, monkeypatch):
    import json

    item = next(e for e in managed_setup.CATALOG["owsm"] if managed_setup.is_owsm_fp32(e))
    fp32 = tmp_path / "models" / item["path"]
    bf16 = managed_setup.owsm_bf16_path(fp32)
    bf16.parent.mkdir(parents=True)
    bf16.write_bytes(b"bf16")
    bf16.with_suffix(".json").write_text(json.dumps({
        "source": item["sha256"], "sha256": managed_setup.digest(bf16),
    }))
    fp32.write_bytes(b"stale")
    part = fp32.with_name(fp32.name + ".part")
    part.write_bytes(b"partial")

    download_mock = Mock()
    monkeypatch.setattr(managed_setup, "download", download_mock)
    managed_setup.install_models(tmp_path / "models", ["owsm"])
    assert not fp32.exists()
    assert not part.exists()
    called_paths = [call.args[1] for call in download_mock.call_args_list]
    assert fp32 not in called_paths
    assert len(called_paths) == len(managed_setup.CATALOG["owsm"]) - 1

    # Verify disk usage check counts 0 bytes for the already-present bf16 OWSM weight
    other_total = sum(
        e["size"] for e in managed_setup.CATALOG["owsm"] if not managed_setup.is_owsm_fp32(e)
    )
    monkeypatch.setattr(
        managed_setup.shutil,
        "disk_usage",
        lambda _: SimpleNamespace(free=other_total + 256 * managed_setup.BLOCK),
    )
    managed_setup.main([str(tmp_path), "models", "owsm"])


def test_convert_owsm_bf16_keeps_fp32_on_failure(tmp_path, monkeypatch):
    fp32 = tmp_path / managed_setup.OWSM_FP32_NAME
    fp32.write_bytes(b"fp32-data")
    bf16 = managed_setup.owsm_bf16_path(fp32)
    part = bf16.with_name(bf16.name + ".part")

    def fail_run(*args):
        part.write_bytes(b"broken")
        bf16.write_bytes(b"partial")
        bf16.with_suffix(".json").write_text("{}")
        raise RuntimeError("boom")

    monkeypatch.setattr(managed_setup, "run", fail_run)
    assert not managed_setup.convert_owsm_bf16(tmp_path / "python.exe", fp32)
    assert fp32.read_bytes() == b"fp32-data"
    assert not part.exists()
    assert not bf16.exists()
    assert not bf16.with_suffix(".json").exists()


def test_bad_bf16_preserves_original_if_conversion_fails(tmp_path, monkeypatch):
    fp32 = tmp_path / managed_setup.OWSM_FP32_NAME
    fp32.write_bytes(b"original")
    item = dict(asset(b"original"), path=fp32.name)
    monkeypatch.setitem(managed_setup.CATALOG, "owsm", [item])
    bf16 = managed_setup.owsm_bf16_path(fp32)
    bf16.write_bytes(b"bf16")
    monkeypatch.setattr(managed_setup, "run", Mock(side_effect=RuntimeError("failed")))
    managed_setup.install_models(tmp_path, ["owsm"], sys.executable)
    assert fp32.read_bytes() == b"original"
    assert not bf16.exists()


def test_real_conversion_detects_same_size_corruption(tmp_path):
    import torch

    fp32 = tmp_path / managed_setup.OWSM_FP32_NAME
    tensor = torch.arange(10, dtype=torch.float32)
    torch.save({"weight": tensor}, fp32)
    source = managed_setup.digest(fp32)
    assert managed_setup.convert_owsm_bf16(sys.executable, fp32)
    assert not fp32.exists()
    bf16 = managed_setup.owsm_bf16_path(fp32)
    assert torch.equal(torch.load(bf16, weights_only=True)["weight"], tensor.bfloat16())
    assert managed_setup.verified_bf16(fp32, source)
    assert not managed_setup.verified_bf16(fp32, "wrong-source")
    bf16.write_bytes(b"x" * bf16.stat().st_size)
    assert not managed_setup.verified_bf16(fp32, source)


def test_failed_model_install_preserves_worker(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime-cuda"
    worker = runtime / "worker/Scripts/python.exe"
    worker.parent.mkdir(parents=True)
    worker.write_bytes(b"old")
    scripts = runtime / "main/Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").touch()
    binaries = runtime / "main/Lib/site-packages/imageio_ffmpeg/binaries"
    binaries.mkdir(parents=True)
    (binaries / "ffmpeg.exe").touch()
    monkeypatch.setattr(managed_setup, "run", Mock())
    monkeypatch.setattr(managed_setup, "install_models", Mock(side_effect=OSError("offline")))
    monkeypatch.setattr(managed_setup.shutil, "disk_usage", lambda _: SimpleNamespace(free=2**40))
    with pytest.raises(OSError, match="offline"):
        managed_setup.main([str(tmp_path), "cuda", "owsm"])
    assert worker.read_bytes() == b"old"


def test_managed_qwen_replaces_verified_atomically(tmp_path, monkeypatch):
    import subprocess

    runtime = tmp_path / "runtime-cuda"
    python = runtime / "main/Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    (tmp_path / "uv.exe").touch()
    marker = runtime / ".verified"
    marker.write_text('{"script":"original","qwen":false}')
    monkeypatch.setattr(sys, "executable", str(python))
    run = Mock(side_effect=[subprocess.CalledProcessError(1, "import"), None, None])
    monkeypatch.setattr(managed_setup, "run", run)
    replace = Path.replace
    writes = []

    def record(src, dest):
        writes.append((src, dest, managed_setup._read_marker(dest)["qwen"]))
        return replace(src, dest)

    monkeypatch.setattr(Path, "replace", record)
    managed_setup.ensure_managed_qwen(tmp_path)
    assert writes == [(runtime / ".verified.part", marker, False)]
    assert managed_setup._read_marker(marker) == {"script": "original", "qwen": True}
