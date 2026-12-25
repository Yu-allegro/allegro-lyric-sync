import sys
from types import SimpleNamespace

from allegro_lyric_sync import cli
from allegro_lyric_sync.caption_out import CaptionBlock, lrc_ts, to_ass, to_karaoke_ass, to_srt
from allegro_lyric_sync.timing_edit import shift_segments


def test_lrc_carries_centiseconds():
    assert lrc_ts(59.999) == "[01:00.00]"
    assert lrc_ts(3599.999) == "[60:00.00]"
    assert lrc_ts(59.994) == "[00:59.99]"


def test_subtitle_text_cannot_add_records():
    blocks = [CaptionBlock(1, 0, 1, ja="A\r\nDialogue: extra", zh="B\n\n9")]
    for render in (to_ass, to_karaoke_ass):
        lines = render(blocks, ["ja", "zh"]).splitlines()
        assert len([line for line in lines if line.startswith("Dialogue:")]) == 1
        assert "B  9" in lines[-1]
    assert to_srt(blocks, ["ja", "zh"]).splitlines()[2:4] == ["A Dialogue: extra", "B  9"]


def test_negative_shift_preserves_adjacency():
    segs = [dict(start=0.3, end=1), dict(start=1, end=2)]
    shifted = shift_segments(segs, -0.5)
    assert shifted == [dict(start=0, end=0.7), dict(start=0.7, end=1.7)]


def test_doctor_missing_rmvpe_only(monkeypatch, tmp_path, capsys):
    from allegro_lyric_sync.config import settings

    config = SimpleNamespace(
        alignment=SimpleNamespace(engine="auto", language="ja", owsm_python_path=sys.executable),
        audio=SimpleNamespace(separator_backend="test", temp_dir=tmp_path, separator_model_dir=tmp_path),
        melody=SimpleNamespace(rmvpe_model_path=tmp_path / "missing"),
    )
    monkeypatch.setattr(settings, "get_settings", lambda: config)
    engine = SimpleNamespace(is_available=lambda: True)
    factory = SimpleNamespace(get_engine=lambda *_: engine)
    monkeypatch.setitem(sys.modules, "allegro_lyric_sync.alignment.factory", SimpleNamespace(EngineFactory=factory))
    assert cli.cmd_doctor(None) == 0
    assert "[可选] RMVPE" in capsys.readouterr().out
    config.alignment.owsm_python_path = ""
    assert cli.cmd_doctor(None) == 1


def test_zero_confidence_count(tmp_path, monkeypatch, capsys):
    from allegro_lyric_sync import job_process

    media = tmp_path / "song.wav"
    media.touch()
    lyrics = tmp_path / "lyrics.txt"
    lyrics.write_text("a\nb\nc")
    outcome = SimpleNamespace(
        segments=[dict(text=t, start=i, end=i + 1, confidence=c)
                  for i, (t, c) in enumerate(zip("abc", [0.0, 1.0, None], strict=True))],
        depth="fast", engine="test", alignment_text="abc", quality_score=None, key=None, routing={},
    )
    monkeypatch.setattr(job_process, "run_resilient", lambda *a, **kw: outcome)
    args = cli.build_parser().parse_args(["run", str(media), str(lyrics), "--format", "srt"])
    assert cli.cmd_run(args) == 0
    assert "低置信行   1/2" in capsys.readouterr().out


def test_bom_inspect(tmp_path):
    src = tmp_path / "result.json"
    src.write_text('{"blocks":[{"start":0,"end":1,"ja":"a"}]}', encoding="utf-8-sig")
    args = cli.build_parser().parse_args(["inspect", str(src), "--format", "srt"])
    assert cli.cmd_inspect(args) == 0
    assert list(tmp_path.glob("*.srt"))


def test_bom_translation(tmp_path):
    from allegro_lyric_sync.caption_out import load_translations

    path = tmp_path / "translation.txt"
    path.write_text("a|b", encoding="utf-8-sig")
    assert load_translations(path)[0].ja == "a"


def test_telemetry_frame_lock(monkeypatch):
    import json
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from allegro_lyric_sync import telemetry

    calls = []
    barrier = threading.Barrier(4)

    def write(frame):
        calls.append(json.loads(frame.removeprefix("@@ALS@@"))["index"])
        time.sleep(0.005)

    def emit(index):
        barrier.wait()
        telemetry._emit(index=index)

    stream = SimpleNamespace(write=write, flush=lambda: calls.append("flush"))
    monkeypatch.setattr(telemetry, "sys", SimpleNamespace(stdout=stream))
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(emit, range(4)))
    assert calls[1::2] == ["flush"] * 4
    assert sorted(calls[::2]) == list(range(4))


def test_rmvpe_without_fcpe(tmp_path, monkeypatch):
    from allegro_lyric_sync.melody.extractor import MelodyExtractor

    weights = tmp_path / "rmvpe.pt"
    weights.touch()
    monkeypatch.setitem(sys.modules, "torchfcpe", None)
    assert MelodyExtractor(SimpleNamespace(f0_model="rmvpe", rmvpe_model_path=weights)).is_available()


def test_preview_reuses_locked_pcm_and_refreshes_age(tmp_path, monkeypatch):
    import os
    import wave
    from pathlib import Path

    from allegro_lyric_sync import audio_preview

    media = tmp_path / "video.mp4"
    media.touch()
    cached = audio_preview.preview_cache_wav_path(media, cache_dir=tmp_path)

    def competing_write(src, dest):
        assert dest == cached
        with wave.open(str(dest), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(bytes(3200))
        raise PermissionError

    monkeypatch.setattr(audio_preview, "_find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(audio_preview.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0))
    monkeypatch.setattr(Path, "replace", competing_write)
    assert audio_preview.prepare_preview_audio(media, tmp_path).wav_path == cached
    assert not list(tmp_path.glob("*.tmp.wav"))
    os.utime(cached, (100, 100))
    assert audio_preview.prepare_preview_audio(media, tmp_path).wav_path == cached
    assert cached.stat().st_mtime > 100


def test_extraction_reuses_locked_cache(tmp_path, monkeypatch):
    import os
    import subprocess
    from pathlib import Path

    from allegro_lyric_sync import pipeline

    media = tmp_path / "video.mp4"
    media.touch()

    def extract(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"new")
        return SimpleNamespace(communicate=lambda timeout: ("", ""), returncode=0, stderr=None)

    def competing_write(src, dest):
        dest.write_bytes(b"existing" * 10)
        raise PermissionError

    monkeypatch.setattr(pipeline, "_ffmpeg_executable", lambda: "ffmpeg")
    monkeypatch.setattr(subprocess, "Popen", extract)
    monkeypatch.setattr(os, "replace", competing_write)
    cached, cleanup = pipeline._ensure_readable_audio(media, tmp_path)
    assert cached.read_bytes() == b"existing" * 10
    assert cleanup is None and list(cached.parent.iterdir()) == [cached]


def test_capture_offline_saved_lyrics(tmp_path):
    from allegro_lyric_sync.project import LyricProject
    from allegro_lyric_sync.project_actions import ProjectActions

    def entry(value):
        return SimpleNamespace(get=lambda: value)

    app = ProjectActions()
    app.project = LyricProject()
    app.project.texts["ja"] = ["offline"]
    app.tracks = app.depth_combo = app.outdir = entry("")
    app.fmt_vars = app._depth_by_label = {}
    app.open_when_done = entry(False)
    for key in app.project.paths:
        setattr(app, key, entry(""))
    missing = tmp_path / "missing.txt"
    app.project.paths["lyrics"] = missing.as_posix().swapcase() if sys.platform == "win32" else str(missing)
    app.lyrics = entry(str(missing))
    assert app._capture_project().texts["ja"] == ["offline"]
    app.project.paths["lyrics"] = "unavailable/lyrics.txt"
    app.lyrics = entry(app.project.paths["lyrics"])
    assert app._capture_project().texts["ja"] == ["offline"]
