"""只为一个问题存在：占位提示浮层在真机上「看起来」对不对。

背景：占位从「往 Entry 里写文字」改成「浮一个 Label」之后，逻辑上对了（tests/test_field_row.py
钉住了），但**画面上**是否正确必须实际看一眼 —— 浮层可能没对齐、颜色和输入框底不同、
或者干脆没出现。这类问题单元测试看不见。

用法： python tools/ui/shot_placeholder.py
产出： tools/ui/out/placeholder.png
"""
from __future__ import annotations

import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "tools" / "ui" / "out"
OUT_DIR.mkdir(parents=True, exist_ok=True)
SHOT = OUT_DIR / "placeholder.png"

root = tk.Tk()
from allegro_lyric_sync.gui import App  # noqa: E402

app = App(root)

# 只填「输出目录」一个字段，它带占位「留空则与视频同目录」；
# 其余留空 —— 我们要同时看「占位态」和「已填态」两种样子。
app.outdir.set("")

SW, SH = root.winfo_screenwidth(), root.winfo_screenheight()
root.geometry(f"+0+0")
root.deiconify()
root.lift()
root.attributes("-topmost", True)
for _ in range(40):
    root.update()
    time.sleep(0.05)
time.sleep(0.6)

import ctypes  # noqa: E402
import ctypes.wintypes as wt  # noqa: E402

user32 = ctypes.windll.user32
hwnd = int(root.frame(), 0) if root.frame().startswith("0x") else int(root.frame())
user32.SetForegroundWindow(hwnd)
user32.BringWindowToTop(hwnd)
for _ in range(20):
    root.update()
    time.sleep(0.05)

W, H = root.winfo_width(), root.winfo_height()
# **截图必须按 Windows 的窗口尺寸裁，不能按 Tk 的逻辑尺寸。**
# Tk 的 width() 不含窗口边框，而屏幕像素里窗口比它宽约 16px；照 Tk 尺寸裁会把
# 右边一整条内容切掉，看起来像「布局溢出」，其实是截图裁错了。
_rect = wt.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(_rect))
CW, CH = _rect.right - _rect.left, _rect.bottom - _rect.top
print(f"Tk 尺寸 {W}x{H} | Windows 尺寸 {CW}x{CH} @ ({_rect.left},{_rect.top})")

ps = (
    "Add-Type -AssemblyName System.Drawing;"
    f"$b = New-Object System.Drawing.Bitmap {CW},{CH};"
    "$g = [System.Drawing.Graphics]::FromImage($b);"
    f"$g.CopyFromScreen({_rect.left},{_rect.top},0,0,"
    f"(New-Object System.Drawing.Size({CW},{CH})));"
    f"$b.Save('{SHOT}', [System.Drawing.Imaging.ImageFormat]::Png);"
)
subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)

print(f"截图: {SHOT}")

# 顺便把关键事实打成文字，截图之外还有可核对的数据
for name, row in (("输出目录", app.f_outdir), ("视频文件", app.f_media)):
    if row._placeholder_label is None:
        print(f"  {name}: 变量={row.var.get()!r} value()={row.value()!r} （无占位）")
        continue
    print(f"  {name}: 变量={row.var.get()!r} value()={row.value()!r} "
          f"浮层={'显示' if row._placeholder_label.winfo_ismapped() else '隐藏'} "
          f"Entry={row.entry.get()!r}")

root.attributes("-topmost", False)
root.destroy()
