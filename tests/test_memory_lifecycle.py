"""Regression coverage for memory ownership, routing and the GUI process boundary."""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from allegro_lyric_sync import job_process
from allegro_lyric_sync.pipeline import LyricSyncPipeline, SyncCancelled, SyncOutcome


def test_gui_import_does_not_load_ml_runtime():
    completed = subprocess.run(
        [sys.executable, '-c',
         'import sys; import allegro_lyric_sync.gui; import allegro_lyric_sync.job_process; '
         'assert "torch" not in sys.modules; assert "numpy" not in sys.modules'],
        capture_output=True, text=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.fixture
def child_script(monkeypatch):
    """Exercise real process/log/file transport with an inexpensive child."""
    original = subprocess.Popen
    children = []
    directories = []

    def install(source):
        def launch(command, **kwargs):
            if 'allegro_lyric_sync.job_process' not in command:
                return original(command, **kwargs)
            directories.append(Path(command[-1]))
            proc = original([sys.executable, '-u', '-c', source, command[-1]], **kwargs)
            children.append(proc)
            return proc

        monkeypatch.setattr(job_process.subprocess, 'Popen', launch)

    yield install
    assert all(p.poll() is not None for p in children)
    assert all(not p.exists() for p in directories)


def test_isolated_success_preserves_result_and_logs(child_script, caplog):
    expected = SyncOutcome(
        segments=[dict(text='歌', start=1.2, end=2.5)], depth='heavy',
        engine='owsm', alignment_text='heavy-2pass', routing={'route': 'heavy'},
    )
    result = json.dumps(dict(status='ok', outcome=asdict(expected)), ensure_ascii=False)
    child_script(
        'import pathlib, sys, json\n'
        'work = pathlib.Path(sys.argv[1])\n'
        'request = json.loads((work/"request.json").read_text(encoding="utf-8"))\n'
        'assert request["lyric_texts"] == ["歌"]\n'
        'assert request["min_depth"] == "heavy"\n'
        'assert request["mms_enabled"] is False\n'
        'print("WARNING 测试日志", flush=True)\n'
        f'(work/"response.json").write_text({result!r}, encoding="utf-8")\n'
    )
    with caplog.at_level(logging.INFO):
        actual = job_process.sync_file_isolated('song.mp4', ['歌'], min_depth='heavy', mms_enabled=False)
    assert actual == expected
    assert any(r.levelno == logging.WARNING and r.message == '测试日志' for r in caplog.records)


@pytest.mark.parametrize('response, message', [
    ({'status': 'error', 'error': '模型加载失败'}, '模型加载失败'),
    (None, '异常退出'),
])
def test_isolated_failure_is_reported(child_script, response, message):
    source = 'import pathlib, sys\nwork=pathlib.Path(sys.argv[1])\n'
    if response is not None:
        source += f'(work/"response.json").write_text({json.dumps(response)!r}, encoding="utf-8")\n'
    child_script(source + 'sys.exit(1)\n')
    with pytest.raises(RuntimeError, match=message):
        job_process.sync_file_isolated('song.mp4', ['歌'])


def test_isolated_cancel_waits_for_worker_cleanup(child_script):
    child_script(
        'import pathlib, sys, time\n'
        'work=pathlib.Path(sys.argv[1])\n'
        'deadline=time.monotonic()+10\n'
        'while not (work/"cancel").exists() and time.monotonic()<deadline:\n'
        '    time.sleep(0.02)\n'
        'assert (work/"cancel").exists()\n'
        '(work/"response.json").write_text(\'{"status":"cancelled"}\')\n'
    )
    started = time.monotonic()
    with pytest.raises(SyncCancelled):
        job_process.sync_file_isolated('song.mp4', ['歌'], cancel_check=lambda: time.monotonic()-started > 0.3)


def test_isolated_force_cancel_kills_stuck_worker(child_script):
    child_script(
        'import time\n'
        'time.sleep(30)\n'
    )
    started = time.monotonic()
    with pytest.raises(SyncCancelled, match='强制'):
        job_process.sync_file_isolated(
            'song.mp4',
            ['歌'],
            force_cancel_check=lambda: time.monotonic() - started > 0.2,
        )
    assert time.monotonic() - started < 5.0


def test_pre_cancel_does_not_start_process(monkeypatch):
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **k: pytest.fail('unexpected process'))
    with pytest.raises(SyncCancelled):
        job_process.sync_file_isolated('song.mp4', ['歌'], cancel_check=lambda: True)


@pytest.mark.parametrize('depth, confidence, preview, deep', [
    ('heavy', 0.9, False, True),
    ('medium', 0.9, False, True),
    ('fast', 1e-8, True, False),
    (None, 0.9, True, False),
    (None, 1e-8, True, True),
])
def test_routing_releases_preview_before_separation(monkeypatch, depth, confidence, preview, deep):
    events = []
    settings = SimpleNamespace(alignment=SimpleNamespace(language='ja'), audio=object())
    pipeline = LyricSyncPipeline(settings)

    class Engine:
        def is_available(self):
            return True

        def align(self, *args, **kwargs):
            events.append('preview')
            return [SimpleNamespace(confidence=confidence)]

        def release_model(self):
            events.append('unload')

    def separate(*args, **kwargs):
        if preview:
            assert 'unload' in events
        events.append('separate')
        return SimpleNamespace(vocals=object())

    def deep_stage(*args, **kwargs):
        events.append('deep')
        return dict(results=[], activity=None, pron_data={}, engine=object())

    monkeypatch.setattr('allegro_lyric_sync.alignment.factory.EngineFactory.get_engine', lambda *a: Engine())
    monkeypatch.setattr('allegro_lyric_sync.audio.separator.get_shared_separator',
                        lambda *a: SimpleNamespace(separate=separate))
    monkeypatch.setattr('allegro_lyric_sync.memory.release_models', lambda: events.append('release'))
    monkeypatch.setattr(pipeline, '_run_deep_stage', deep_stage)
    monkeypatch.setattr(pipeline, '_finish', lambda *a, **k: 'ok')
    assert pipeline.sync_audio(object(), [], min_depth=depth, with_melody=False) == 'ok'
    assert ('preview' in events) == preview
    assert ('deep' in events) == deep
    assert events[-1] == 'release'


@pytest.mark.parametrize('error', [RuntimeError('failed'), SyncCancelled('cancelled')])
def test_pipeline_cleans_up_on_failure(monkeypatch, error):
    events = []
    pipeline = LyricSyncPipeline(object())

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(pipeline, '_sync_audio', fail)
    monkeypatch.setattr('allegro_lyric_sync.memory.release_models', lambda: events.append('release'))
    with pytest.raises(type(error)):
        pipeline.sync_audio(object(), [])
    assert events == ['release']


def test_cache_release_unloads_still_referenced_engine(monkeypatch):
    from allegro_lyric_sync.alignment import omniasr_engine as omni

    engine = omni.OmniASREngine()
    engine._model = object()
    engine._processor = object()
    monkeypatch.setattr(omni, '_shared_omniasr_engines', {(): engine})
    omni.clear_shared_omniasr_engine()
    assert engine._model is None and engine._processor is None
    assert not omni._shared_omniasr_engines


@pytest.mark.parametrize('legacy', [False, True])
@pytest.mark.parametrize('bf16', [False, True])
def test_owsm_mapped_weights_match_original_cast(tmp_path, legacy, bf16):
    import torch

    from allegro_lyric_sync.alignment._owsm_worker import _load_weights

    original = torch.nn.Linear(8, 4)
    if bf16:
        original.bfloat16()
    checkpoint = tmp_path/'weights.pth'
    torch.save(original.state_dict(), checkpoint, _use_new_zipfile_serialization=not legacy)
    loaded = torch.nn.Linear(8, 4).bfloat16()
    _load_weights(loaded, checkpoint)
    for name, tensor in original.state_dict().items():
        assert torch.equal(loaded.state_dict()[name], tensor.bfloat16())


@pytest.mark.parametrize('unavailable', [False, True])
def test_separator_worker_preserves_failure_type(tmp_path, monkeypatch, unavailable):
    from allegro_lyric_sync.audio import _separator_worker
    from allegro_lyric_sync.audio import polarformer_separator as pf

    request = tmp_path/'request.json'
    response = tmp_path/'response.json'
    request.write_text(json.dumps(dict(input_path='input.wav', work_dir='out', models_dir='models')))
    error = pf.PolarFormerUnavailableError('missing model') if unavailable else RuntimeError('failed')

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(pf, 'separate', fail)
    assert _separator_worker.run(request, response) == 1
    result = json.loads(response.read_text(encoding='utf-8'))
    assert result['unavailable'] == unavailable
    assert result['error'] == str(error)


def test_emergency_cleanup_stops_nested_worker(tmp_path):
    psutil = pytest.importorskip('psutil')
    pid_file = tmp_path/'child.pid'
    code = (
        'import subprocess, sys, pathlib, time\n'
        'child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], '
        'creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))\n'
        f'pathlib.Path({str(pid_file)!r}).write_text(str(child.pid))\n'
        'time.sleep(30)\n'
    )
    import os

    proc = subprocess.Popen(
        [sys.executable, '-c', code], start_new_session=os.name != 'nt',
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    try:
        deadline = time.monotonic()+10
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pid_file.exists()
        child = psutil.Process(int(pid_file.read_text()))
        job_process._stop_process_tree(proc)
        assert proc.poll() is not None
        child.wait(timeout=5)
    finally:
        job_process._stop_process_tree(proc)
