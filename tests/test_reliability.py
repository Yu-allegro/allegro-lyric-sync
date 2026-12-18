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
