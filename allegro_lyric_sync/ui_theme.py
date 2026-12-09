"""PJSK Lyric Sync 的视觉令牌与 ttk 主题。

这是一款会在剪辑、听写和校对期间长时间放在屏幕边上的桌面工具，视觉方向是
**轻盈的日系歌词工作台**：粉紫负责品牌与主操作，薄荷负责完成/就绪，暖黄负责提醒。
可爱来自比例、柔和色块和音乐语义，不靠 emoji、卡通贴纸或牺牲信息密度。

所有正文与状态颜色都由 :func:`check_contrast` 守住 WCAG AA；字体只使用本机字体，
避免为了装饰引入网络依赖或让中文回退变丑。
"""
from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

# ---------------------------------------------------------------- 颜色
COLORS = {
    # 页面与结构
    "bg": "#FBF8FC",
    "bg_tint": "#F5EFFA",
    "surface": "#FFFFFF",
    "surface_alt": "#F5F1F7",
    "surface_mint": "#EDF8F4",
    "surface_warm": "#FFF8E9",
    "border": "#E5DCE9",
    "border_strong": "#BEB2C5",
    # 文字
    "fg": "#2B2132",
    "fg_secondary": "#655B6F",
    "fg_muted": "#716877",
    "fg_on_accent": "#FFFFFF",
    # 品牌 / 交互
    "accent": "#7653C6",
    "accent_hover": "#6845BA",
    "accent_active": "#5938A4",
    "accent_soft": "#EEE8FA",
    "accent_soft_hover": "#E5DCF7",
    "pink": "#D95F8D",
    "pink_soft": "#FBEAF1",
    "mint": "#49A88D",
    "mint_soft": "#E8F7F1",
    "focus_ring": "#7653C6",
    # 状态
    "success": "#267A63",
    "success_soft": "#EDF8F4",
    "warning": "#835A00",
    "warning_soft": "#FFF6DE",
    "danger": "#B33A57",
    "danger_soft": "#FCEEF2",
    # 日志：像深色时间轴面板，但仍沿用紫调
    "log_bg": "#2A2230",
    "log_fg": "#F4EDF7",
    "log_dim": "#B9AFC0",
    "log_info": "#B9A5FF",
    "log_warn": "#F4CD75",
    "log_error": "#FF9DB4",
    "log_ok": "#7DDBB8",
}

# ---------------------------------------------------------------- 间距
SPACE = {
    "xxs": 2,
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
}

RADIUS = 10  # Tk 原生控件不支持真圆角；供 Canvas / 文档统一语义


def resolve_fonts() -> dict[str, tkfont.Font]:
    """按本机实际可用字体解析一套清晰、略有亲和力的中文字体。"""
    available = set(tkfont.families())

    def first(*names: str) -> str | None:
        return next((name for name in names if name in available), None)

    ui = first("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Noto Sans SC")
    mono = first("Cascadia Mono", "Cascadia Code", "Consolas", "MS Gothic")
    base = tkfont.nametofont("TkDefaultFont")
    size = int(base.actual()["size"])

    def mk(family: str | None, sz: int, weight: str = "normal") -> tkfont.Font:
        options: dict[str, object] = {"size": sz, "weight": weight}
        if family:
            options["family"] = family
        return tkfont.Font(**options)

    fonts = {
        "body": mk(ui, size),
        "label": mk(ui, size, "bold"),
        "strong": mk(ui, size, "bold"),
        "button": mk(ui, size),
        "primary": mk(ui, size, "bold"),
        "caption": mk(ui, max(size - 1, 8)),
        "heading": mk(ui, size + 2, "bold"),
        "display": mk(ui, size + 5, "bold"),
        "mono": mk(mono, size),
        "mono_small": mk(mono, max(size - 1, 8)),
        "metric": mk(mono, size + 2, "bold"),
    }

    # 给诊断工具稳定的命名字体；失败不影响实际界面。
    for name, font in fonts.items():
        try:
            tkfont.Font(name=f"Allegro{name.title()}", exists=False, **font.actual())
        except Exception:  # noqa: BLE001
            pass
    return fonts


class Theme:
    """一次构建、全局复用的 ttk 样式与字体。"""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.fonts = resolve_fonts()
        self._setup_ttk()

    def _setup_ttk(self) -> None:
        style = ttk.Style(self.root)
        # Windows 的 vista 主题会忽略 fieldbackground / bordercolor；clam 才能可靠换色。
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        c, f = COLORS, self.fonts
        style.configure(".", background=c["bg"], foreground=c["fg"], font=f["body"])

        # 页面 / 卡片
        style.configure("Page.TFrame", background=c["bg"])
        style.configure("Tint.TFrame", background=c["bg_tint"])
        style.configure("Card.TFrame", background=c["surface"])
        style.configure(
            "CardShell.TFrame",
            background=c["surface"],
            bordercolor=c["border"],
            lightcolor=c["border"],
            darkcolor=c["border"],
            relief="solid",
            borderwidth=1,
        )
        style.configure("CardHeader.TFrame", background=c["bg_tint"])
        style.configure("Toolbar.TFrame", background=c["bg"])
        style.configure("LogHeader.TFrame", background=c["log_bg"])

        # 文字层级
        style.configure("BrandTitle.TLabel", background=c["bg"], foreground=c["fg"], font=f["display"])
        style.configure("BrandSubtitle.TLabel", background=c["bg"], foreground=c["fg_secondary"], font=f["body"])
        style.configure("Section.TLabel", background=c["bg_tint"], foreground=c["fg"], font=f["heading"])
        style.configure("SectionHint.TLabel", background=c["bg_tint"], foreground=c["fg_secondary"], font=f["caption"])
        style.configure("FieldLabel.TLabel", background=c["surface"], foreground=c["fg"], font=f["label"])
        style.configure("CardHint.TLabel", background=c["surface"], foreground=c["fg_secondary"], font=f["caption"])
        style.configure("FieldError.TLabel", background=c["surface"], foreground=c["danger"], font=f["caption"])
        style.configure('Editor.FieldLabel.TLabel', background=c['bg'])
        style.configure('Editor.FieldError.TLabel', background=c['bg'])
        style.configure("PageCaption.TLabel", background=c["bg"], foreground=c["fg_secondary"], font=f["caption"])
        style.configure("Status.TLabel", background=c["bg"], foreground=c["fg_secondary"], font=f["caption"])
        style.configure("LogTitle.TLabel", background=c["log_bg"], foreground=c["log_fg"], font=f["strong"])
        style.configure("LogHint.TLabel", background=c["log_bg"], foreground=c["log_dim"], font=f["caption"])

        # 输入框：明确描边 + 充足高度，焦点与错误都可见。
        style.configure(
            "Field.TEntry",
            fieldbackground=c["surface"], foreground=c["fg"], bordercolor=c["border_strong"],
            lightcolor=c["border_strong"], darkcolor=c["border_strong"], insertcolor=c["fg"],
            selectbackground=c["accent"], selectforeground=c["fg_on_accent"],
            padding=(8, 6), font=f["body"],
        )
        style.map(
            "Field.TEntry",
            bordercolor=[("invalid", c["danger"]), ("alternate", c["accent"]),
                         ("focus", c["focus_ring"])],
            lightcolor=[("invalid", c["danger"]), ("alternate", c["accent"]),
                        ("focus", c["focus_ring"])],
            darkcolor=[("invalid", c["danger"]), ("alternate", c["accent"]),
                       ("focus", c["focus_ring"])],
            fieldbackground=[("invalid", c["danger_soft"]), ("alternate", c["accent_soft"]),
                             ("disabled", c["surface_alt"]), ("readonly", c["surface_alt"])],
            foreground=[("disabled", c["fg_muted"])],
        )
        style.configure(
            "Field.TCombobox",
            fieldbackground=c["surface"], background=c["surface"], foreground=c["fg"],
            bordercolor=c["border_strong"], arrowcolor=c["accent"],
            lightcolor=c["border_strong"], darkcolor=c["border_strong"],
            padding=(8, 6), font=f["body"],
        )
        style.map(
            "Field.TCombobox",
            bordercolor=[("focus", c["focus_ring"])],
            lightcolor=[("focus", c["focus_ring"])],
            darkcolor=[("focus", c["focus_ring"])],
            fieldbackground=[("readonly", c["surface"]), ("disabled", c["surface_alt"])],
            background=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"])],
            foreground=[("disabled", c["fg_muted"])],
        )

        # 按钮
        style.configure(
            "Secondary.TButton",
            background=c["surface"], foreground=c["fg"], bordercolor=c["border_strong"],
            lightcolor=c["surface"], darkcolor=c["surface"], focuscolor=c["focus_ring"],
            padding=(12, 7), font=f["button"], relief="flat",
        )
        style.map(
            "Secondary.TButton",
            background=[("pressed", c["accent_soft_hover"]), ("active", c["accent_soft"]),
                        ("disabled", c["surface_alt"])],
            foreground=[("active", c["accent_active"]), ("disabled", c["fg_muted"])],
            bordercolor=[("active", c["accent"]), ("focus", c["focus_ring"]),
                         ("disabled", c["border"])],
            lightcolor=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"])],
            darkcolor=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"])],
        )
        style.configure(
            "Primary.TButton",
            background=c["accent"], foreground=c["fg_on_accent"], bordercolor=c["accent"],
            lightcolor=c["accent"], darkcolor=c["accent"], focuscolor=c["fg_on_accent"],
            padding=(18, 8), font=f["primary"], relief="flat",
        )
        style.map(
            "Primary.TButton",
            background=[("pressed", c["accent_active"]), ("active", c["accent_hover"]),
                        ("disabled", c["surface_alt"])],
            foreground=[("disabled", c["fg_muted"])],
            bordercolor=[("pressed", c["accent_active"]), ("active", c["accent_hover"]),
                         ("disabled", c["border"])],
            lightcolor=[("pressed", c["accent_active"]), ("active", c["accent_hover"]),
                        ("disabled", c["surface_alt"])],
            darkcolor=[("pressed", c["accent_active"]), ("active", c["accent_hover"]),
                       ("disabled", c["surface_alt"])],
        )
        style.configure(
            "Stop.TButton", background=c["surface"], foreground=c["danger"],
            bordercolor=c["danger"], lightcolor=c["surface"], darkcolor=c["surface"],
            padding=(18, 8), font=f["primary"], relief="flat",
        )
        style.map(
            "Stop.TButton",
            background=[("active", c["danger_soft"]), ("pressed", c["danger_soft"]),
                        ("disabled", c["surface_alt"])],
            foreground=[("disabled", c["fg_muted"])],
        )
        style.configure(
            "Ghost.TButton", background=c["bg"], foreground=c["fg_secondary"],
            bordercolor=c["bg"], lightcolor=c["bg"], darkcolor=c["bg"],
            padding=(11, 7), font=f["button"], relief="flat",
        )
        style.map(
            "Ghost.TButton",
            background=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"]),
                        ("disabled", c["bg"])],
            foreground=[("active", c["accent_active"]), ("disabled", c["fg_muted"])],
        )
        style.configure(
            "Tool.TButton",
            background=c["surface"], foreground=c["fg"], bordercolor=c["border_strong"],
            lightcolor=c["surface"], darkcolor=c["surface"], focuscolor=c["focus_ring"],
            padding=(7, 3), font=f["caption"], relief="flat",
        )
        style.map(
            "Tool.TButton",
            background=[("pressed", c["accent_soft_hover"]), ("active", c["accent_soft"]),
                        ("disabled", c["surface_alt"])],
            foreground=[("active", c["accent_active"]), ("disabled", c["fg_muted"])],
            bordercolor=[("active", c["accent"]), ("focus", c["focus_ring"]),
                         ("disabled", c["border"])],
            lightcolor=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"])],
            darkcolor=[("active", c["accent_soft"]), ("pressed", c["accent_soft_hover"])],
        )
        style.configure(
            "AccentSoft.TButton",
            background=c["accent_soft"], foreground=c["accent_active"], bordercolor=c["accent"],
            lightcolor=c["accent_soft"], darkcolor=c["accent_soft"], focuscolor=c["focus_ring"],
            padding=(10, 4), font=f["label"], relief="flat",
        )
        style.map(
            "AccentSoft.TButton",
            background=[("pressed", c["accent_soft_hover"]), ("active", c["accent_soft_hover"]),
                        ("disabled", c["surface_alt"])],
            foreground=[("disabled", c["fg_muted"])],
            bordercolor=[("active", c["accent_hover"]), ("focus", c["focus_ring"]),
                         ("disabled", c["border"])],
            lightcolor=[("active", c["accent_soft_hover"]), ("disabled", c["surface_alt"])],
            darkcolor=[("active", c["accent_soft_hover"]), ("disabled", c["surface_alt"])],
        )

        # 原生勾选框仍用于「完成后打开目录」；格式选择另由 FormatChip 呈现。
        style.configure(
            "Option.TCheckbutton", background=c["surface"], foreground=c["fg"],
            font=f["body"], focuscolor=c["focus_ring"], padding=(3, 2),
        )
        style.map(
            "Option.TCheckbutton",
            background=[("active", c["accent_soft"]), ("focus", c["surface"]),
                        ("disabled", c["surface"])],
            foreground=[("disabled", c["fg_muted"]), ("active", c["accent_active"])],
        )

        # 进度与滚动条
        style.configure(
            "Bar.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["accent_soft"],
            bordercolor=c["accent_soft"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=7,
        )
        style.configure(
            "Vertical.TScrollbar", background=c["fg_secondary"], troughcolor=c["log_bg"],
            bordercolor=c["log_bg"], arrowcolor=c["log_dim"],
        )
        style.configure("Sep.TSeparator", background=c["border"])
        style.configure(
            'Lyrics.Treeview', background=c['surface'], fieldbackground=c['surface'],
            foreground=c['fg'], font=f['body'], rowheight=f['body'].metrics('linespace') + 12,
            borderwidth=0,
        )
        style.configure('Lyrics.Treeview.Heading', font=f['label'], background=c['bg_tint'],
                        foreground=c['fg_secondary'], padding=(7, 6), relief='flat')
        style.map('Lyrics.Treeview', background=[('selected', c['accent_soft'])],
                  foreground=[('selected', c['accent_active'])])
        style.configure('Workspace.TNotebook', background=c['bg'], borderwidth=0)
        style.configure('Workspace.TNotebook.Tab', padding=(18, 8), font=f['label'],
                        background=c['surface_alt'], foreground=c['fg_secondary'])
        style.map('Workspace.TNotebook.Tab',
                  background=[('selected', c['accent_soft']), ('active', c['bg_tint'])],
                  foreground=[('selected', c['accent_active'])])
        self.style = style

    def entry(self, parent: tk.Misc, textvariable: tk.Variable, **kw) -> ttk.Entry:
        return ttk.Entry(parent, textvariable=textvariable, style="Field.TEntry", **kw)

    def combo(self, parent: tk.Misc, textvariable: tk.Variable, **kw) -> ttk.Combobox:
        return ttk.Combobox(parent, textvariable=textvariable, style="Field.TCombobox", **kw)

    def button(self, parent: tk.Misc, text: str, command, kind: str = "secondary", **kw):
        style = {
            "primary": "Primary.TButton", "secondary": "Secondary.TButton",
            "ghost": "Ghost.TButton", "stop": "Stop.TButton",
            "tool": "Tool.TButton", "accent_soft": "AccentSoft.TButton",
        }[kind]
        btn = ttk.Button(parent, text=text, command=command, style=style, **kw)
        btn.configure(cursor="hand2")
        return btn


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """WCAG 相对亮度。"""
    def lum(value: str) -> float:
        value = value.lstrip("#")
        parts = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        parts = [(p / 12.92) if p <= 0.03928 else (((p + 0.055) / 1.055) ** 2.4)
                 for p in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    la, lb = lum(hex_a), lum(hex_b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def check_contrast(verbose: bool = True) -> list[tuple[str, float, bool]]:
    """校验界面实际使用的前景/背景组合。"""
    pairs = [
        ("正文 / 卡片面", COLORS["fg"], COLORS["surface"], 4.5),
        ("次要文字 / 卡片面", COLORS["fg_secondary"], COLORS["surface"], 4.5),
        ("占位文字 / 卡片面", COLORS["fg_muted"], COLORS["surface"], 4.5),
        ("正文 / 窗口底", COLORS["fg"], COLORS["bg"], 4.5),
        ("次要文字 / 窗口底", COLORS["fg_secondary"], COLORS["bg"], 4.5),
        ("主按钮文字 / 强调色", COLORS["fg_on_accent"], COLORS["accent"], 4.5),
        ("柔紫强调按钮 / 浅紫底", COLORS["accent_active"], COLORS["accent_soft"], 4.5),
        ("危险文字 / 卡片面", COLORS["danger"], COLORS["surface"], 4.5),
        ("危险文字 / 危险浅底", COLORS["danger"], COLORS["danger_soft"], 4.5),
        ("成功文字 / 成功浅底", COLORS["success"], COLORS["success_soft"], 4.5),
        ("警告文字 / 警告浅底", COLORS["warning"], COLORS["warning_soft"], 4.5),
        ("日志正文 / 日志底", COLORS["log_fg"], COLORS["log_bg"], 4.5),
        ("日志次要 / 日志底", COLORS["log_dim"], COLORS["log_bg"], 4.5),
        ("日志 info / 日志底", COLORS["log_info"], COLORS["log_bg"], 4.5),
        ("日志 warn / 日志底", COLORS["log_warn"], COLORS["log_bg"], 4.5),
        ("日志 error / 日志底", COLORS["log_error"], COLORS["log_bg"], 4.5),
        ("日志 ok / 日志底", COLORS["log_ok"], COLORS["log_bg"], 4.5),
    ]
    results = []
    for label, fg, bg, need in pairs:
        ratio = contrast_ratio(fg, bg)
        ok = ratio >= need
        results.append((label, ratio, ok))
        if verbose:
            print(f"  [{'OK ' if ok else '不达标'}] {label:<22} {ratio:5.2f}:1  (需 {need})")
    return results


if __name__ == "__main__":
    print("配色对比度自检（WCAG AA）")
    checked = check_contrast()
    failed = [row for row in checked if not row[2]]
    print(f"\n{len(checked) - len(failed)}/{len(checked)} 通过")
    sys.exit(1 if failed else 0)
