import hashlib
import io
import re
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
