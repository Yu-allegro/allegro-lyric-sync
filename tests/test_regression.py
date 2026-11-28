"""回归测试 —— 守住「与原项目效果一致」这条线。

这些测试**不需要 GPU、不需要模型**：全部针对纯函数与输出格式。跑一遍几秒钟，
所以可以放心挂在每次改动后。

重点守的是容易被人无意删掉、而删掉会让精度静默变差的东西：

* ``extend_phrase_final_tails`` —— 句尾长音延展。少了它整首歌的行尾会短约 0.4 秒
  （实测：|手工轴对差| 从 0.060s 恶化到 0.438s，7 倍）。这个退化**不会报错**，
  只会让字幕看起来「都短一点」，所以必须有测试钉住。
* 四轨输出与译文解析 —— 错位比缺行更难发现，所以要钉住顺序语义。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from allegro_lyric_sync.alignment.phrase_tails import extend_phrase_final_tails
from allegro_lyric_sync.caption_out import (
    CaptionBlock,
    TranslationRow,
    build_blocks,
    load_translations,
    parse_tracks,
    srt_ts,
    to_lrc,
    to_srt,
)


# ---------------------------------------------------------------- 假对象
@dataclass
class FakeWord:
    word: str
    start: float
    end: float


@dataclass
class FakeLine:
    start_time: float
    end_time: float
    word_segments: list[FakeWord] = field(default_factory=list)


@dataclass
class FakeRegion:
    start: float
    end: float


@dataclass
class FakeVad:
    regions: list[FakeRegion]


# ---------------------------------------------------------------- 句尾延展
class TestExtendPhraseFinalTails:
    """钉住句尾延展的四个行为分支。"""

    def test_extends_to_region_end_when_tail_is_real(self):
        """正常的延音尾巴：延到 VAD 区间末尾。"""
        line = FakeLine(10.0, 12.0, [FakeWord("に", 11.6, 12.0)])
        vad = FakeVad([FakeRegion(10.0, 12.5)])
        # 下一行足够远 → 不被 butted 跳过，也不撞 -0.05 上限
        lines = [line, FakeLine(20.0, 21.0)]
        extend_phrase_final_tails(lines, vad, set())
        assert line.end_time == pytest.approx(12.5)
        # 最后一个字也要跟着延 —— 否则卡拉OK填充会在行尾提前停住
        assert line.word_segments[-1].end == pytest.approx(12.5)

    def test_does_not_touch_butted_line(self):
        """下一行紧接着（≤0.3s）的行不动 —— 那是连唱，不是句尾。"""
        line = FakeLine(10.0, 12.0)
        lines = [line, FakeLine(12.1, 13.0)]
        extend_phrase_final_tails(lines, FakeVad([FakeRegion(10.0, 12.6)]), set())
        assert line.end_time == pytest.approx(12.0)

    def test_does_not_touch_clamped_line(self):
        """已被判为异常并裁剪过的行不再延展 —— 否则等于把裁剪撤销。"""
        line = FakeLine(10.0, 12.0)
        lines = [line, FakeLine(20.0, 21.0)]
        extend_phrase_final_tails(lines, FakeVad([FakeRegion(10.0, 12.6)]), {0})
        assert line.end_time == pytest.approx(12.0)

    def test_does_not_touch_line_outside_any_region(self):
        """行尾不在任何发声中段内 → 没有尾巴可跟。"""
        line = FakeLine(10.0, 12.0)
        lines = [line, FakeLine(30.0, 31.0)]
        extend_phrase_final_tails(lines, FakeVad([FakeRegion(5.0, 9.0)]), set())
        assert line.end_time == pytest.approx(12.0)

    def test_cap_is_conservative_for_interlude(self):
        """尾部区间很长（疑似合并了间奏）时用保守上限 1.5s，而不是 2.5s。"""
        line = FakeLine(10.0, 12.0)
        # 区间尾巴 5 秒 → 不是真延音，是区间把间奏吞了
        lines = [line, FakeLine(40.0, 41.0)]
        extend_phrase_final_tails(lines, FakeVad([FakeRegion(10.0, 17.0)]), set())
        assert line.end_time == pytest.approx(13.5)  # 12.0 + 1.5

    def test_never_crosses_next_line_start(self):
        """绝不越过下一行开头 -0.05s —— 否则字幕重叠。"""
        line = FakeLine(10.0, 12.0)
        lines = [line, FakeLine(12.4, 13.0)]
        extend_phrase_final_tails(lines, FakeVad([FakeRegion(10.0, 20.0)]), set())
        assert line.end_time == pytest.approx(12.35)
        assert line.end_time < lines[1].start_time

    def test_last_line_of_song_can_extend(self):
        """整首最后一行没有下一行 → 不设 next_start 限制。"""
        line = FakeLine(10.0, 12.0)
        extend_phrase_final_tails([line], FakeVad([FakeRegion(10.0, 12.4)]), set())
        assert line.end_time == pytest.approx(12.4)


# ---------------------------------------------------------------- 轨道选择
class TestParseTracks:
    def test_default_is_four_tracks(self):
        assert parse_tracks(None) == ("ja", "romaji", "zh", "en")

    @pytest.mark.parametrize(
        "spec,expected",
        [
            ("日罗中英", ("ja", "romaji", "zh", "en")),
            ("日中", ("ja", "zh")),
            ("ja,romaji,zh", ("ja", "romaji", "zh")),
            ("罗中", ("romaji", "zh")),
            ("EN zh", ("en", "zh")),
        ],
    )
    def test_aliases_and_order(self, spec, expected):
        # 顺序由用户给的顺序决定，不是固定序 —— 「罗中」要出罗在前的两轨
        assert parse_tracks(spec) == expected

    def test_dedupes_preserving_first_position(self):
        assert parse_tracks("日ja日") == ("ja",)

    def test_rejects_unknown(self):
        with pytest.raises(ValueError, match="未知轨道"):
            parse_tracks("法")


# ---------------------------------------------------------------- 译文解析
class TestLoadTranslations:
    def test_pipe_format_three_columns(self, tmp_path):
        p = tmp_path / "tr.txt"
        p.write_text("原文|中文|English\n二行|中二|Eng2\n", encoding="utf-8")
        rows = load_translations(p)
        assert rows == [
            TranslationRow(ja="原文", zh="中文", en="English"),
            TranslationRow(ja="二行", zh="中二", en="Eng2"),
        ]

    def test_pipe_format_two_columns_leaves_en_empty(self, tmp_path):
        p = tmp_path / "tr.txt"
        p.write_text("原文|中文\n", encoding="utf-8")
        assert load_translations(p) == [TranslationRow(ja="原文", zh="中文", en="")]

    def test_csv_with_header(self, tmp_path):
        p = tmp_path / "tr.csv"
        p.write_text("ja,zh,en\n原文,中文,Eng\n", encoding="utf-8")
        assert load_translations(p) == [TranslationRow(ja="原文", zh="中文", en="Eng")]

    def test_csv_without_header(self, tmp_path):
        p = tmp_path / "tr.csv"
        p.write_text("原文,中文,Eng\n", encoding="utf-8")
        assert load_translations(p) == [TranslationRow(ja="原文", zh="中文", en="Eng")]

    def test_blank_lines_and_comments_skipped(self, tmp_path):
        p = tmp_path / "tr.txt"
        p.write_text("# 注释\n原文|中文\n\n二行|中二\n", encoding="utf-8")
        assert len(load_translations(p)) == 2


# ---------------------------------------------------------------- 组装与输出
def _seg(start, end, text, romaji, conf=None):
    seg = {"text": text, "start": start, "end": end, "pron": {"romaji": romaji}}
    if conf is not None:
        seg["confidence"] = conf
    return seg


class TestBuildBlocks:
    def test_maps_positionally_and_flags_mismatch(self):
        segs = [_seg(0.0, 1.0, "あ", "a"), _seg(1.0, 2.0, "い", "i")]
        trs = [TranslationRow(ja="あ", zh="啊", en="Ah"), TranslationRow(ja="い", zh="咦", en="Eh")]
        blocks, warns = build_blocks(segs, trs)
        assert [b.romaji for b in blocks] == ["a", "i"]
        assert [b.zh for b in blocks] == ["啊", "咦"]
        assert warns == []

    def test_warns_when_counts_differ(self):
        segs = [_seg(0.0, 1.0, "あ", "a")]
        trs = [TranslationRow(ja="あ", zh="啊"), TranslationRow(ja="い", zh="咦")]
        _, warns = build_blocks(segs, trs)
        assert any("数量不一致" in w for w in warns)

    def test_warns_when_source_line_differs(self):
        # 原文对不上通常意味着译文串位了 —— 必须报出来，不能静默
        segs = [_seg(0.0, 1.0, "あ", "a")]
        _, warns = build_blocks(segs, [TranslationRow(ja="ちがう", zh="错位")])
        assert any("不一致" in w for w in warns)


class TestOutputFormats:
    def _blocks(self):
        return [
            CaptionBlock(index=1, start=0.0, end=1.5, ja="あ", romaji="a", zh="啊", en="Ah"),
            CaptionBlock(index=2, start=61.25, end=63.0, ja="い", romaji="i", zh="咦", en="Eh"),
        ]

    def test_srt_block_shape(self):
        out = to_srt(self._blocks(), ("ja", "romaji", "zh", "en"))
        assert out.startswith("1\n00:00:00,000 --> 00:00:01,500\nあ\na\n啊\nAh\n")
        # 第二块验证 分钟/毫秒 进位
        assert "00:01:01,250 --> 00:01:03,000" in out

    def test_srt_respects_track_selection_and_order(self):
        out = to_srt(self._blocks(), ("zh", "ja"))
        first = out.split("\n\n")[0].split("\n")
        assert first[2:] == ["啊", "あ"]

    def test_srt_skips_block_with_no_selected_content(self):
        blocks = [CaptionBlock(index=1, start=0.0, end=1.0, ja="あ")]  # 选择中英 → 空块应整块消失
        assert to_srt(blocks, ("zh", "en")).strip() == ""

    def test_lrc_is_single_line_per_block(self):
        out = to_lrc(self._blocks(), ("ja", "zh"))
        lines = out.strip().split("\n")
        assert lines[0].startswith("[00:00.00]")
        assert lines[0] == "[00:00.00]あ / 啊"

    @pytest.mark.parametrize(
        "t,expected",
        [
            (0.0, "00:00:00,000"),
            (1.5, "00:00:01,500"),
            (61.25, "00:01:01,250"),
            (3661.001, "01:01:01,001"),
            (-5.0, "00:00:00,000"),  # 负值夹到 0，不产生负数时间戳
        ],
    )
    def test_srt_timestamp(self, t, expected):
        assert srt_ts(t) == expected
