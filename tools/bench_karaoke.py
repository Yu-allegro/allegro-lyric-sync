"""Real-song A/B benchmark for karaoke timing: baseline vs. spectral_snap."""
from __future__ import annotations

import argparse
import copy
import statistics
import sys
from pathlib import Path
from typing import Any

from allegro_lyric_sync.env import load_env

load_env()

from allegro_lyric_sync.audio.loader import AudioLoader  # noqa: E402
from allegro_lyric_sync.audio.spectral_snap import snap_segments_to_spectrum  # noqa: E402
from allegro_lyric_sync.caption_out import build_blocks, to_json, to_karaoke_ass  # noqa: E402
from allegro_lyric_sync.pipeline import (  # noqa: E402
    LyricSyncPipeline,
    SyncOutcome,
    _ensure_readable_audio,
)
from allegro_lyric_sync.text_io import read_lyrics  # noqa: E402


def _timing_metrics(segments: list[dict[str, Any]]) -> dict[str, Any]:
    durations_ms: list[float] = []
    gaps_over_150ms = 0
    total_tokens = 0
    for seg in segments:
        words = seg.get("words") or []
        prev_end: float | None = None
        for w in words:
            text = str(w.get("word") or "")
            s = float(w.get("start", 0.0))
            e = float(w.get("end", s))
            if text.strip() and e > s:
                durations_ms.append((e - s) * 1000.0)
                total_tokens += 1
            if prev_end is not None and (s - prev_end) > 0.15:
                gaps_over_150ms += 1
            prev_end = e
    return {
        "tokens": total_tokens,
        "median_ms": round(statistics.median(durations_ms), 1) if durations_ms else 0.0,
        "gaps_gt_150ms": gaps_over_150ms,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="对比同一首歌曲在「关闭 vs 开启」字级声谱吸附下的 K-ASS 走字指标"
    )
    parser.add_argument("media", help="音频或视频文件")
    parser.add_argument("lyrics", help="日文歌词 .txt")
    parser.add_argument("-o", "--output", help="输出目录（默认 ./tmp/bench_karaoke）")
    parser.add_argument("--depth", choices=("fast", "medium", "heavy"), default="heavy")
    args = parser.parse_args(argv)

    media = Path(args.media).expanduser()
    lyrics_path = Path(args.lyrics).expanduser()
    out_dir = Path(args.output).expanduser() if args.output else Path("tmp") / "bench_karaoke"
    out_dir.mkdir(parents=True, exist_ok=True)

    texts = read_lyrics(lyrics_path)
    pipeline = LyricSyncPipeline()

    captured_vocals: list[Any] = []
    orig_finish = pipeline._finish

    def _capturing_finish(*f_args: Any, **f_kwargs: Any) -> SyncOutcome:
        if f_kwargs.get("vocals") is not None and not captured_vocals:
            captured_vocals.append(f_kwargs["vocals"])
        return orig_finish(*f_args, **f_kwargs)

    pipeline._finish = _capturing_finish  # type: ignore[method-assign]
    baseline = pipeline.sync_file(
        media,
        texts,
        language="ja",
        min_depth=args.depth,
        with_melody=False,
        spectral_snap=False,
    )

    snap_audio: Any = captured_vocals[0] if captured_vocals else None
    if snap_audio is None:
        readable, cleanup = _ensure_readable_audio(media, Path(pipeline.settings.audio.temp_dir))
        try:
            snap_audio = AudioLoader().load(readable)
        finally:
            if cleanup is not None:
                cleanup.unlink(missing_ok=True)

    snapped_segments = copy.deepcopy(baseline.segments)
    snap_stats = snap_segments_to_spectrum(snapped_segments, snap_audio)
    snapped_outcome = SyncOutcome(
        segments=snapped_segments,
        depth=baseline.depth,
        engine=baseline.engine,
        alignment_text=baseline.alignment_text,
        quality_score=baseline.quality_score,
        key=baseline.key,
        tempo=baseline.tempo,
        vad_regions=baseline.vad_regions,
        routing={**baseline.routing, "spectral_snap": vars(snap_stats)},
    )

    stem = media.stem
    base_blocks, _ = build_blocks(baseline.segments)
    snap_blocks, _ = build_blocks(snapped_outcome.segments)

    (out_dir / f"{stem}.baseline.karaoke.ass").write_text(
        to_karaoke_ass(base_blocks, ("ja", "romaji"), baseline), encoding="utf-8"
    )
    (out_dir / f"{stem}.baseline.json").write_text(
        to_json(base_blocks, baseline), encoding="utf-8"
    )
    (out_dir / f"{stem}.snapped.karaoke.ass").write_text(
        to_karaoke_ass(snap_blocks, ("ja", "romaji"), snapped_outcome), encoding="utf-8"
    )
    (out_dir / f"{stem}.snapped.json").write_text(
        to_json(snap_blocks, snapped_outcome), encoding="utf-8"
    )

    m_base = _timing_metrics(baseline.segments)
    m_snap = _timing_metrics(snapped_outcome.segments)
    qwen_info = baseline.routing.get("qwen_rescue") or {}

    print(f"曲目        : {media.name}  ({len(texts)} 行, depth={baseline.depth})")
    print(f"2-pass 投影 : {baseline.routing.get('word_projection_lines', 0)}/{len(baseline.segments)} 行")
    print(
        f"Qwen3 兜底  : {qwen_info.get('rescued_lines', 0)}/{qwen_info.get('candidate_lines', 0)} 行"
    )
    print(f"基线走字    : 词块 {m_base['tokens']} 个 | 时长中位 {m_base['median_ms']} ms | >150ms 空洞 {m_base['gaps_gt_150ms']} 处")
    print(
        f"声谱吸附后  : 微调 {snap_stats.snapped_boundaries}/{snap_stats.total_boundaries} 边界 | "
        f"均移 {snap_stats.mean_shift_ms} ms (最大 {snap_stats.max_shift_ms} ms) | >150ms 空洞 {m_snap['gaps_gt_150ms']} 处"
    )
    print(f"产物目录    : {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
