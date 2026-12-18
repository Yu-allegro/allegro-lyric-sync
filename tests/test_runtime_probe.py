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
