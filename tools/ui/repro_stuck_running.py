"""复现「完成后界面仍显示运行中」——按用户实际操作的路径走。

与 tools/test_gui_path.py 的区别：那个直接调 `_run_worker`（绕过界面逻辑），
这个走**真正的界面入口** `_start()` → 后台线程 → `_pump()` 轮询 → `_finish()`，
并且监听 Tk 的异常报告，把 `_pump` 里被吞掉的错误抓出来。

用法： python tools/ui/repro_stuck_running.py
"""
from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MEDIA = Path(r"D:\123\歌词分配\遗传\遗传\遗传.mp4")
LYRICS = ROOT / "examples" / "yiden_lyrics.txt"
OUT = ROOT / "out_stuck_repro"

# 目录必须先建出来：界面的内联校验会拦下不存在的输出目录（这是**正确**行为，
# 但脚本不建目录就会在开始前被拦，跑成「验证一下就没动静了」的假象）。
OUT.mkdir(parents=True, exist_ok=True)
if OUT.exists():
    for p in OUT.iterdir():
        p.unlink()

root = tk.Tk()
root.withdraw()  # 不弹窗

# 抓 Tk 回调里的异常 —— tkinter 默认把回调异常打到 stderr 后**继续跑**，
# 所以 _pump 抛错时程序不会崩，只是静默停止轮询。这正是"界面卡在运行中"的形状。
tk_errors: list[str] = []
root.report_callback_exception = lambda exc, val, tb: tk_errors.append(f"{exc.__name__}: {val}")

from allegro_lyric_sync.gui import App  # noqa: E402

app = App(root)

# 按用户的操作填表
app.media.set(str(MEDIA))
app.lyrics.set(str(LYRICS))
app.translation.set("")
app.outdir.set(str(OUT))
app.tracks.set("日罗")
# 深度/格式用默认（heavy + SRT/ASS）

print("=== 走真实界面入口 _start() ===")
app._start()
root.update()

deadline = time.time() + 420
last_log_len = -1
while time.time() < deadline:
    root.update()
    time.sleep(0.25)
    log_len = int(app.log.text.index("end-1c").split(".")[0])
    if log_len != last_log_len:
        last_log_len = log_len
        print(f"  [{int(time.time() - (deadline - 420)):>4}s] 日志行数={log_len}  "
              f"状态={app.status.cget('text')!r}  按钮={app.run_btn.cget('text')!r}")
    # 完成判据：主按钮恢复可点
    if "disabled" not in app.run_btn.state() and app.started_at:
        break

print()
print("=== 结果 ===")
print(f"  状态标签   : {app.status.cget('text')!r}")
print(f"  主按钮文字 : {app.run_btn.cget('text')!r}")
print(f"  主按钮状态 : {list(app.run_btn.state())}")
print(f"  日志行数   : {int(app.log.text.index('end-1c').split('.')[0])}")
print(f"  阶段标签   : {app.stage_label.cget('text')!r}")
print(f"  已过时间   : {time.monotonic() - app.started_at:.1f}s" if app.started_at else "  未开始")
print(f"  产出       : {sorted(p.name for p in OUT.iterdir()) if OUT.is_dir() else '(无)'}")
print()
if tk_errors:
    print(f"★ Tk 回调异常 {len(tk_errors)} 条（这就是静默卡住的原因）：")
    for e in tk_errors[:5]:
        print(f"    {e}")
else:
    print("  Tk 回调异常：无")

# 队列里是否还堆着没消费的消息
leftover = app.msgq.qsize()
print(f"  队列剩余消息: {leftover}")
if leftover:
    for _ in range(min(leftover, 6)):
        print(f"    {app.msgq.get_nowait()}")

ok = (app.status.cget("text") in ("完成", "失败")) and not tk_errors
print()
print("结论:", "界面正确结束" if ok else "★ 复现成功 —— 界面卡在运行中")
root.destroy()
raise SystemExit(0 if ok else 1)
