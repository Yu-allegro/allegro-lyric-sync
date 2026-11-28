"""把界面钉在左上角并保持最前，供截屏使用（不自动退出）。"""
import os
import sys
from pathlib import Path

# 与正式入口保持同一 DPI 模式，否则截图进程会被 Windows 拉伸，误判成控件溢出。
try:
    from ctypes import windll

    windll.shcore.SetProcessDpiAwareness(1)
except Exception:  # noqa: BLE001
    pass

import tkinter as tk

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from allegro_lyric_sync.gui import App  # noqa: E402

root = tk.Tk()
if os.environ.get('PJSK_SHOT_SCALE'):
    root.tk.call('tk', 'scaling', float(os.environ['PJSK_SHOT_SCALE']))
app = App(root)
root.title("PJSK 歌词打轴工作台 · UI截图")
root.update_idletasks()

# 可选视觉状态：idle（默认）/ error / done。让同一探针覆盖空、错、完成三个关键态。
state = os.environ.get("PJSK_SHOT_STATE", "idle")
if os.environ.get('PJSK_SHOT_PROJECT'):
    from allegro_lyric_sync.project import load_project

    project_path = Path(os.environ['PJSK_SHOT_PROJECT'])
    app._adopt_project(load_project(project_path), project_path)
    root.title('PJSK 歌词打轴工作台 · UI截图')
    if state == 'logs':
        app.log.write('已读取工程 · 时间轴可直接重新导出', 'OK')
        app._toggle_logs(True)
elif state == "error":
    app._validate()
    app._set_status("请检查输入", "warning")
elif state == "done":
    app.media.set(str(ROOT / "README.md"))
    app.lyrics.set(str(ROOT / "examples" / "yiden_lyrics.txt"))
    app.outdir.set(str(ROOT / "out"))
    for field in (app.f_media, app.f_lyrics, app.f_outdir):
        field.mark_ok()
    app.log.clear()
    app.log.write("完成 · 29 个字幕块", "OK")
    app.log.write("质量分 0.0405    低置信 6/29 行 ← 建议重点校对", "INFO")
    app.log.write(str(ROOT / "out" / "遗传.srt"), "INFO")
    app._finish("完成", ok=True)

# 用比默认更大的尺寸启动，好让截图能看到完整日志区与按钮行。
size = os.environ.get("PJSK_SHOT_SIZE", "")
if size:
    root.geometry(size + "+6+6")
else:
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"{w}x{h}+6+6")
root.attributes("-topmost", True)
root.lift()
root.after(600, lambda: root.focus_force())
root.update()
root.geometry((size or f'{root.winfo_width()}x{root.winfo_height()}') + '+6+6')
if state == 'row' and os.environ.get('PJSK_SHOT_PROJECT'):
    from allegro_lyric_sync.project_view import RowEditor

    app._edit_row(0)
    editor = next(w for w in root.winfo_children() if isinstance(w, RowEditor))
    root.title('歌词工作台 · 背景')
    editor.title('PJSK 歌词打轴工作台 · UI截图 · 逐行校对')
    editor.geometry('+24+24')
    editor.attributes('-topmost', True)
print(f"WINDOW {root.winfo_geometry()}", flush=True)
root.mainloop()
