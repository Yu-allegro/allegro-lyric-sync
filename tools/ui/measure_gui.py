"""量当前界面的实际几何 —— 改版前先建立基线。

用途：UI 改版不能靠"看起来还行"。这个脚本把控件树的请求尺寸、层级、字体都打出来，
改版前后各跑一次做对照；顺带检查有没有控件超出窗口（会被裁掉）或者重叠。
"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SKIP_CLASSES = {"TScrollbar", "Scrollbar", "TFrame", "Frame"}


def walk(widget: tk.Misc, depth: int = 0, out: list[str] | None = None) -> list[str]:
    out = out if out is not None else []
    for child in widget.winfo_children():
        cls = child.winfo_class()
        text = ""
        try:
            text = str(child.cget("text"))[:26]
        except Exception:  # noqa: BLE001 - 不是所有控件都有 text
            pass
        if cls not in SKIP_CLASSES:
            out.append(
                f"  {'  ' * depth}{cls:<14} {text:<28} "
                f"req={child.winfo_reqwidth()}x{child.winfo_reqheight()}"
            )
        walk(child, depth + 1, out)
    return out


def report(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")
    try:
        from allegro_lyric_sync.gui import App
    except Exception as exc:  # noqa: BLE001
        print(f"  无法导入 GUI: {exc}")
        return

    root = tk.Tk()
    app = App(root)
    root.update_idletasks()

    print(f"  窗口请求尺寸 : {root.winfo_reqwidth()} x {root.winfo_reqheight()}")
    print(f"  窗口实际尺寸 : {root.winfo_width()} x {root.winfo_height()}")
    print(f"  最小尺寸设定 : {root.minsize()}")

    print("\n  --- 控件树 ---")
    for line in walk(root):
        print(line)

    print("\n  --- 字体 ---")
    for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont"):
        try:
            f = tkfont.nametofont(name)
            a = f.actual()
            print(f"  {name:<14} {a['family']:<22} size={a['size']}")
        except Exception as exc:  # noqa: BLE001
            print(f"  {name:<14} <{exc}>")

    # 溢出检查：有没有控件的请求位置超出窗口右/下边界
    print("\n  --- 溢出检查（控件超出窗口右下边界即为被裁） ---")
    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    bad = []
    for child in root.winfo_children():
        try:
            x, y = child.winfo_rootx() - root.winfo_rootx(), child.winfo_rooty() - root.winfo_rooty()
            cw, ch = child.winfo_width(), child.winfo_height()
        except Exception:  # noqa: BLE001
            continue
        if x + cw > w + 2 or y + ch > h + 2:
            bad.append(f"    {child.winfo_class()} at ({x},{y}) size {cw}x{ch} 超出 {w}x{h}")
    print("\n".join(bad) if bad else "    无溢出")

    root.destroy()


if __name__ == "__main__":
    report(sys.argv[1] if len(sys.argv) > 1 else "GUI 几何基线")
