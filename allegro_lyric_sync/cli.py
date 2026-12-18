"""allegro-lyric-sync CLI — 输入 mp4 + 日文歌词，输出打好轴的中日双语字幕。

用法示例：

    allegro-lyric-sync run "D:\\歌曲\\正解.mp4" 歌词.txt --translation 译文.txt -o out/

    # 强制走完整深栈（分人声 + OWSM 锚点 + 2 遍细化），慢但最准
    allegro-lyric-sync run song.mp4 lyrics.txt --depth heavy --translation tr.txt

    # 只输出日文和罗马音（还没有译文时先看轴）
    allegro-lyric-sync run song.mp4 lyrics.txt --tracks 日罗

    # 探测：这个视频有没有可用歌词 / 能不能连上模型
    allegro-lyric-sync doctor
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# ── .env 必须在任何 settings 读取之前加载 ──────────────────────────────────
# 具体原因（嵌套 settings 不读 .env）写在 allegro_lyric_sync/env.py 的模块 docstring 里。
from allegro_lyric_sync.env import load_env  # noqa: E402

load_env()

from allegro_lyric_sync import __version__  # noqa: E402
from allegro_lyric_sync.caption_out import (  # noqa: E402
    FORMATS,
    build_blocks,
    load_translations,
    parse_tracks,
)
from allegro_lyric_sync.lyric_tracks import (  # noqa: E402
    TRACK_LABELS,
    read_track_lines,
    validate_track_lines,
)
from allegro_lyric_sync.text_io import read_lyrics  # noqa: E402

log = logging.getLogger("allegro_lyric_sync")


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # 第三方库的 INFO 太吵，压到 WARNING —— 除非用户要 verbose
    if not verbose:
        for noisy in ("httpx", "urllib3", "numba", "matplotlib", "PIL", "pytorch_lightning"):
            logging.getLogger(noisy).setLevel(logging.WARNING)


# 兼容既有内部调用与可能引用这个名字的脚本；实现统一收口到 text_io。
_read_lyrics = read_lyrics


# ---------------------------------------------------------------- 子命令
def cmd_doctor(args: argparse.Namespace) -> int:
    """环境自检 —— 模型在不在、能不能连上，全在这打印出来。"""
    print(f"allegro-lyric-sync {__version__}\n")
    ok = True

    from allegro_lyric_sync.config.settings import get_settings

    s = get_settings()

    def check(label: str, condition: bool, detail: str = "", *, optional: bool = False) -> None:
        nonlocal ok
        mark = "OK  " if condition else ("可选" if optional else "缺失")
        if not condition and not optional:
            ok = False
        print(f"  [{mark}] {label}{('  — ' + detail) if detail else ''}")

    print("配置:")
    print(f"      engine            = {s.alignment.engine}")
    print(f"      language          = {s.alignment.language}")
    print(f"      separator_backend = {s.audio.separator_backend}")
    print(f"      temp_dir          = {s.audio.temp_dir}")
    print()
    print("路径:")

    sep_dir = Path(s.audio.separator_model_dir)
    check("分离器模型目录", sep_dir.is_dir(), str(sep_dir))

    rmvpe = Path(s.melody.rmvpe_model_path)
    check("RMVPE 权重（可选，缺则回落 FCPE）", rmvpe.is_file(), str(rmvpe), optional=True)

    owsm = s.alignment.owsm_python_path
    check("OWSM 隔离解释器（深栈必需）", bool(owsm) and Path(owsm).is_file(), str(owsm) if owsm else "未配置")

    print()
    print("引擎可用性（会加载模型，稍慢）:")
    try:
        from allegro_lyric_sync.alignment.factory import EngineFactory

        for name in ("omniasr", "owsm"):
            try:
                eng = EngineFactory.get_engine(name, s.alignment)
                avail = eng.is_available()
                check(f"{name} 引擎", avail)
            except Exception as exc:
                check(f"{name} 引擎", False, str(exc)[:120])
    except Exception as exc:
        check("引擎工厂", False, str(exc)[:160])

    try:
        from allegro_lyric_sync.qwen_rescue import find_qwen_model_path, is_qwen_rescue_available

        qwen_path = find_qwen_model_path()
        qwen_ok = is_qwen_rescue_available()
        mark = "OK  " if qwen_ok else "可选"
        detail = str(qwen_path) if qwen_path else "未下载权重或未安装 qwen-asr"
        print(f"  [{mark}] Qwen3-ForcedAligner-0.6B（低置信行自动兜底，可选）  — {detail}")
    except Exception as exc:
        print(f"  [可选] Qwen3-ForcedAligner-0.6B  — {str(exc)[:120]}")

    print()
    print("依赖:")
    for mod in ("torch", "librosa", "soundfile", "numpy"):
        try:
            m = __import__(mod)
            check(f"{mod} {getattr(m, '__version__', '')}", True)
        except ImportError as exc:
            check(mod, False, str(exc))

    print()
    print("结论:", "环境就绪" if ok else "有缺失项 —— 见上面标了「缺失」的行")
    return 0 if ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    from allegro_lyric_sync.pipeline import LyricSyncPipeline

    media = Path(args.media).expanduser()
    lyrics_path = Path(args.lyrics).expanduser()
    out_dir = Path(args.output).expanduser() if args.output else media.parent

    if not media.is_file():
        print(f"错误：找不到媒体文件 {media}", file=sys.stderr)
        return 2

    texts = _read_lyrics(lyrics_path)
    texts = [t for t in texts if t.strip()]
    if not texts:
        print(f"错误：歌词文件里没有有效行 {lyrics_path}", file=sys.stderr)
        return 2

    # 旧 --translation 仍可读，方便既有命令行脚本；独立轨道优先覆盖对应字段。
    translations = load_translations(Path(args.translation).expanduser()) if args.translation else []
    manual_tracks = {
        key: read_track_lines(Path(value).expanduser()) if value else None
        for key, value in (("romaji", args.romaji), ("zh", args.zh), ("en", args.en))
    }
    track_errors = validate_track_lines(texts, manual_tracks)
    if track_errors:
        for error in track_errors:
            print(f"错误：{error}", file=sys.stderr)
        return 2
    tracks = parse_tracks(args.tracks)
    formats = [f.strip().lower() for f in args.format.split(",") if f.strip()]
    for fmt in formats:
        if fmt not in FORMATS:
            print(f"错误：未知格式 {fmt!r}（可用: {', '.join(FORMATS)}）", file=sys.stderr)
            return 2

    print(f"媒体   : {media}")
    print(f"歌词   : {lyrics_path}  ({len(texts)} 行)")
    if translations:
        print(f"旧译文 : {args.translation}  ({len(translations)} 行)")
    for key, lines in manual_tracks.items():
        if lines is not None:
            print(f"{TRACK_LABELS[key]}: {getattr(args, key)}  ({len(lines)} 行，手工覆盖)")
    print(f"轨道   : {' / '.join(tracks)}")
    print(f"深度   : {args.depth or '自动（按行置信度决定）'}")
    if args.spectral_snap:
        print("声谱   : 开启字级声谱吸附（实验性）")
    if args.no_qwen_rescue:
        print("兜底   : 已关闭 Qwen3 低置信行自动兜底")
    print(f"输出   : {out_dir}  格式: {', '.join(formats)}")
    print()

    from allegro_lyric_sync.job_process import run_resilient

    pipeline = LyricSyncPipeline()
    outcome = run_resilient(
        pipeline, media_path=media, lyric_texts=texts,
        language="ja",
        min_depth=args.depth,
        with_melody=not args.no_melody,
        spectral_snap=args.spectral_snap,
        qwen_rescue=not args.no_qwen_rescue,
    )

    blocks, warnings = build_blocks(
        outcome.segments,
        translations,
        romaji_lines=manual_tracks["romaji"],
        zh_lines=manual_tracks["zh"],
        en_lines=manual_tracks["en"],
    )
    for w in warnings:
        print(f"  ! {w}", file=sys.stderr)

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = media.stem
    written: list[Path] = []
    for fmt in formats:
        fn, ext = FORMATS[fmt]
        if fmt == "json":
            content = fn(blocks, outcome)
        elif fmt == "kass":
            content = fn(blocks, tracks, outcome)
        else:
            content = fn(blocks, tracks)
        path = out_dir / f"{stem}.{ext}"
        path.write_text(content, encoding="utf-8")
        written.append(path)

    confs = [s["confidence"] for s in outcome.segments if s.get("confidence")]
    print()
    print(f"完成：{len(blocks)} 个字幕块")
    print(f"  深度       {outcome.depth}   引擎 {outcome.engine}")
    print(f"  对齐文本   {outcome.alignment_text}")
    if outcome.quality_score is not None:
        print(f"  质量分     {outcome.quality_score:.4f}")
    if confs:
        low = sum(1 for c in confs if c < 0.01)
        print(f"  低置信行   {low}/{len(confs)}" + ("   ← 建议重点校对" if low else ""))
    if outcome.key:
        print(f"  曲调       {outcome.key}")
    snap_info = outcome.routing.get("spectral_snap")
    if isinstance(snap_info, dict):
        print(
            f"  声谱吸附   {snap_info.get('snapped_boundaries', 0)}/{snap_info.get('total_boundaries', 0)} "
            f"边界微调（均移 {snap_info.get('mean_shift_ms', 0.0):.1f}ms）"
        )
    qwen_info = outcome.routing.get("qwen_rescue")
    if isinstance(qwen_info, dict) and qwen_info.get("rescued_lines", 0) > 0:
        print(
            f"  Qwen3兜底  修正 {qwen_info.get('rescued_lines', 0)}/{qwen_info.get('candidate_lines', 0)} "
            f"行低置信/回退片段"
        )
    print("  输出:")
    for p in written:
        print(f"    {p}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    """把已有结果（json）导成别的格式 —— 不用重新对齐。"""
    import json

    from allegro_lyric_sync.caption_out import CaptionBlock

    src = Path(args.result).expanduser()
    payload = json.loads(src.read_text(encoding="utf-8"))
    blocks = [
        CaptionBlock(
            index=b.get("index", i + 1), start=b["start"], end=b["end"],
            ja=b.get("ja", ""), romaji=b.get("romaji", ""), zh=b.get("zh", ""), en=b.get("en", ""),
        )
        for i, b in enumerate(payload.get("blocks", []))
    ]
    if not blocks:
        print("错误：这个 json 里没有 blocks", file=sys.stderr)
        return 2
    tracks = parse_tracks(args.tracks)
    out_dir = Path(args.output).expanduser() if args.output else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    for fmt in [f.strip().lower() for f in args.format.split(",") if f.strip()]:
        if fmt not in FORMATS:
            print(f"错误：未知格式 {fmt!r}（可用: {', '.join(FORMATS)}）", file=sys.stderr)
            return 2
        fn, ext = FORMATS[fmt]
        if fmt == "kass":
            content = fn(blocks, tracks, payload.get("segments"))
        elif fmt == "json":
            content = fn(blocks)
        else:
            content = fn(blocks, tracks)
        path = out_dir / f"{src.stem}.{ext}"
        path.write_text(content, encoding="utf-8")
        print(f"  {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="allegro-lyric-sync",
        description="日文歌词强制对齐 → 中日双语时间轴字幕（日/罗/中/英）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="对一首歌打轴并导出字幕")
    r.add_argument("media", help="媒体文件（mp4/mkv/wav/m4a…，ffmpeg 能读即可）")
    r.add_argument("lyrics", help="日文歌词文本，一行一句（顺序必须与唱的顺序一致）")
    r.add_argument("-t", "--translation", help="旧版混合译文（csv/tsv/txt；兼容既有脚本）")
    r.add_argument("--romaji", help="手工罗马音 .txt（一行对应一句，覆盖自动罗马音）")
    r.add_argument("--zh", help="中文字幕 .txt（一行对应一句）")
    r.add_argument("--en", help="英文字幕 .txt（一行对应一句）")
    r.add_argument("-o", "--output", help="输出目录（默认与媒体同目录）")
    r.add_argument("-f", "--format", default="srt", help="输出格式，逗号分隔：srt,ass,kass,lrc,json")
    r.add_argument("--tracks", help="字幕轨道与顺序，如 日罗中英 / ja,romaji,zh,en（默认四轨全出）")
    r.add_argument(
        "--depth", choices=("fast", "medium", "heavy"),
        help="强制对齐深度：fast=不分人声最快 / heavy=最准（默认自动路由）",
    )
    r.add_argument(
        "--no-melody", action="store_true",
        help="跳过音高/曲调分析。原项目每首都会做，默认保留；只是本地调字幕时想跑快点才用",
    )
    r.add_argument(
        "--spectral-snap", action="store_true",
        help="启用字级声谱吸附后处理（按人声频段能量谷与频谱突变微调逐字边界，实验性）",
    )
    r.add_argument(
        "--no-qwen-rescue", action="store_true",
        help="关闭 Qwen3-ForcedAligner 低置信行自动兜底",
    )
    r.set_defaults(func=cmd_run)

    d = sub.add_parser("doctor", help="环境自检：模型、路径、依赖")
    d.set_defaults(func=cmd_doctor)

    i = sub.add_parser("inspect", help="把 run 产出的 json 再导成其它格式（不重新对齐）")
    i.add_argument("result", help="run -f json 产出的 .json")
    i.add_argument("-o", "--output", help="输出目录（默认与原文件同目录）")
    i.add_argument("-f", "--format", default="srt,ass", help="输出格式，逗号分隔")
    i.add_argument("--tracks", help="字幕轨道与顺序")
    i.set_defaults(func=cmd_inspect)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130
    except Exception as exc:
        log.exception("执行失败: %s", exc)
        print(f"\n错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
