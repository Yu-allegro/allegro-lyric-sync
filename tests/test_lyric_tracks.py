"""独立日罗中英轨道：只覆盖输出，绝不影响日文对齐输入。"""
from __future__ import annotations

from allegro_lyric_sync.caption_out import build_blocks
from allegro_lyric_sync.lyric_tracks import read_track_lines, validate_track_lines


def _segments() -> list[dict]:
    return [
        {"text": "未来", "start": 0.0, "end": 1.0, "pron": {"romaji": "mirai"}},
        {"text": "へ", "start": 1.0, "end": 2.0, "pron": {"romaji": "e"}},
    ]


def test_manual_tracks_override_generated_or_empty_fields() -> None:
    blocks, warnings = build_blocks(
        _segments(),
        romaji_lines=["mi-rai", "e"],
        zh_lines=["向未来", "去"],
        en_lines=["To the future", "go"],
    )
    assert warnings == []
    assert [(b.ja, b.romaji, b.zh, b.en) for b in blocks] == [
        ("未来", "mi-rai", "向未来", "To the future"),
        ("へ", "e", "去", "go"),
    ]


def test_missing_manual_romaji_falls_back_to_generated_romaji() -> None:
    blocks, _warnings = build_blocks(_segments(), zh_lines=["向未来", "去"])
    assert [block.romaji for block in blocks] == ["mirai", "e"]
    assert [block.zh for block in blocks] == ["向未来", "去"]


def test_uploaded_track_count_must_match_japanese_lines() -> None:
    errors = validate_track_lines(["未来", "へ"], {"romaji": ["mirai"], "zh": None, "en": None})
    assert errors == ["手工罗马音 1 行，日文歌词 2 行；请逐行对应后再开始"]


def test_read_track_lines_ignores_blank_lines(tmp_path) -> None:
    path = tmp_path / "romaji.txt"
    path.write_text("mi-rai\n\n e \n", encoding="utf-8")
    assert read_track_lines(path) == ["mi-rai", "e"]
