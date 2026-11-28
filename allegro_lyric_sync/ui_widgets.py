"""PJSK Lyric Sync 的可复用桌面控件。

组件的“可爱”来自轻柔色块、圆润比例和歌词/节拍语义；任务状态仍然清楚、紧凑且
键盘可达。文件状态使用 Canvas 自绘几何图形，不依赖系统 emoji 字形。
"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from allegro_lyric_sync.ui_theme import COLORS, SPACE, Theme

_BRAND_AVATAR_PNG = Path(__file__).resolve().parents[1] / "assets" / "brand-avatar.png"

# 兼容诊断脚本与旧调用方；实际显示由 StatusMark 的几何图形负责。
STATE_GLYPH = {
    "empty": ("○", COLORS["border_strong"]),
    "ok": ("✓", COLORS["success"]),
    "error": ("✕", COLORS["danger"]),
    "warn": ("!", COLORS["warning"]),
    "loading": ("◌", COLORS["accent"]),
}


class BrandHeader(ttk.Frame):
    """窗口顶端的产品身份：应用图标（缺省时回落到自绘轨道标识）+ 一句话任务说明。"""

    def __init__(self, parent: tk.Misc, theme: Theme) -> None:
        super().__init__(parent, style="Page.TFrame")
        self.columnconfigure(1, weight=1)
        self._brand_image: tk.PhotoImage | None = None

        photo = self._load_brand_icon()
        if photo is not None:
            self._brand_image = photo
            mark_widget: tk.Widget = tk.Label(
                self,
                image=photo,
                background=COLORS["bg"],
                borderwidth=0,
                highlightthickness=0,
                takefocus=0,
            )
            mark_widget.grid(row=0, column=0, rowspan=2, padx=(0, SPACE["md"]), sticky="w")
        else:
            mark = tk.Canvas(
                self, width=56, height=56, background=COLORS["bg"],
                highlightthickness=0, takefocus=0,
            )
            mark.grid(row=0, column=0, rowspan=2, padx=(0, SPACE["md"]), sticky="w")
            # 三条歌词轨道 + 一个播放头。全部是可缩放的 Canvas 几何，不依赖图标字体。
            mark.create_oval(2, 2, 54, 54, fill=COLORS["accent_soft"], outline="")
            mark.create_oval(9, 13, 17, 21, fill=COLORS["pink"], outline="")
            mark.create_line(17, 17, 42, 17, fill=COLORS["pink"], width=3, capstyle="round")
            mark.create_oval(9, 25, 17, 33, fill=COLORS["mint"], outline="")
            mark.create_line(17, 29, 37, 29, fill=COLORS["mint"], width=3, capstyle="round")
            mark.create_oval(9, 37, 17, 45, fill=COLORS["accent"], outline="")
            mark.create_line(17, 41, 44, 41, fill=COLORS["accent"], width=3, capstyle="round")
            mark.create_line(29, 11, 29, 47, fill=COLORS["fg"], width=2)
            mark.create_polygon(29, 11, 35, 15, 29, 19, fill=COLORS["fg"], outline="")

        title_row = ttk.Frame(self, style="Page.TFrame")
        title_row.grid(row=0, column=1, sticky="ew")
        ttk.Label(title_row, text="Allegro Lyric Sync", style="BrandTitle.TLabel").pack(side="left")
        local = tk.Label(
            title_row, text="本地处理 · 不上传", font=theme.fonts["caption"],
            foreground=COLORS["success"], background=COLORS["success_soft"],
            padx=8, pady=3,
        )
        local.pack(side="left", padx=(SPACE["md"], 0), pady=(2, 0))

        ttk.Label(
            self,
            text="by Y.M.Z · 把视频与日文歌词整理成可继续校对的字幕轨道",
            style="BrandSubtitle.TLabel",
        ).grid(row=1, column=1, sticky="nw", pady=(2, 0))

    def _load_brand_icon(self) -> tk.PhotoImage | None:
        if not _BRAND_AVATAR_PNG.is_file():
            return None
        try:
            from PIL import Image, ImageTk

            with Image.open(_BRAND_AVATAR_PNG) as img:
                resized = img.convert("RGBA").resize((56, 56), Image.Resampling.LANCZOS)
            return ImageTk.PhotoImage(resized, master=self)
        except (ImportError, OSError, tk.TclError):
            return None


class StatusMark(ttk.Frame):
    """字段状态标记：形状 + 颜色双通道，不只靠颜色。"""

    def __init__(self, parent: tk.Misc, theme: Theme, **kw) -> None:
        super().__init__(parent, style="Card.TFrame", width=20, height=20, **kw)
        self.pack_propagate(False)
        self.grid_propagate(False)
        self.canvas = tk.Canvas(
            self, width=18, height=18, background=COLORS["surface"],
            highlightthickness=0, takefocus=0,
        )
        self.canvas.place(relx=0.5, rely=0.5, anchor="center")
        self.state_name = "empty"
        self.set("empty")

    def set(self, state: str, tooltip: str = "") -> None:
        self.state_name = state if state in {"empty", "ok", "error", "warn", "loading"} else "empty"
        c = self.canvas
        c.delete("all")
        if self.state_name == "ok":
            color = COLORS["success"]
            c.create_oval(2, 2, 16, 16, fill=COLORS["success_soft"], outline=color, width=1)
            c.create_line(5, 9, 8, 12, 13, 6, fill=color, width=2, capstyle="round", joinstyle="round")
        elif self.state_name == "error":
            color = COLORS["danger"]
            c.create_oval(2, 2, 16, 16, fill=COLORS["danger_soft"], outline=color, width=1)
            c.create_line(6, 6, 12, 12, fill=color, width=2, capstyle="round")
            c.create_line(12, 6, 6, 12, fill=color, width=2, capstyle="round")
        elif self.state_name == "warn":
            color = COLORS["warning"]
            c.create_polygon(9, 2, 16, 15, 2, 15, fill=COLORS["warning_soft"], outline=color)
            c.create_line(9, 6, 9, 10, fill=color, width=2, capstyle="round")
            c.create_oval(8, 12, 10, 14, fill=color, outline="")
        elif self.state_name == "loading":
            color = COLORS["accent"]
            c.create_arc(2, 2, 16, 16, start=30, extent=245, style="arc", outline=color, width=2)
            c.create_oval(12, 3, 15, 6, fill=COLORS["pink"], outline="")
        else:
            c.create_oval(4, 4, 14, 14, fill=COLORS["surface"], outline=COLORS["border_strong"], width=1)
        if tooltip:
            self.canvas.configure(cursor="arrow")


# 向后兼容旧名字；脚本和第三方引用不必一起迁移。
StatusDot = StatusMark


class FieldRow(ttk.Frame):
    """一行输入：标签、状态、输入框、浏览按钮，以及紧邻字段的错误说明。"""

    def __init__(
        self,
        parent: tk.Misc,
        theme: Theme,
        label: str,
        textvariable: tk.Variable,
        on_browse: Callable[[], None] | None = None,
        browse_text: str = "选择…",
        placeholder: str = "",
        width: int = 0,
    ) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.theme = theme
        self.columnconfigure(2, weight=1)

        ttk.Label(self, text=label, style="FieldLabel.TLabel", width=8, anchor="w").grid(
            row=0, column=0, sticky="w", padx=(0, SPACE["xs"])
        )
        self.dot = StatusMark(self, theme)
        self.dot.grid(row=0, column=1, sticky="w", padx=(0, SPACE["sm"]))

        self.var = textvariable
        self.entry = theme.entry(self, textvariable, width=width)
        self.entry.grid(row=0, column=2, sticky="ew")

        self.browse_btn: ttk.Button | None = None
        if on_browse is not None:
            self.browse_btn = theme.button(self, browse_text, on_browse, "secondary", width=7)
            self.browse_btn.grid(row=0, column=3, padx=(SPACE["sm"], 0))

        # 固定一小行给错误，反馈出现时卡片不会上下跳。
        self.error_label = ttk.Label(self, text="", style="FieldError.TLabel", anchor="w")
        self.error_label.grid(row=1, column=2, columnspan=2, sticky="ew", pady=(1, 0))
        self.compact = False

        self.placeholder = placeholder
        self._placeholder_label: tk.Label | None = None
        if placeholder:
            self._install_placeholder()

        self.entry.bind(
            "<FocusIn>",
            lambda _e: self._set_invalid(False) if self.error_label.cget("text") == "" else None,
            add="+",
        )

    def _install_placeholder(self) -> None:
        """把占位画成独立 Label，绝不写进双向绑定的 textvariable。"""
        self._placeholder_label = tk.Label(
            self,
            text=self.placeholder,
            foreground=COLORS["fg_muted"],
            background=COLORS["surface"],
            font=self.theme.fonts["body"],
            anchor="w",
            cursor="xterm",
        )
        self._placeholder_label.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self.var.trace_add("write", lambda *_a: self._sync_placeholder())
        self.entry.bind("<FocusIn>", lambda _e: self._sync_placeholder(), add="+")
        self.entry.bind("<FocusOut>", lambda _e: self._sync_placeholder(), add="+")
        self.entry.bind("<Configure>", lambda _e: self._sync_placeholder(), add="+")
        self._sync_placeholder()

    def _sync_placeholder(self) -> None:
        label = self._placeholder_label
        if label is None:
            return
        try:
            has_focus = self.entry.focus_get() is self.entry
        except (tk.TclError, KeyError):
            has_focus = False
        if self.var.get() or has_focus:
            label.place_forget()
            return
        label.place(
            in_=self.entry, x=9, y=6, relwidth=1.0, relheight=1.0,
            width=-18, height=-12, bordermode="inside",
        )

    def value(self) -> str:
        """真实值只读变量；占位永远不参与业务逻辑。"""
        return self.var.get().strip()

    def _set_invalid(self, invalid: bool) -> None:
        try:
            self.entry.state(["invalid"] if invalid else ["!invalid"])
        except tk.TclError:
            pass

    def set_error(self, message: str) -> None:
        self.error_label.configure(text=message)
        self._sync_error_space()
        self._set_invalid(bool(message))
        self.dot.set("error" if message else ("ok" if self.value() else "empty"))

    def mark_ok(self, text: str = "") -> None:
        self.error_label.configure(text="")
        self._sync_error_space()
        self._set_invalid(False)
        self.dot.set("ok")

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        self._sync_error_space()

    def _sync_error_space(self) -> None:
        if self.compact and not self.error_label.cget('text'):
            self.error_label.grid_remove()
        else:
            self.error_label.grid()

    def mark_empty(self) -> None:
        self.error_label.configure(text="")
        self._sync_error_space()
        self._set_invalid(False)
        self.dot.set("empty")

    def set_drop_active(self, active: bool) -> None:
        """拖动文件悬停时高亮输入面；`alternate` 只作短暂反馈，不改真实状态。"""
        try:
            self.entry.state(["alternate"] if active else ["!alternate"])
            if active:
                self.dot.set("loading")
            elif self.error_label.cget("text"):
                self.dot.set("error")
            else:
                self.dot.set("ok" if self.value() else "empty")
        except tk.TclError:
            pass


class FormatChip(tk.Checkbutton):
    """紧凑的输出格式选择芯片，比四个系统复选框更容易扫读。"""

    def __init__(self, parent: tk.Misc, theme: Theme, text: str, variable: tk.BooleanVar) -> None:
        self.theme = theme
        self.var = variable
        super().__init__(
            parent,
            text=text,
            variable=variable,
            indicatoron=False,
            font=theme.fonts["strong"],
            relief="flat",
            offrelief="flat",
            borderwidth=0,
            highlightthickness=1,
            padx=10,
            pady=5,
            cursor="hand2",
            takefocus=True,
            command=self._sync,
        )
        self.var.trace_add("write", lambda *_a: self._sync())
        self.bind("<FocusIn>", lambda _e: self._sync(True), add="+")
        self.bind("<FocusOut>", lambda _e: self._sync(False), add="+")
        self._sync()

    def _sync(self, focused: bool | None = None) -> None:
        selected = bool(self.var.get())
        bg = COLORS["accent_soft"] if selected else COLORS["surface_alt"]
        fg = COLORS["accent_active"] if selected else COLORS["fg_secondary"]
        active = COLORS["accent_soft_hover"] if selected else COLORS["accent_soft"]
        try:
            is_focused = self.focus_get() is self if focused is None else focused
        except tk.TclError:
            is_focused = False
        self.configure(
            background=bg,
            foreground=fg,
            selectcolor=bg,
            activebackground=active,
            activeforeground=COLORS["accent_active"],
            disabledforeground=COLORS["fg_muted"],
            font=self.theme.fonts["strong"] if selected else self.theme.fonts["body"],
            relief="solid" if selected else "flat",
            borderwidth=1,
            highlightbackground=COLORS["focus_ring"] if is_focused else COLORS["border"],
            highlightcolor=COLORS["focus_ring"],
        )


class LogView(ttk.Frame):
    """只读日志视图；按级别着色，并尊重用户主动向上滚动的位置。"""

    LEVEL_COLORS = {
        "ERROR": "log_error",
        "WARNING": "log_warn",
        "INFO": "log_fg",
        "DEBUG": "log_dim",
        "STEP": "log_info",
        "OK": "log_ok",
    }

    def __init__(self, parent: tk.Misc, theme: Theme, height: int = 16) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.text = tk.Text(
            self,
            height=height,
            wrap="word",
            relief="flat",
            borderwidth=0,
            background=COLORS["log_bg"],
            foreground=COLORS["log_fg"],
            insertbackground=COLORS["log_fg"],
            font=theme.fonts["mono"],
            padx=SPACE["md"],
            pady=SPACE["md"],
            selectbackground=COLORS["accent"],
            selectforeground=COLORS["fg_on_accent"],
            state="disabled",
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=self.scroll.set)

        for level, key in self.LEVEL_COLORS.items():
            self.text.tag_configure(level, foreground=COLORS[key])
        self.text.tag_configure("EMPTY", foreground=COLORS["log_dim"], justify="center", spacing1=14)
        self.show_idle()

    def _at_bottom(self) -> bool:
        try:
            return self.text.yview()[1] >= 0.999
        except tk.TclError:
            return True

    def write(self, message: str, level: str = "INFO") -> None:
        if self.text.tag_ranges('EMPTY'):
            self.clear()
        follow = self._at_bottom()
        self.text.configure(state="normal")
        tag = level if level in self.LEVEL_COLORS else "INFO"
        self.text.insert("end", message + "\n", tag)
        self.text.configure(state="disabled")
        if follow:
            self.text.see("end")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def show_idle(self) -> None:
        self.clear()
        self.text.configure(state="normal")
        self.text.insert("end", "等待开始 · 处理阶段、质量提示和产物路径会出现在这里", "EMPTY")
        self.text.configure(state="disabled")


class Section(ttk.Frame):
    """有柔和色头的结构卡片；颜色仅区分分组，不承载唯一语义。"""

    TONES = {
        "pink": COLORS["pink"],
        "mint": COLORS["mint"],
        "purple": COLORS["accent"],
    }

    def __init__(
        self,
        parent: tk.Misc,
        theme: Theme,
        title: str,
        hint: str = "",
        *,
        tone: str = "purple",
        dark: bool = False,
    ) -> None:
        super().__init__(parent, style="CardShell.TFrame")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        head_style = "LogHeader.TFrame" if dark else "CardHeader.TFrame"
        title_style = "LogTitle.TLabel" if dark else "Section.TLabel"
        hint_style = "LogHint.TLabel" if dark else "SectionHint.TLabel"
        head_bg = COLORS["log_bg"] if dark else COLORS["bg_tint"]
        body_style = "LogHeader.TFrame" if dark else "Card.TFrame"

        head = ttk.Frame(self, style=head_style, padding=(SPACE["md"], SPACE["sm"]))
        head.grid(row=0, column=0, sticky="ew")
        dot = tk.Canvas(
            head, width=10, height=10, background=head_bg,
            highlightthickness=0, takefocus=0,
        )
        dot.create_oval(1, 1, 9, 9, fill=self.TONES.get(tone, COLORS["accent"]), outline="")
        dot.pack(side="left", padx=(0, SPACE["sm"]))
        ttk.Label(head, text=title, style=title_style).pack(side="left")
        if hint:
            ttk.Label(head, text=hint, style=hint_style).pack(
                side="left", padx=(SPACE["sm"], 0)
            )

        self.body = ttk.Frame(self, style=body_style, padding=(SPACE["md"], SPACE["md"]))
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=1)

    def row(self, frame: ttk.Frame) -> None:
        frame.grid(sticky="ew", pady=(0, SPACE["xs"]))
