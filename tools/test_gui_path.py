"""GUI 执行链路的端到端验证 —— 不需要人点界面。

直接调用 ``App._run_worker``（GUI 里真正干活的那个方法），喂真实文件，
然后检查它在队列里报了什么、磁盘上产出了什么。

这样验证的是「GUI 的接线是否正确」（参数名、输出格式、路径、队列协议），
而不用去自动化点击 tkinter 控件 —— 那既脆又慢。
"""
from __future__ import annotations

import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from allegro_lyric_sync.gui import App  # noqa: E402


class FakeApp:
    """只借用 App._run_worker 需要的属性 —— 不建窗口，避免依赖显示器。

    `cancel` 是界面加「取消」功能后 _run_worker 会读的 threading.Event。
    """

    _run_worker = App._run_worker  # 直接用真实实现

    def __init__(self) -> None:
        self.msgq: queue.Queue[tuple[str, object]] = queue.Queue()
        self.cancel = threading.Event()


MEDIA = Path(r"D:\123\歌词分配\遗传\遗传\遗传.mp4")
LYRICS = ROOT / "examples" / "yiden_lyrics.txt"
TRANSLATION = ROOT / "examples" / "yiden_full.txt"
OUT = ROOT / "out_gui_test"

args = {
    "media": str(MEDIA),
    "lyrics": str(LYRICS),
    "translation": str(TRANSLATION),
    "outdir": str(OUT),
    "tracks": "日罗中英",
    "depth": "heavy",
    "formats": ["srt", "ass"],
}

for f in (MEDIA, LYRICS, TRANSLATION):
    assert f.is_file(), f"缺少测试输入: {f}"
if OUT.exists():
    for p in OUT.iterdir():
        p.unlink()

app = FakeApp()
th = threading.Thread(target=app._run_worker, args=(args,), daemon=True)
th.start()
th.join(timeout=900)

logs: list[str] = []
done_payload = None
failed = None
while True:
    try:
        msg = app.msgq.get_nowait()
    except queue.Empty:
        break
    # 队列契约：(kind, payload)，log 的 payload 是 (text, level)。
    # 这里**按长度容错**而不是盲目解包消息本体 —— 契约变过一次，硬解包曾让测试
    # 崩在测试代码而不是真正的调用处。
    kind, payload = msg[0], msg[1]
    if kind == "log":
        if isinstance(payload, tuple) and len(payload) == 2:
            text, level = payload
            logs.append(f"[{level}] {text}")
        else:
            logs.append(str(payload))
    elif kind == "done":
        done_payload = payload
    elif kind == "fail":
        failed = payload

print("=== 队列日志（尾部） ===")
for line in logs[-14:]:
    print("  " + line)
print()
print("=== 结果 ===")
print(f"  完成回调: {done_payload!r}")
print(f"  失败回调: {failed!r}")
print(f"  线程存活: {th.is_alive()}")
produced = sorted(p.name for p in OUT.iterdir()) if OUT.is_dir() else []
print(f"  产出文件: {produced}")

ok = failed is None and done_payload is not None and th.is_alive() is False and produced
for want in ("遗传.srt", "遗传.ass"):
    if want not in produced:
        print(f"  !! 缺少产出: {want}")
        ok = False

if produced and (OUT / "遗传.srt").is_file():
    head = (OUT / "遗传.srt").read_text(encoding="utf-8").split("\n\n")[0]
    print("\n=== 第一个字幕块 ===")
    for line in head.strip().splitlines():
        print("  " + line)
    # 四轨必须都在
    if len(head.strip().splitlines()) < 6:
        print("  !! 字幕块行数不足 —— 四轨可能没全出")
        ok = False

print("\n结论:", "GUI 链路 OK" if ok else "GUI 链路有问题")
raise SystemExit(0 if ok else 1)
