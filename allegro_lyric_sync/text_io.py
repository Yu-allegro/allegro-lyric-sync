"""面向用户的文本文件读取。

歌词来源常混有 UTF-8、日文 Windows 的 CP932 与中文 Windows 的 GBK。CLI 和 GUI 必须
走同一份实现，否则会出现“命令行能读、图形界面却报编码错”的隐性分叉。
"""
from __future__ import annotations

import unicodedata
from pathlib import Path

LYRIC_ENCODINGS = ("utf-8-sig", "utf-8", "cp932", "gbk")


def _legacy_text_quality(text: str) -> float:
    """给 CP932 / GBK 的可逆候选打一个保守质量分。

    两套旧编码存在重叠：一段 GBK 中文可能被 CP932 **成功**解码，却变成大量半角片假名
    （例如“歌词测试”→“ｸ雍ﾊｲ簗ﾔ”）。所以“第一个不抛异常的编码”不是可靠判据。
    日文歌词中的平/片假名是强正向证据；密集半角片假名、控制/私用字符是乱码证据。
    CJK 汉字保持中性，避免把只有汉字的一行武断判成某一种语言。
    """
    score = 0.0
    for char in text:
        code = ord(char)
        category = unicodedata.category(char)
        if char in "\r\n\t":
            continue
        if category.startswith("C"):
            score -= 12.0
        elif 0x3040 <= code <= 0x30FF:  # 正常平假名 / 全角片假名
            score += 2.0
        elif 0xFF61 <= code <= 0xFF9F:  # 半角片假名：中文误解码的高频形态
            score -= 2.5
        elif 0xE000 <= code <= 0xF8FF:  # 私用区
            score -= 5.0
        elif char.isprintable():
            score += 0.05
    return score


def read_lyrics(path: Path | str) -> list[str]:
    """读取歌词文件并返回原始行；空行过滤留给调用方按场景决定。"""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"歌词文件不存在: {source}")
    raw = source.read_bytes()

    # UTF-8 没有 CP932/GBK 的歧义，优先明确识别。
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            text = raw.decode(encoding)
            return [line.rstrip("\r\n") for line in text.splitlines()]
        except UnicodeDecodeError:
            continue

    candidates: list[tuple[float, int, str]] = []
    for priority, encoding in enumerate(("cp932", "gbk")):
        try:
            decoded = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        candidates.append((_legacy_text_quality(decoded), -priority, decoded))
    if candidates:
        _score, _priority, text = max(candidates, key=lambda item: (item[0], item[1]))
        return [line.rstrip("\r\n") for line in text.splitlines()]

    tried = " / ".join(LYRIC_ENCODINGS)
    raise ValueError(f"歌词文件编码无法识别: {source}（试过 {tried}）")
