import json
import threading

from allegro_lyric_sync import telemetry
from allegro_lyric_sync.runtime_probe import inspect_files


def test_inventory_rejects_empty_and_missing_weights(tmp_path):
    empty = tmp_path / "empty.pt"
    empty.touch()
    weight = tmp_path / "ok.pt"
    weight.write_bytes(b"data")
    assert inspect_files([empty, weight, tmp_path / "gone", None]) == (
        4, ["empty.pt", "gone", "未定位文件"],
    )


def test_stage_protocol(capsys):
    telemetry.stage("anchor", 45, "定位歌词")
    line = capsys.readouterr().out.strip()
    assert line.startswith("@@ALS@@")
    assert json.loads(line.removeprefix("@@ALS@@")) == {
        "event": "stage", "key": "anchor", "percent": 45, "label": "定位歌词",
    }


def test_no_nvml_is_nonfatal(monkeypatch, capsys):
    monkeypatch.delenv("SystemRoot", raising=False)
    telemetry._monitor(threading.Event())
    assert capsys.readouterr().out == ""


def test_owsm_find_snapshot_and_weight_accept_bf16_only(tmp_path, monkeypatch):
    from allegro_lyric_sync.alignment import owsm_engine as owsm

    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.delenv("TRANSFORMERS_CACHE", raising=False)
    monkeypatch.delenv("ALLEGRO_OWSM_HUB", raising=False)
    snapshot = tmp_path / "hub/models--espnet--owsm_ctc_v4_1B/snapshots/rev1"
    exp = snapshot / "exp" / owsm.EXP_DIR_NAME
    exp.mkdir(parents=True)
    bf16 = exp / owsm.BF16_MODEL_FILE_NAME
    bf16.write_bytes(b"bf16")

    assert owsm._find_snapshot() == snapshot
    assert owsm._resolve_weight_file(snapshot) == bf16


def test_probe_local_inventory(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from allegro_lyric_sync import pipeline, runtime_probe
    from allegro_lyric_sync.alignment import hf_cache, owsm_engine
    from allegro_lyric_sync.config import settings

    config = SimpleNamespace(
        audio=SimpleNamespace(separator_model_dir=tmp_path),
        alignment=SimpleNamespace(owsm_python_path=tmp_path / "missing.exe"),
        melody=SimpleNamespace(rmvpe_model_path=tmp_path / "pitch.pt"),
    )
    binary = tmp_path / "ffmpeg.exe"
    binary.write_bytes(b"test")
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.setenv("ALLEGRO_QWEN_ALIGNER_DIR", str(tmp_path))
    monkeypatch.setattr(runtime_probe, "load_env", lambda: None)
    deps = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False), forced_align=True)
    monkeypatch.setattr(runtime_probe, "importlib", SimpleNamespace(import_module=lambda name: deps))
    monkeypatch.setattr(settings, "get_settings", lambda: config)
    monkeypatch.setattr(pipeline, "_ffmpeg_executable", lambda: str(binary))
    monkeypatch.setattr(pipeline, "_mms_directory", lambda: None)
    monkeypatch.setattr(owsm_engine, "_find_snapshot", lambda: None)
    monkeypatch.setattr(hf_cache, "find_cached_file", lambda model, name: tmp_path / name)
    from allegro_lyric_sync.alignment import omniasr_engine as omni

    for name in (omni.CHECKPOINT_NAME, omni.TOKENIZER_NAME):
        (tmp_path / name).write_bytes(b"test")
    result = runtime_probe.probe()
    rows = {row["key"]: row for row in result["rows"]}
    assert result["fast"] and not result["heavy"]
    assert rows["omni"]["bytes"] == 8
    assert not rows["qwen"]["ok"] and rows["qwen"]["path"] == str(tmp_path)
    assert not rows["worker"]["ok"] and not rows["pitch"]["ok"]
