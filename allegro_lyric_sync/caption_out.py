"""字幕输出 — 目标格式是「日 / 罗 / 中 / 英」四行块。

**为什么不直接用 ``output/formatters.py``**

那个模块来自原项目，产的是「原文 + 读音(括注) + 翻译」的 2~3 行块，且读音只挑一种脚本
（``SyncResult.pronunciation``，实际是韩文读音）。本项目的产出契约不同：

* 一行 = 4 行文本：日文原文 / 罗马音 / 中文 / 英文
* 罗马音与中文/英文可以从各自独立的人工文本轨道逐行覆盖；没有上传时才使用工具从原文
  推导的罗马音或旧 ``--translation`` 文件（本项目不做机器翻译，见 README）。

所以这里自己拼块，只复用原模块的时间戳格式化与转义规则，保证 SRT 能被剪映等工具正常吃。
"""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# 与 output/formatters.py 内同名函数逐字一致 —— SRT/ASS 的时间戳格式是硬契约，
# 不重新发明：SRT 用逗号毫秒，ASS 用厘秒且小时只有一位。
def srt_ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ass_ts(t: float) -> str:
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6_000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def lrc_ts(t: float) -> str:
    minutes, cs = divmod(round(max(0.0, t) * 100), 6000)
    return f"[{minutes:02d}:{cs // 100:02d}.{cs % 100:02d}]"


def _single_line(text: str) -> str:
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")


@dataclass
class CaptionBlock:
    """一个字幕块 — 四行各自可选，空行会被跳过。"""

    index: int
    start: float
    end: float
    ja: str = ""
    romaji: str = ""
    zh: str = ""
    en: str = ""

    def lines(self, want: Iterable[str]) -> list[str]:
        out: list[str] = []
        for key in want:
            val = {"ja": self.ja, "romaji": self.romaji, "zh": self.zh, "en": self.en}.get(key, "")
            if val:
                out.append(_single_line(val))
        return out


@dataclass
class TranslationRow:
    """人翻的一行 —— 按行号或按原文匹配都行。"""

    ja: str = ""
    zh: str = ""
    en: str = ""


# 表头识别用的列名词表（小写比较）。只有整行每一列都命中才认为是表头 —— 见 load_translations。
_HEADER_WORDS = frozenset(
    {"ja", "jp", "japanese", "原文", "日文", "zh", "cn", "chinese", "中文", "译文",
     "en", "english", "英文", "translation"}
)


def load_translations(path: Path | None) -> list[TranslationRow]:
    """译文文件 → 行列表。

    接受两种格式，都是「一行一条，按顺序对应」：

    * ``.csv``/``.tsv`` —— 列 ``ja,zh,en``（表头可选；顺序固定）
    * 其它（``.txt``）—— 用 ``|`` 分隔的 ``原文|中文|英文``；只有两段时按 ``原文|中文``
      处理（英文留空）

    特意不做模糊匹配：错配一行会让整首歌的译文串位，而那比缺一行难发现得多。
    原文列只用于**校验**（行数/文本对不上时报警），不用于对齐。
    """
    if path is None:
        return []
    if not path.is_file():
        raise FileNotFoundError(f"译文文件不存在: {path}")

    rows: list[TranslationRow] = []
    if path.suffix.lower() in (".csv", ".tsv"):
        delim = "\t" if path.suffix.lower() == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            for i, raw in enumerate(csv.reader(fh, delimiter=delim)):
                if not raw or all(not c.strip() for c in raw):
                    continue
                cells = [c.strip() for c in raw]
                # 表头只在「每一列都恰好是已知列名」时才跳过。
                #
                # 踩过的坑：最初的判据是「第一列 in (ja,原文,…)」，结果把一行**真实数据**
                # 当表头丢了 —— 日文原文恰好写成「原文」时，那一行译文就静默消失（测试
                # test_csv_without_header 抓到的）。要求整行都像表头，就不会误伤。
                if i == 0 and all(
                    c.lower() in _HEADER_WORDS for c in cells if c
                ):
                    continue
                rows.append(
                    TranslationRow(
                        ja=cells[0] if len(cells) > 0 else "",
                        zh=cells[1] if len(cells) > 1 else "",
                        en=cells[2] if len(cells) > 2 else "",
                    )
                )
        return rows

    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        rows.append(
            TranslationRow(
                ja=parts[0] if len(parts) > 0 else "",
                zh=parts[1] if len(parts) > 1 else "",
                en=parts[2] if len(parts) > 2 else "",
            )
        )
    return rows


def build_blocks(
    segments: list[dict[str, Any]],
    translations: list[TranslationRow] | None = None,
    *,
    romaji_lines: list[str] | None = None,
    zh_lines: list[str] | None = None,
    en_lines: list[str] | None = None,
) -> tuple[list[CaptionBlock], list[str]]:
    """对齐结果与人工轨道 → 字幕块。

    ``translations`` 保留为旧 CLI 的兼容入口。三条独立文本轨道优先级更高，并且由调用方
    在进入这里前保证行数与日文主歌词一致；本函数仍保留不一致警告，以守住程序化调用方。
    """
    warnings: list[str] = []
    tr = translations or []
    manual = {
        "手工罗马音": romaji_lines,
        "中文字幕": zh_lines,
        "英文字幕": en_lines,
    }
    if tr and len(tr) != len(segments):
        warnings.append(
            f"译文 {len(tr)} 行 vs 对齐 {len(segments)} 行 —— 数量不一致，"
            "多余的行被忽略，缺失的行留空（请检查译文文件是否有空行/表头）"
        )
    for label, lines in manual.items():
        if lines is not None and len(lines) != len(segments):
            warnings.append(
                f"{label} {len(lines)} 行 vs 对齐 {len(segments)} 行 —— "
                "多余的行被忽略，缺失的行留空"
            )

    blocks: list[CaptionBlock] = []
    for i, seg in enumerate(segments):
        pron = seg.get("pron") if isinstance(seg.get("pron"), dict) else {}
        romaji = (pron or {}).get("romaji") or ""
        row = tr[i] if i < len(tr) else TranslationRow()
        ja = (seg.get("text") or "").strip()
        if row.ja and ja and row.ja.strip() != ja:
            warnings.append(f"第 {i + 1} 行原文与译文文件不一致：{ja!r} vs {row.ja!r}")
        # 独立人工轨道优先：用户提供的实际演唱读音不能被自动罗马音覆盖。
        manual_romaji = romaji_lines[i].strip() if romaji_lines is not None and i < len(romaji_lines) else ""
        manual_zh = zh_lines[i].strip() if zh_lines is not None and i < len(zh_lines) else ""
        manual_en = en_lines[i].strip() if en_lines is not None and i < len(en_lines) else ""
        blocks.append(
            CaptionBlock(
                index=i + 1,
                start=float(seg["start"]),
                end=float(seg["end"]),
                ja=ja,
                romaji=manual_romaji or romaji,
                zh=manual_zh or row.zh,
                en=manual_en or row.en,
            )
        )
    return blocks, warnings


# ---------------------------------------------------------------- 各类输出
def to_srt(blocks: list[CaptionBlock], want: Iterable[str]) -> str:
    want = list(want)
    out: list[str] = []
    for b in blocks:
        body = b.lines(want)
        if not body:
            continue
        out.append(f"{b.index}\n{srt_ts(b.start)} --> {srt_ts(b.end)}\n" + "\n".join(body) + "\n")
    return "\n".join(out)


def _ass_escape(text: str) -> str:
    return _single_line(text).replace("{", "(").replace("}", ")")


def _extract_segments(outcome: Any) -> list[dict[str, Any]]:
    if outcome is None:
        return []
    if isinstance(outcome, list):
        return outcome
    if isinstance(outcome, dict):
        segs = outcome.get("segments")
        return segs if isinstance(segs, list) else []
    segs = getattr(outcome, "segments", None)
    return segs if isinstance(segs, list) else []


def _format_kf_spans(
    spans: list[dict[str, Any]],
    line_start: float,
    line_end: float,
) -> str:
    """Format word/syllable spans into ASS ``\\kf`` karaoke tags."""
    line_start_cs = int(round(max(0.0, line_start) * 100))
    line_end_cs = max(line_start_cs, int(round(max(0.0, line_end) * 100)))
    cursor_cs = line_start_cs
    parts: list[str] = []

    for span in spans:
        if not isinstance(span, dict):
            continue
        tok = str(span.get("word") if span.get("word") is not None else span.get("text") or "")
        if not tok:
            continue
        raw_s = float(span.get("start", line_start))
        raw_e = float(span.get("end", raw_s))
        s_cs = min(line_end_cs, max(cursor_cs, int(round(max(0.0, raw_s) * 100))))
        e_cs = min(line_end_cs, max(s_cs, int(round(max(0.0, raw_e) * 100))))
        if s_cs > cursor_cs:
            parts.append(f"{{\\kf{s_cs - cursor_cs}}}")
        parts.append(f"{{\\kf{e_cs - s_cs}}}{_ass_escape(tok)}")
        cursor_cs = e_cs

    return "".join(parts)


_CONTRACT = json.loads(Path(__file__).with_name("subtitle_contract.json").read_text(encoding="utf-8"))
_DEFAULT_FONT = _CONTRACT["font"]


def _ass_header(style: str, font: str) -> str:
    template = "\n".join(_CONTRACT["header"]) + "\n"
    return template.replace("{colors}", _CONTRACT["colors"][style]).replace("{font}", _single_line(font))


def to_ass(blocks: list[CaptionBlock], want: Iterable[str], font: str = _DEFAULT_FONT) -> str:
    """ASS — 全部塞进一个 Dialogue（行内 ``\\N``），这样剪映/播放器当成一个块处理。"""
    want = list(want)
    header = _ass_header("ass", font)
    lines = [header]
    for b in blocks:
        body = b.lines(want)
        if not body:
            continue
        text = "\\N".join(body).replace("{", "(").replace("}", ")")
        lines.append(f"Dialogue: 0,{ass_ts(b.start)},{ass_ts(b.end)},Default,,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


def _matching_romaji(seg: dict[str, Any], val: str) -> list[dict[str, Any]]:
    pron_segs = seg.get("pron_segs") if isinstance(seg.get("pron_segs"), dict) else {}
    r_spans = pron_segs.get("romaji") if isinstance(pron_segs.get("romaji"), list) else []
    joined = "".join(
        str(s.get("text") if s.get("text") is not None else s.get("word") or "")
        for s in r_spans
        if isinstance(s, dict)
    )
    same_romaji = bool(r_spans) and (
        re.sub(r"\s+", "", joined).lower() == re.sub(r"\s+", "", val).lower()
    )
    return r_spans if same_romaji else []


def to_karaoke_ass(
    blocks: list[CaptionBlock],
    want: Iterable[str],
    outcome: Any = None,
    font: str = _DEFAULT_FONT,
) -> str:
    """ASS 卡拉 OK 走字导出（``\\kf`` 扫色标签，可直接进 Aegisub 精调/预览）。"""
    want = list(want)
    segments = _extract_segments(outcome)
    header = _ass_header("kass", font)
    lines = [header]
    for i, b in enumerate(blocks):
        seg = segments[i] if i < len(segments) and isinstance(segments[i], dict) else {}
        line_dur_cs = max(1, int(round(max(0.0, b.end - b.start) * 100)))
        track_texts: list[str] = []
        for key in want:
            val = {"ja": b.ja, "romaji": b.romaji, "zh": b.zh, "en": b.en}.get(key, "")
            if not val:
                continue
            if key == "ja":
                words = seg.get("words") if isinstance(seg.get("words"), list) else []
                kf = _format_kf_spans(words, b.start, b.end) if words else ""
                track_texts.append(kf or f"{{\\kf{line_dur_cs}}}{_ass_escape(val)}")
            elif key == "romaji":
                r_spans = _matching_romaji(seg, val)
                if r_spans:
                    kf = _format_kf_spans(r_spans, b.start, b.end)
                    track_texts.append(kf or f"{{\\k0}}{_ass_escape(val)}")
                else:
                    track_texts.append(f"{{\\k0}}{_ass_escape(val)}")
            else:
                track_texts.append(f"{{\\k0}}{_ass_escape(val)}")
        if not track_texts:
            continue
        joined_tracks = "\\N".join(track_texts)
        lines.append(
            f"Dialogue: 0,{ass_ts(b.start)},{ass_ts(b.end)},Default,,0,0,0,,{joined_tracks}"
        )
    return "\n".join(lines) + "\n"


def to_lrc(blocks: list[CaptionBlock], want: Iterable[str]) -> str:
    want = list(want)
    out = []
    for b in blocks:
        body = b.lines(want)
        if not body:
            continue
        out.append(f"{lrc_ts(b.start)}{' / '.join(body)}")
    return "\n".join(out) + ("\n" if out else "")


def elrc_ts(t: float) -> str:
    return f"<{lrc_ts(t)[1:-1]}>"


def _format_elrc_spans(spans: list[dict[str, Any]], line_start: float, line_end: float) -> str:
    cursor = round(max(0.0, line_start) * 100)
    limit = max(cursor, round(line_end * 100))
    parts = []
    last_start = cursor
    for span in spans:
        if not isinstance(span, dict):
            continue
        token = _single_line(span.get("word") or span.get("text") or "")
        if not token:
            continue
        raw_start = float(span.get("start", line_start))
        raw_end = float(span.get("end", raw_start))
        start = min(limit, max(cursor, round(raw_start * 100)))
        end = min(limit, max(start, round(raw_end * 100)))
        # A contiguous start also closes the preceding token.
        if parts and start > cursor:
            parts.append(elrc_ts(cursor / 100))
        parts.extend((elrc_ts(start / 100), token))
        last_start, cursor = start, end
    if cursor > last_start:
        parts.append(elrc_ts(cursor / 100))
    return "".join(parts)


def to_enhanced_lrc(blocks: list[CaptionBlock], want: Iterable[str], outcome: Any = None) -> str:
    want = list(want)
    segments = _extract_segments(outcome)
    lines = []
    for i, b in enumerate(blocks):
        seg = segments[i] if i < len(segments) and isinstance(segments[i], dict) else {}
        prefix = lrc_ts(b.start)
        for key in want:
            val = {"ja": b.ja, "romaji": b.romaji, "zh": b.zh, "en": b.en}.get(key, "")
            if not val:
                continue
            timed = ""
            if key == "ja" and isinstance(seg.get("words"), list):
                timed = _format_elrc_spans(seg["words"], b.start, b.end)
            elif key == "romaji":
                timed = _format_elrc_spans(_matching_romaji(seg, val), b.start, b.end)
            lines.append(prefix + (timed or _single_line(val)))
    return "\n".join(lines) + ("\n" if lines else "")


def to_json(blocks: list[CaptionBlock], outcome: Any = None) -> str:
    """完整数据（含逐字/逐音节计时）—— 给后续工具或人工复核用。"""
    payload: dict[str, Any] = {
        "blocks": [
            {
                "index": b.index, "start": b.start, "end": b.end,
                "ja": b.ja, "romaji": b.romaji, "zh": b.zh, "en": b.en,
            }
            for b in blocks
        ]
    }
    if outcome is not None:
        payload["meta"] = {
            "depth": getattr(outcome, "depth", None),
            "engine": getattr(outcome, "engine", None),
            "alignment_text": getattr(outcome, "alignment_text", None),
            "quality_score": getattr(outcome, "quality_score", None),
            "key": getattr(outcome, "key", None),
            "routing": getattr(outcome, "routing", None),
        }
        # 세그먼트 원본도 그대로 싣는다 — words/pron_segs의 밀리초 타이밍이 여기 있다.
        payload["segments"] = getattr(outcome, "segments", [])
    return json.dumps(payload, ensure_ascii=False, indent=1)


_RENDERERS = {
    "srt": to_srt, "ass": to_ass, "kass": to_karaoke_ass,
    "lrc": to_lrc, "elrc": to_enhanced_lrc, "json": to_json,
}
FORMATS = {key: (_RENDERERS[key], ext) for key, ext in _CONTRACT["extensions"].items()}
DEFAULT_TRACKS = tuple(_CONTRACT["tracks"])
TRACK_ALIASES = _CONTRACT["aliases"]


def parse_tracks(spec: str | None) -> tuple[str, ...]:
    """``--tracks 日罗中`` / ``--tracks ja,romaji,zh`` → 有序脚本键元组。

    中文标识习惯连写（``日罗中英``），英文习惯用分隔符（``ja,romaji,zh``），两种都要吃，
    中英混写（``ja日``）也要认。做法是一次交替扫描：每步先试**多字符**标识，再试单字符 ——
    这样 ``ja`` 不会被拆成 ``j``+``a``，而 ``日ja日`` 能解成 日/ja/日。
    """
    if not spec:
        return DEFAULT_TRACKS

    multi = sorted((a for a in TRACK_ALIASES if len(a) > 1), key=len, reverse=True)
    single = [a for a in TRACK_ALIASES if len(a) == 1]
    pattern = re.compile(
        "|".join([re.escape(a) for a in multi] + [re.escape(a) for a in single]),
        re.IGNORECASE,
    )

    out: list[str] = []
    for chunk in re.split(r"[,\s，、|/]+", spec):
        if not chunk:
            continue
        pos = 0
        while pos < len(chunk):
            m = pattern.match(chunk, pos)
            if m is None:
                raise ValueError(
                    f"未知轨道: {chunk[max(0, pos):]!r}（可用: ja/romaji/zh/en 或 日/罗/中/英）"
                )
            key = TRACK_ALIASES[m.group(0).lower()]
            if key not in out:
                out.append(key)
            pos = m.end()
    if not out:
        raise ValueError("--tracks 不能为空")
    return tuple(out)
