"""谁越过了窗口右边界？—— 直接量每个控件的真实几何。

用法： python tools/ui/measure_overflow.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

root = tk.Tk()
from allegro_lyric_sync.gui import App  # noqa: E402

app = App(root)
root.deiconify()
root.update()
root.update_idletasks()
root.update()

WIN_W = root.winfo_width()
CLIENT_W = root.winfo_width()
print(f"窗口宽(Tk) = {WIN_W}")
print(f"说明标签   : x={app.hint_wrap.winfo_x()} w={app.hint_wrap.winfo_width()} "
       f"right={app.hint_wrap.winfo_x() + app.hint_wrap.winfo_width()} "
       f"wraplength={app.hint_wrap.cget('wraplength')} "
       f"reqw={app.hint_wrap.winfo_reqwidth()}")
outer = root.winfo_children()[0]
print(f"根容器     : w={outer.winfo_width()} right={outer.winfo_x() + outer.winfo_width()}")
print()
print(f"{'控件':<14}{'x':>6}{'宽':>6}{'右边界':>8}  文本")
print("-" * 72)

overflow = []


def walk(w: tk.Misc, depth: int = 0) -> None:
    for c in w.winfo_children():
        try:
            x, cw = c.winfo_x(), c.winfo_width()
        except tk.TclError:
            continue
        right = x + cw
        text = ""
        try:
            text = str(c.cget("text"))[:34]
        except tk.TclError:
            pass
        try:
            is_map = c.winfo_ismapped()
        except tk.TclError:
            is_map = False
        if is_map and right > WIN_W:
            overflow.append((c.winfo_class(), x, cw, right, text, depth))
            print(f"{c.winfo_class():<14}{x:>6}{cw:>6}{right:>8}  {text}")
        walk(c, depth + 1)


walk(root)

print()
if overflow:
    worst = max(o[3] for o in overflow)
    print(f"★ {len(overflow)} 个控件越过右边界，最远到 {worst}（窗口 {WIN_W}，超出 {worst - WIN_W}px）")
else:
    print("没有控件越过右边界。")

# 根 frame 的实际布局
print()
print("顶层布局：")
for c in root.winfo_children():
    print(f"  {c.winfo_class():<14} x={c.winfo_x():>4} w={c.winfo_width():>5} "
          f"right={c.winfo_x() + c.winfo_width():>5} reqw={c.winfo_reqwidth():>5}")

root.destroy()
