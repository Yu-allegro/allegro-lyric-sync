"""独立字幕轨道的读取与行数契约。

日文是唯一用于强制对齐的轨道；手工罗马音、中文和英文只在输出阶段按行覆盖，绝不参与
时间轴推断。因此它们的任何增减都不能改变对齐结果。为避免从某一行起整首串位，上传的
可选轨道必须与日文有效行数完全一致。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from allegro_lyric_sync.text_io import read_lyrics

TRACK_LABELS = {
    "romaji": "手工罗马音",
    "zh": "中文字幕",
    "en": "英文字幕",
}


def read_track_lines(path: Path | str) -> list[str]:
    """读取单轨纯文本；空行不构成字幕块，和日文主歌词保持相同规则。"""
    return [line.strip() for line in read_lyrics(path) if line.strip()]


def validate_track_lines(
    japanese_lines: Sequence[str],
    tracks: Mapping[str, Sequence[str] | None],
) -> list[str]:
    """返回上传轨道的行数错误；空的可选轨道不报错。"""
    expected = len(japanese_lines)
    errors: list[str] = []
    for key, lines in tracks.items():
        if lines is None:
            continue
        actual = len(lines)
        if actual != expected:
            label = TRACK_LABELS.get(key, key)
            errors.append(f"{label} {actual} 行，日文歌词 {expected} 行；请逐行对应后再开始")
    return errors
