"""拖放路径解析：空格、多文件与错误类型都不能静默填错字段。"""
from __future__ import annotations

from pathlib import Path

import pytest

from allegro_lyric_sync.dragdrop import select_drop_path


def test_media_drop_accepts_first_supported_file(tmp_path: Path) -> None:
    wrong = tmp_path / "notes.txt"
    right = tmp_path / "song clip.mp4"
    wrong.write_text("x", encoding="utf-8")
    right.write_bytes(b"video")
    path, error = select_drop_path("media", (str(wrong), str(right)))
    assert path == right
    assert error == ""


@pytest.mark.parametrize(
    ("kind", "name"),
    [("lyrics", "lyrics.txt"), ("translation", "zh.csv"), ("translation", "zh.tsv")],
)
def test_text_drop_contracts(tmp_path: Path, kind: str, name: str) -> None:
    source = tmp_path / name
    source.write_text("text", encoding="utf-8")
    path, error = select_drop_path(kind, (str(source),))
    assert path == source
    assert error == ""


def test_output_drop_requires_directory(tmp_path: Path) -> None:
    file = tmp_path / "out.txt"
    file.write_text("x", encoding="utf-8")
    path, error = select_drop_path("outdir", (str(file),))
    assert path is None
    assert "文件夹" in error


def test_lyrics_drop_rejects_lrc(tmp_path: Path) -> None:
    lrc = tmp_path / "timed.lrc"
    lrc.write_text("[00:01.00]歌", encoding="utf-8")
    path, error = select_drop_path("lyrics", (str(lrc),))
    assert path is None
    assert ".txt" in error
