"""截取界面窗口 —— 用于视觉自查（排版、间距、对齐）。

**为什么这么写**：程序化检查能验证尺寸和状态，但「看起来对不对」只能看图。
而截一个 tkinter 窗口有三个坑，都实测踩过：

1. 窗口默认居中 → 小屏上底部落到任务栏之下，只能拍到上半部分。
   所以探针把窗口钉在左上角（``+6+6``）。
2. 窗口刚创建时是淡入的（半透明）→ 截到的是"鬼影"，能透出底下的窗口。
   所以要等够时间。
3. ``-topmost`` 不保证赢过后来的窗口，而且**不能用 ``-m allegro_lyric_sync.gui`` 启动**
   （那种方式拿不到窗口句柄去置前，实测被别的窗口盖住）。
   所以这里显式创建窗口、用 ctypes 的 ``SetForegroundWindow`` 拉到最前再截。

用法： python tools/ui/screenshot.py [输出路径] [等待秒数]
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

# 调 Windows API 取窗口矩形之前就声明 DPI 感知；否则 GetWindowRect 返回虚拟化坐标，
# 而 Tk 子进程按物理像素绘制，最终截图会只裁到窗口左上角约 80%。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parents[2]
PYTHON = Path(r"D:\Everyric2-master\.venv\Scripts\python.exe")
PROBE = ROOT / "tools" / "ui" / "_shot_probe.py"
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tools" / "ui" / "shot.png"
WAIT = float(sys.argv[2]) if len(sys.argv) > 2 else 12.0


TITLE_PREFIX = "PJSK 歌词打轴工作台 · UI截图"
if os.environ.get('PJSK_SHOT_STATE') == 'row':
    TITLE_PREFIX += ' · 逐行校对'


def find_window() -> int:
    """按窗口标题找界面窗口。

    **不能按进程号找**（实测踩到）：探针的 python 进程 pid 是 5960，而窗口属于
    pid 2256 —— Windows 上 Tk 的顶层窗口另有宿主，``GetWindowThreadProcessId``
    给的 pid 和 ``subprocess.Popen`` 返回的不是一回事。

    标题也有干扰项：资源管理器窗口会叫「allegro-lyric-sync 和 1 个其他选项卡」。
    所以要求标题**以界面标题开头**，而不是「包含 pjsk」。
    """
    user32 = ctypes.windll.user32
    found: list[int] = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value.startswith(TITLE_PREFIX):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found[0] if found else 0


def main() -> int:
    if not PROBE.is_file():
        print(f"缺少探针脚本: {PROBE}")
        return 1
    proc = subprocess.Popen([str(PYTHON), str(PROBE)], cwd=str(ROOT))
    try:
        # 等窗口出现（而不是傻等固定时间）
        hwnd = 0
        for _ in range(int(WAIT * 4)):
            time.sleep(0.25)
            hwnd = find_window()
            if hwnd:
                break
        if not hwnd:
            print(f"没等到界面窗口（标题应以 {TITLE_PREFIX!r} 开头）")
            return 1

        # 强行拉到最前并置焦点 —— 否则会被后开的窗口盖住
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        time.sleep(2.5)  # 等重绘完成，避开淡入

        # 读窗口实际矩形，按它裁
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        print(f"窗口矩形: ({rect.left},{rect.top}) {w}x{h}")
        # 屏幕边界保护：窗口贴近边缘时按屏幕能给的区域裁，避免截出黑边/越界
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        x = max(0, min(rect.left, screen_w - 1))
        y = max(0, min(rect.top, screen_h - 1))
        w = min(w, screen_w - x)
        h = min(h, screen_h - y)
        print(f"裁切区域: ({x},{y}) {w}x{h}")

        ps = (
            "Add-Type -AssemblyName System.Drawing;"
            f"$bmp = New-Object System.Drawing.Bitmap {w}, {h};"
            "$g = [System.Drawing.Graphics]::FromImage($bmp);"
            f"$g.CopyFromScreen({x}, {y}, 0, 0, $bmp.Size);"
            "$g.Dispose();"
            f"$bmp.Save('{OUT}', [System.Drawing.Imaging.ImageFormat]::Png);"
            "$bmp.Dispose()"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print("截屏失败:", r.stderr.strip()[:300])
            return 1
        print(f"已保存: {OUT}  ({OUT.stat().st_size / 1024:.0f} KB)")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
