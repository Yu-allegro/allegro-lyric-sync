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
