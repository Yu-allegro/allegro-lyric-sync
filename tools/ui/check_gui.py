"""界面自动化检查 —— 改版不能只靠"看起来还行"。

不需要人肉点界面，直接构造 App 然后断言一组可测的事实：

1. **几何**：窗口请求尺寸是否合理、控件有无溢出（被裁）、层级是否成组。
2. **状态覆盖**：skill 要求每个交互控件有 default/hover/focus/active/disabled
   ——ttk 的 map 是否真的定义了这些状态。
3. **对比度**：配色 token 是否全部达 AA。
4. **校验行为**：空表单点开始，错误是否**内联**出现（而不是弹窗）。
5. **键盘可达**：Ctrl+Enter 触发、Esc 取消是否绑上。

用法： python tools/ui/check_gui.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from allegro_lyric_sync.ui_theme import check_contrast  # noqa: E402

FAILURES: list[str] = []
NOTES: list[str] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f"  — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(f"{label}{(' — ' + detail) if detail else ''}")


def note(text: str) -> None:
    NOTES.append(text)
    print(f"  [note] {text}")


def main() -> int:
    print("=" * 78)
    print("界面自动检查")
    print("=" * 78)

    # ---- 1. 对比度 ------------------------------------------------------
    print("\n① 配色对比度（WCAG AA）")
    results = check_contrast(verbose=False)
    bad = [r for r in results if not r[2]]
    check(not bad, f"{len(results) - len(bad)}/{len(results)} 组合达标",
          "; ".join(f"{r[0]} {r[1]:.2f}:1" for r in bad) if bad else "")

    # ---- 2. 界面构造与几何 ----------------------------------------------
    print("\n② 界面构造与几何")
    from allegro_lyric_sync.gui import App

    root = tk.Tk()
    root.withdraw()  # 不弹窗，纯测量
    app = App(root)
    root.update_idletasks()
    # Tk's withdrawn width is the requested size, not the visible viewport.
    root.deiconify()
    root.update()

    req_w, req_h = root.winfo_reqwidth(), root.winfo_reqheight()
    check(req_w < 1800 and req_h < 1100, "窗口请求尺寸合理", f"{req_w}x{req_h}")

    # 窗口必须装得下内容。**注意用 winfo_geometry 读真实几何**：
    # 之前用 root.winfo_width()/height() 在 withdraw 状态下拿到的是请求值而非真实值，
    # 于是这条断言「假通过」了一次 —— 真实窗口 804 高、内容需要 840，底部仍被裁。
    root.update_idletasks()
    real_w, real_h = root.winfo_width(), root.winfo_height()
    try:
        geo = root.geometry()          # 形如 "720x804+300+100"
        geo_w, geo_h = (int(v) for v in geo.split("+")[0].split("x"))
    except Exception:  # noqa: BLE001
        geo_w, geo_h = real_w, real_h

    check(
        app.run_btn.winfo_rooty() + app.run_btn.winfo_height() <= root.winfo_rooty() + geo_h,
        "主操作在可用窗口内（表格可独立滚动）",
        f"窗口 {geo_w}x{geo_h}",
    )
    # 屏幕可用高度才是硬约束 —— 窗口比屏幕高，用户照样看不到底部。
    # 余量取 96：任务栏（通常 40-48）+ 标题栏（约 32）+ 一点缓冲。
    screen_h = root.winfo_screenheight()
    check(
        geo_h <= screen_h - 96,
        "窗口不高于屏幕可用高度",
        f"窗口 {geo_h} vs 屏幕 {screen_h}（可用上限 {screen_h - 96}）",
    )
    note("窗口尺寸 = min(内容需要, 屏幕可用)；当前工作页负责伸缩，日志默认收起")

    # 布局必须在**各种窗口尺寸**下都不裁内容 —— 只在默认尺寸上量会漏掉真问题。
    # 实测：默认尺寸正常，但拖到最小尺寸时按钮行落到窗口外 208px。
    def bottom_overflow() -> list[str]:
        root.update()
        root.update_idletasks()
        root.update()
        h = root.winfo_height()
        act = app.run_btn.master.master
        out = []
        for child in act.winfo_children():
            y = child.winfo_rooty() - root.winfo_rooty()
            if child.winfo_ismapped() and y + child.winfo_height() > h:
                out.append(f"{child.winfo_class()}(底 {y + child.winfo_height()} > 窗 {h})")
        return out

    problems: list[str] = []
    for g in ("900x780", "760x768", "700x760"):
        root.geometry(g)
        over = bottom_overflow()
        if over:
            problems.append(f"{g}: {'; '.join(over)}")
    check(not problems, "各窗口尺寸下内容都不被裁", " | ".join(problems))

    _min_w, min_h = root.minsize()
    root.geometry("500x400")   # 试图拖到比 minsize 更小
    root.update()
    applied_h = root.winfo_height()
    check(applied_h >= min_h, "minsize 真的挡住了过小的窗口",
          f"minsize 高={min_h}，试拖 400 后实际 {applied_h}")
    root.geometry(f"{req_w}x{req_h}")
    root.update()

    # 控件树：确认是有分组的（Section 的 body 下挂着成组的字段），不是一长串平铺
    def count_widgets(w: tk.Misc) -> int:
        return sum(1 + count_widgets(c) for c in w.winfo_children())

    total = count_widgets(root)
    check(20 < total < 400, "控件数量在正常范围", f"共 {total} 个")

    from allegro_lyric_sync.ui_widgets import FieldRow, LogView, Section

    def find_all(w: tk.Misc, cls: type) -> list:
        out = [w] if isinstance(w, cls) else []
        for c in w.winfo_children():
            out += find_all(c, cls)
        return out

    fields = find_all(root, FieldRow)
    sections = find_all(root, Section)
    logs = find_all(root, LogView)
    check(len(fields) == 6, "六个输入字段都在（视频 + 日罗中英 + 输出目录）", f"找到 {len(fields)} 个")
    check(len(sections) == 2 and len(app.workspace_tabs.tabs()) == 2,
          "素材/输出分区与独立核对页", f"找到 {len(sections)} 个分区、2 个工作页")
    check(len(logs) == 1, "日志视图存在")
    check(app.dragdrop_enabled, "Windows 原生文件拖放已加载")
    check(hasattr(app.f_media.entry, "drop_target_register"), "视频输入框已具备拖放接口")
    check(bool(app.f_media.entry.dnd_bind("<<Drop>>")), "视频输入框已绑定文件放下事件")
    check(len(app.format_chips) == len(app.fmt_vars) and len(app.format_chips) == 5, "五个输出格式芯片都在")
    check(
        all(str(chip.cget("takefocus")) not in ("", "0", "false") for chip in app.format_chips),
        "输出格式芯片可用键盘聚焦",
    )
    selected = app.format_chips[0]
    unselected = app.format_chips[2]
    check(
        selected.cget("background") != unselected.cget("background")
        and selected.cget("font") != unselected.cget("font"),
        "格式选中态同时改变颜色与字重",
    )
    app._set_form_enabled(False)
    check(
        all(str(chip.cget("state")) == "disabled" for chip in app.format_chips),
        "运行中格式芯片被禁用",
    )
    check(
        all(str(chip.cget("takefocus")) in ("", "0", "false") for chip in app.format_chips),
        "禁用格式芯片退出 Tab 顺序",
    )
    app._set_form_enabled(True)

    # 每个字段都必须有内联错误标签（skill: 错误靠近字段）
    inline_ok = all(hasattr(f, "error_label") for f in fields)
    check(inline_ok, "每个字段都有内联错误标签（不用弹窗报错）")

    # ---- 3. 控件状态覆盖 -------------------------------------------------
    print("\n③ 交互状态覆盖（ttk style map）")
    from tkinter import ttk

    style = ttk.Style(root)

    def mapped_states(style_name: str) -> set[str]:
        """收集一个样式实际定义过的状态名。

        结构是 ``{选项: [(状态, 值), ...]}`` —— 要读元组的**第 0 项**。
        （第一版写成「状态名出现在值里」，于是所有状态都判成缺失；是检查工具自己的
        bug，不是样式的。记在这里免得下次再写错。）
        """
        found: set[str] = set()
        try:
            for _option, spec in style.map(style_name).items():
                for entry in spec:
                    if isinstance(entry, (tuple, list)) and entry:
                        found.add(str(entry[0]).lstrip("!"))
        except tk.TclError:
            pass
        return found

    EXPECT = {
        "Primary.TButton": {"active", "disabled", "pressed"},
        "Secondary.TButton": {"active", "disabled", "pressed"},
        "Field.TEntry": {"focus", "disabled", "invalid"},
        "Field.TCombobox": {"focus", "disabled"},
        "Option.TCheckbutton": {"active", "disabled", "focus"},
    }
    for style_name, states in EXPECT.items():
        have = mapped_states(style_name)
        missing = sorted(states - have)
        check(not missing, f"{style_name} 状态完整",
              f"缺 {missing}（已有 {sorted(have)}）" if missing else f"{sorted(have)}")

    # ---- 3b. 悬停必须有可见变化 ------------------------------------------
    print("\n③b 悬停反馈（active 不能与常态同色）")
    for style_name, option in (("Secondary.TButton", "background"),
                               ("Primary.TButton", "background"),
                               ("Option.TCheckbutton", "background")):
        normal = style.lookup(style_name, option)
        hover = None
        for entry in style.map(style_name).get(option, []):
            if isinstance(entry, (tuple, list)) and len(entry) == 2 and entry[0] == "active":
                hover = entry[1]
        check(hover is not None and hover != normal,
              f"{style_name}.{option} 悬停有变化",
              f"常态 {normal} → 悬停 {hover}")

    # ---- 4. 校验行为 -----------------------------------------------------
    print("\n④ 表单校验：内联而非弹窗")
    # 让 messagebox 在测试期间变成「会失败」——如果代码还在弹窗，这里就会抓到
    import tkinter.messagebox as mb

    def _forbidden(*_a, **_kw):
        raise AssertionError("校验路径不该弹窗（应当内联显示错误）")

    real_error, real_warn = mb.showerror, mb.showwarning
    mb.showerror = _forbidden
    mb.showwarning = _forbidden
    try:
        # 空表单 → _validate 应返回 False 且把错误写到字段上
        app.media.set("")
        app.lyrics.set("")
        app.romaji.set("")
        app.zh.set("")
        app.en.set("")
        app.outdir.set("")
        valid = app._validate()
        check(valid is False, "空表单校验不通过")
        check(bool(app.f_media.error_label.cget("text")), "视频字段出现内联错误",
              app.f_media.error_label.cget("text"))
        check(bool(app.f_lyrics.error_label.cget("text")), "歌词字段出现内联错误",
              app.f_lyrics.error_label.cget("text"))
        check(
            getattr(app.f_media.dot, "state_name", "") == "error",
            "视频字段状态指示器变为错误形状",
            getattr(app.f_media.dot, "state_name", ""),
        )

        # 只填视频，歌词仍空 → 只有歌词报错
        app.media.set(str(ROOT / "README.md"))
        app.lyrics.set("")
        app._validate()
        check(not app.f_media.error_label.cget("text"), "填好的字段错误被清除")
        check(bool(app.f_lyrics.error_label.cget("text")), "仍缺的字段继续报错")

        # 轨道写错 → 报错在轨道提示上
        app.lyrics.set(str(ROOT / "README.md"))
        app.tracks.set("法")
        app._validate()
        check(bool(app.tracks_hint.cget("text")), "轨道写法错误被内联提示",
              app.tracks_hint.cget("text"))
    finally:
        mb.showerror, mb.showwarning = real_error, real_warn

    # ---- 5. 键盘可达 -----------------------------------------------------
    print("\n⑤ 键盘可达性")
    binds = root.bind()
    check(any("Control-Key-Return" in b for b in binds), "Ctrl+Enter 绑定（开始）")
    check(any("Key-Escape" in b for b in binds), "Esc 绑定（取消）")

    # ---- 5b. 队列消息契约 -------------------------------------------------
    # 踩过一次：log 消息一度混用 (kind, text) 与 (kind, text, level) 两种格式，
    # 消费方解包直接崩（ValueError: too many values to unpack），而且崩在解析处、
    # 不是崩在真正的调用处，排查绕了一圈。所以用静态检查把契约钉住。
    print("\n⑤b 队列消息契约（log 恒为 kind + payload 两元组）")
    import re

    src = (ROOT / "allegro_lyric_sync" / "gui.py").read_text(encoding="utf-8")
    two_elem = re.findall(r'msgq\.put\(\(\s*"log"\s*,\s*(?:f?"[^"]*"|f?\'[^\']*\')\s*\)\)', src)
    check(not two_elem, "没有裸字符串 log payload（必须是 text + level 元组）",
          f"发现 {len(two_elem)} 处" if two_elem else "")

    # ---- 6. 非颜色通道 ---------------------------------------------------
    print("\n⑥ 状态不只靠颜色（色盲可达）")
    from allegro_lyric_sync.ui_widgets import STATE_GLYPH

    glyphs = [g for g, _c in STATE_GLYPH.values()]
    check(len(set(glyphs)) == len(glyphs), "每个状态有不同字形", str(glyphs))
    note("字段状态用 ○/✓/✕/!/◌ 区分，颜色只是冗余通道")

    # ---- 7. 主题真的生效 -------------------------------------------------
    print("\n⑦ 主题与字体")
    check(style.theme_use() == "clam", "使用了可换色的主题（vista 会忽略颜色设置）",
          style.theme_use())
    mono = app.theme.fonts["mono"].actual()["family"]
    check("宋" not in mono and "Song" not in mono, "等宽字体不是衬线宋体",
          f"实际 {mono}")
    note("TkFixedFont 在本机解析为「新宋体」，所以等宽字体显式指定（Cascadia Mono）")

    root.destroy()

    print("\n" + "=" * 78)
    if FAILURES:
        print(f"结果：{len(FAILURES)} 项未通过")
        for f in FAILURES:
            print(f"  · {f}")
        return 1
    print("结果：全部通过")
    for n in NOTES:
        print(f"  [note] {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
