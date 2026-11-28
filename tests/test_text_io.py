"""歌词编码必须在 CLI 与 GUI 两个入口保持一致。"""
from __future__ import annotations

from pathlib import Path

import pytest

from allegro_lyric_sync.text_io import read_lyrics


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp932", "gbk"])
def test_read_lyrics_supported_encodings(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / f"lyrics-{encoding}.txt"
    # 日文与中文都使用各自旧编码能表示的字符，避免测试数据本身超出字符集。
    text = "歌の声\n未来へ\n" if encoding == "cp932" else "歌词测试\n未来\n"
    path.write_bytes(text.encode(encoding))
    assert read_lyrics(path) == text.splitlines()


def test_read_lyrics_rejects_unknown_bytes(tmp_path: Path) -> None:
    path = tmp_path / "bad.txt"
    path.write_bytes(b"\x81\x81\x81\xff\xfe\xff")
    with pytest.raises(ValueError, match="编码无法识别"):
        read_lyrics(path)


def test_read_lyrics_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="歌词文件不存在"):
        read_lyrics(tmp_path / "missing.txt")
