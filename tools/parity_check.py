"""新项目 vs 原 Everyric2：同一首歌的对齐结果是否一致？

关键问题：我重写了编排层，算法是否被改变？用用户自己的手工轴当中立裁判，
两根管线各自对该歌对齐一次，比较「与手工轴的偏差」分布。

若两者偏差分布一致 → 重写没有改变行为。
若新项目明显更差 → 我在搬运/编排里弄坏了什么。
"""
from __future__ import annotations

import io
import json
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = io.StringIO()


def say(m=""):
    print(m, flush=True)
    OUT.write(m + "\n")


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def parse_srt(p: Path):
    raw = p.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        raw = raw[3:]
    t = raw.decode("utf-8").replace("\r\n", "\n")
    rows = []
    for m in re.finditer(
        r"\d+\n(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)\n(.*?)(?=\n\n|\Z)", t, re.S
    ):
        def sec(x):
            hh, mm, rr = x.split(":")
            ss, ms = rr.split(",")
            return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000

        body = [ln for ln in m.group(3).split("\n") if ln.strip() != ""]
        rows.append({"ja": body[0].rstrip("\t "), "end": sec(m.group(2))})
    return rows


MANUAL = Path(r"D:\123\歌词分配\遗传\遗传\遗传.srt")
NEW = ROOT / "out" / "遗传.srt"
OLD_JSON = Path(r"D:\DeepSeek Harness\everyric-tail-probe\runs_baseline\yiden.json")

manual = parse_srt(MANUAL)
new = parse_srt(NEW)
say("=" * 96)
say("配对核对（按行序）")
say("=" * 96)
say(f"  手工 {len(manual)} 行 / 新项目 {len(new)} 行")
mism = sum(
    1 for i in range(min(len(manual), len(new)))
    if norm(manual[i]["ja"]) != norm(new[i]["ja"])
)
say(f"  文本不符 {mism} 行  → {'配对可信' if mism == 0 else '★ 配对不可信'}")

n = min(len(manual), len(new))
d_new = [manual[i]["end"] - new[i]["end"] for i in range(n)]
say("")
say(f"  新项目：|手工−引擎| 中位 {statistics.median(abs(x) for x in d_new):.3f}s   "
    f"命中±0.15 {sum(1 for x in d_new if abs(x) <= 0.15)}/{n}   "
    f"有符号中位 {statistics.median(d_new):+.3f}s")

# 原 Everyric2 的基线（我上一轮跑的四曲实验里存下来的）
if OLD_JSON.is_file():
    payload = json.loads(OLD_JSON.read_text(encoding="utf-8"))
    ts = payload.get("timestamps") or {}
    segs = ts.get("segments") if isinstance(ts, dict) else ts
    if segs and len(segs) >= n:
        d_old = [manual[i]["end"] - segs[i]["end"] for i in range(n)]
        say(f"  原 Everyric2：|手工−引擎| 中位 "
            f"{statistics.median(abs(x) for x in d_old):.3f}s   "
            f"命中±0.15 {sum(1 for x in d_old if abs(x) <= 0.15)}/{n}   "
            f"有符号中位 {statistics.median(d_old):+.3f}s")
        diff = [abs(a - b) for a, b in zip(d_new, d_old)]
        say("")
        say(f"  两者对同一行句尾的差异：中位 {statistics.median(diff):.3f}s  "
            f"最大 {max(diff):.3f}s")
        say("  （差异小 = 重写编排没有改变对齐行为；差异大 = 需要排查）")
    else:
        say("  原基线 segments 不足，跳过对比")
else:
    say(f"  原基线文件不存在（{OLD_JSON}），跳过对比")

# 罗马音格式对照
say("")
say("=" * 96)
say("罗马音格式对照（你手工版 vs 本工具）")
say("=" * 96)
MANUAL_4 = Path(r"D:\123\歌词分配\遗传\遗传\遗传.srt")
raw = MANUAL_4.read_bytes()
if raw[:3] == b"\xef\xbb\xbf":
    raw = raw[3:]
t = raw.decode("utf-8").replace("\r\n", "\n")
blocks = re.findall(
    r"\d+\n\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d\n(.*?)(?=\n\n|\Z)", t, re.S
)
say(f"  {'#':>3}  {'你的手工罗马音':<52}  本工具")
for i in range(min(6, len(blocks), len(new))):
    ls = [x for x in blocks[i].split("\n") if x.strip()]
    mine = ""
    seg = re.findall(
        r"\n(.*?)\n", NEW.read_text(encoding="utf-8").split("\n\n")[i] if i < len(NEW.read_text(encoding="utf-8").split("\n\n")) else ""
    )
    mine = " / ".join(seg[1:2])
    say(f"  {i+1:>3}  {ls[1][:50]:<52}  {mine[:50]}")

print(f"\n报告: {OUT.getvalue()[:0]}")  # noqa: B018
(ROOT / "out" / "parity_report.txt").write_text(
    OUT.getvalue(), encoding="utf-8"
)
