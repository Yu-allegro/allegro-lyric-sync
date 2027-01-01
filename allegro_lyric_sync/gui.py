"""图形界面 —— 双击 exe 后看到的就是这个窗口。

**设计取向**（依据 skill 的 Operate 模式：用户在完成一个任务，不是被说服）

* 工具该消失在任务里。不做装饰性动效、不引入外部字体、不加营销页式的层次。
* 颜色克制：强调色只用于**主操作、当前选中、焦点环**，不做装饰。
* 每个可交互控件都有 默认/悬停/焦点/按下/禁用 态；主操作额外有 运行中 态。
* 校验错误**内联在字段下方**，不用弹窗 —— 用户要一眼知道是哪个字段。
* 状态不只靠颜色：字段旁的指示器同时改**字形**（○ ✓ ✕ !）和颜色。

**线程模型**：后台线程管理独立的打轴进程，任务结束后回收模型及运行库，日志经
``queue.Queue`` 回到主线程 —— tkinter 不是线程安全的，跨线程直接改控件会随机崩。
主线程用 ``after`` 轮询队列。
"""
from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import BOTH, LEFT, RIGHT, BooleanVar, StringVar, Tk, X, filedialog, ttk

# 让「直接双击运行本文件」和「作为模块运行」都能工作
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# .env 必须在读取任何配置之前加载 —— 理由见 allegro_lyric_sync/env.py 的模块 docstring。
from allegro_lyric_sync.env import load_env  # noqa: E402

load_env()

from allegro_lyric_sync.dragdrop import bind_files, select_drop_path  # noqa: E402
from allegro_lyric_sync.dragdrop import enable as enable_dragdrop  # noqa: E402
from allegro_lyric_sync.lyric_tracks import (  # noqa: E402
    TRACK_LABELS,
    read_track_lines,
    validate_track_lines,
)
from allegro_lyric_sync.pipeline import SyncCancelled, _mms_directory  # noqa: E402
from allegro_lyric_sync.project_actions import ProjectActions  # noqa: E402
from allegro_lyric_sync.project_view import ProjectPreview  # noqa: E402
from allegro_lyric_sync.timeline_view import TimelinePanel  # noqa: E402
from allegro_lyric_sync.ui_theme import COLORS, SPACE, Theme  # noqa: E402
from allegro_lyric_sync.ui_widgets import (  # noqa: E402
    BrandHeader,
    FieldRow,
    FormatChip,
    LogView,
    Section,
)

DEFAULT_TRACKS = "日罗中英"
DEPTH_CHOICES = [
    ("heavy", "完整", "人声分离＋两遍细化"),
    ("fast", "快速", "预览用 · 不分离人声"),
    ("auto", "自动", "按置信度选择深度"),
]

# pipeline 日志里能识别出的阶段 → 给用户看的进度
def pipeline_min_depth(choice: str) -> str | None:
    """把 GUI 选项翻译成 pipeline 契约。

    pipeline 用 ``None`` 表示按 -11.0 阈值自动路由；传字符串 ``"auto"`` 会被视作
    非空的强制值，却又不是 medium/heavy，最终恒走 fast。这个映射不可省略。
    """
    return None if choice == "auto" else choice


STAGE_HINTS: list[tuple[str, str, int]] = [
    ("抽取音轨", "提取音频", 5),
    ("快速对齐歌词", "快速对齐", 15),
    ("分离人声", "分离人声", 20),
    ("separator backend used", "分离人声", 30),
    ("OWSM 对齐歌词", "对齐歌词", 40),
    ("VAD:", "分析人声区间", 55),
    ("细化音节时间", "细化音节时间", 70),
    ("warm model reuse", "对齐歌词", 70),
    ("MMS 日文歌唱时间校准", "MMS 日文歌唱时间校准", 78),
    ("문장 끝 꼬리", "修正句尾", 80),
    ("멜로디 주석", "分析音高", 92),
]


class _QueueLogHandler(logging.Handler):
    """把 logging 记录推进队列，由 UI 线程消费。

    消息形状必须与 ``_pump`` 的契约一致：``("log", (text, level))``。
    级别取自 logging 记录本身，这样阶段日志也能在界面里着色。

    **这里正是「界面永远显示运行中」那个 bug 的一半**：原先发的是
    ``("log", text)``（两元素），而 `_pump` 当时按 ``kind, payload = msg`` 解包
    再 ``level, text = payload``，于是拿到字符串就崩；tkinter 把回调异常打到 stderr
    后继续跑，轮询静默停死。现在生产方与消费方都按同一契约走，且消费方对形状容错。
    """

    def __init__(self, q: queue.Queue[tuple[str, object]]) -> None:
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.levelno >= logging.ERROR:
                level = "ERROR"
            elif record.levelno >= logging.WARNING:
                level = "WARNING"
            else:
                level = "INFO"
            self.q.put(("log", (self.format(record), level)))
        except Exception:  # noqa: BLE001 - 日志失败绝不能影响主流程
            pass


class App(ProjectActions):
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.msgq: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel = threading.Event()
        self.force_cancel = threading.Event()
        self.started_at = 0.0
        self._close_when_finished = False
        self._init_project()

        self.theme = Theme(root)
        self._setup_window()

        # 表单状态
        self.media = StringVar()
        self.lyrics = StringVar()
        self.romaji = StringVar()
        self.zh = StringVar()
        self.en = StringVar()
        self.outdir = StringVar()
        self.tracks = StringVar(value=DEFAULT_TRACKS)
        self.depth = StringVar(value="heavy")
        self.fmt_vars = {
            "srt": BooleanVar(value=True),
            "ass": BooleanVar(value=True),
            "kass": BooleanVar(value=False),
            "lrc": BooleanVar(value=False),
            "elrc": BooleanVar(value=False),
            "json": BooleanVar(value=False),
        }
        self.open_when_done = BooleanVar(value=True)
        self.spectral_snap = BooleanVar(value=False)
        self.qwen_rescue = BooleanVar(value=True)
        self.mms_enabled = BooleanVar(value=True)
        self.mms_unavailable = BooleanVar(value=False)

        self._build()
        self.dragdrop_enabled = self._setup_dragdrop()
        self._sync_drop_hint()
        # 先让 Tk 算出内容的真实需求尺寸，再据此定窗口 —— 顺序不能反。
        self.root.update_idletasks()
        self._fit_window(self.root.winfo_reqwidth(), self.root.winfo_reqheight())
        self._bind_keys()
        self._watch_project()
        self.root.after(120, self._pump)

    # ---------------------------------------------------------------- 窗口
    def _setup_window(self) -> None:
        self.root.title("Allegro Lyric Sync · 歌词打轴工作台")
        self.root.configure(background=COLORS["bg"])
        self.root.minsize(900, 640)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        try:
            icon = Path(__file__).resolve().parents[1] / "assets" / "allegro-lyric-sync.ico"
            if icon.is_file():
                # `default=` 只给窗口类设图标，root 自己拿不到 WM_SETICON，
                # 任务栏会回落到 python.exe 的图标；对 root 再设一次才算数。
                self.root.iconbitmap(default=str(icon))
                self.root.iconbitmap(str(icon))
        except tk.TclError:
            pass

    def _fit_window(self, needed_w: int, needed_h: int) -> None:
        """给双栏素材留足宽度，把可伸缩空间交给当前工作页。"""
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        avail_w = max(sw - 64, 760)
        avail_h = max(sh - 96, 640)
        w = min(max(needed_w + 24, 940), avail_w)
        h = min(max(needed_h, 700), avail_h)
        self.root.minsize(min(900, w), min(640, h))
        x = max((sw - w) // 2, 0)
        y = max((sh - h) // 4, 0)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _rewrap_hint(self, event: tk.Event) -> None:
        width = max(event.width - 4, 160)
        try:
            current = int(float(self.hint_wrap.cget("wraplength") or 0))
        except (TypeError, ValueError, tk.TclError):
            current = 0
        if current != width:
            self.hint_wrap.configure(wraplength=width)

    def _bind_keys(self) -> None:
        self.root.bind("<Control-Return>", lambda _e: self._primary_action())
        self.root.bind("<Escape>", lambda _e: self._request_cancel())

    # ---------------------------------------------------------------- 组装
    def _build(self) -> None:
        outer = ttk.Frame(self.root, style="Page.TFrame", padding=(SPACE["xl"], SPACE["lg"]))
        outer.pack(fill=BOTH, expand=True)
        outer.columnconfigure(0, weight=1, uniform="cards")
        outer.columnconfigure(1, weight=1, uniform="cards")
        outer.rowconfigure(1, weight=1)

        header = ttk.Frame(outer, style='Page.TFrame')
        header.grid(row=0, column=0, columnspan=2, sticky='ew', pady=(0, SPACE['sm']))
        BrandHeader(header, self.theme).pack(fill=X)
        projects = ttk.Frame(header, style='Page.TFrame')
        projects.pack(fill=X, pady=(8, 0))
        self.project_open_btn = self.theme.button(projects, '打开工程', self._open_project, 'ghost')
        self.project_open_btn.pack(side=LEFT)
        self.project_save_btn = self.theme.button(projects, '保存工程', self._save_project, 'ghost')
        self.project_save_btn.pack(side=LEFT)
        self.project_save_as_btn = self.theme.button(projects, '另存为…', lambda: self._save_project(True), 'ghost')
        self.project_save_as_btn.pack(side=LEFT)
        self.project_label = ttk.Label(projects, text='未命名工程', style='Hint.TLabel', width=20)
        self.project_label.pack(side=LEFT, padx=12, fill=X, expand=True)
        self.project_new_btn = self.theme.button(projects, '新建工程', self._new_project, 'ghost')
        self.project_new_btn.pack(side=RIGHT)

        self.workspace_tabs = ttk.Notebook(outer, style='Workspace.TNotebook')
        self.workspace_tabs.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=(0, 10))
        self.material_page = ttk.Frame(self.workspace_tabs, style='Page.TFrame', padding=(0, 10, 0, 0))
        self.material_page.columnconfigure(0, weight=1, uniform='cards')
        self.material_page.columnconfigure(1, weight=1, uniform='cards')
        self.material_page.rowconfigure(0, weight=1)
        self.preview_page = ttk.Frame(self.workspace_tabs, style='Page.TFrame', padding=(0, 10, 0, 0))
        self.preview_page.columnconfigure(0, weight=1)
        self.preview_page.rowconfigure(0, weight=0)
        self.preview_page.rowconfigure(1, weight=1)
        self.workspace_tabs.add(self.material_page, text='素材与输出')
        self.workspace_tabs.add(self.preview_page, text='核对与调轴')

        # 左卡：输入素材
        src = Section(self.material_page, self.theme, "素材轨道", "日文对齐 · 罗中英可分别导入", tone="pink")
        self.source_card = src
        src.grid(row=0, column=0, sticky="nsew", padx=(0, SPACE["sm"]))
        self.f_media = FieldRow(src.body, self.theme, "视频文件", self.media,
                                self._pick_media, "选择…")
        self.f_lyrics = FieldRow(src.body, self.theme, "日文歌词*", self.lyrics,
                                 lambda: self._pick_track("ja"), "选择…")
        self.f_romaji = FieldRow(
            src.body, self.theme, "手工罗马音", self.romaji,
            lambda: self._pick_track("romaji"), "选择…", placeholder="可选 · 覆盖自动罗马音",
        )
        self.f_zh = FieldRow(
            src.body, self.theme, "中文字幕", self.zh,
            lambda: self._pick_track("zh"), "选择…", placeholder="可选 · 一行对应一行",
        )
        self.f_en = FieldRow(
            src.body, self.theme, "英文字幕", self.en,
            lambda: self._pick_track("en"), "选择…", placeholder="可选 · 一行对应一行",
        )
        for field in (self.f_media, self.f_lyrics, self.f_romaji, self.f_zh, self.f_en):
            field.set_compact(True)
            field.pack(fill=X, pady=(0, SPACE["xs"]))
        self.hint_wrap = ttk.Label(
            src.body,
            text="",
            style="CardHint.TLabel",
            justify="left",
        )
        self.hint_wrap.pack(fill=X, pady=(SPACE["xs"], 0))
        src.body.bind("<Configure>", self._rewrap_hint, add="+")

        # 右卡：输出方案
        opt = Section(self.material_page, self.theme, "输出方案", "轨道 · 精度 · 格式", tone="mint")
        self.options_card = opt
        opt.grid(row=0, column=1, sticky="nsew", padx=(SPACE["sm"], 0))

        row1 = ttk.Frame(opt.body, style="Card.TFrame")
        row1.pack(fill=X, pady=(0, SPACE["xs"]))
        ttk.Label(row1, text="字幕轨道", style="FieldLabel.TLabel", width=8).pack(side=LEFT)
        self.tracks_entry = self.theme.entry(row1, self.tracks, width=10)
        self.tracks_entry.pack(side=LEFT, padx=(SPACE["sm"], SPACE["sm"]))
        ttk.Label(row1, text="例：日中 / 日罗中英", style="CardHint.TLabel").pack(side=LEFT)
        self.tracks_hint = ttk.Label(opt.body, text="", style="FieldError.TLabel", anchor="w")
        self.tracks_hint.pack(fill=X, padx=(76, 0))

        row2 = ttk.Frame(opt.body, style="Card.TFrame")
        row2.pack(fill=X, pady=(SPACE["xs"], SPACE["xs"]))
        ttk.Label(row2, text="对齐深度", style="FieldLabel.TLabel", width=8).pack(side=LEFT)
        self.depth_combo = self.theme.combo(
            row2, self.depth, width=7, state="readonly",
            values=[label for _key, label, _description in DEPTH_CHOICES],
        )
        self.depth_combo.pack(side=LEFT, padx=(SPACE["sm"], SPACE["sm"]))
        self.depth_combo.set("完整")
        self._depth_by_label = {label: key for key, label, _description in DEPTH_CHOICES}
        self._depth_desc = {label: description for _key, label, description in DEPTH_CHOICES}
        self.depth_combo.bind("<<ComboboxSelected>>", lambda _event: self._sync_depth_hint())
        self.depth_hint = ttk.Label(row2, text="", style="CardHint.TLabel")
        self.depth_hint.pack(side=LEFT)
        self._sync_depth_hint()

        row3 = ttk.Frame(opt.body, style="Card.TFrame")
        row3.pack(fill=X, pady=(SPACE["xs"], 0))
        ttk.Label(row3, text="输出格式", style="FieldLabel.TLabel", width=8).pack(side=LEFT)
        self.format_chips: list[FormatChip] = []
        for key in self.fmt_vars:
            label = {"kass": "K-ASS", "elrc": "E-LRC"}.get(key, key.upper())
            chip = FormatChip(row3, self.theme, label, self.fmt_vars[key])
            chip.pack(side=LEFT, padx=(SPACE["sm"], 0))
            self.format_chips.append(chip)
        self.formats_hint = ttk.Label(opt.body, text="", style="FieldError.TLabel", anchor="w")
        self.formats_hint.pack(fill=X, padx=(76, 0))

        self.f_outdir = FieldRow(
            opt.body, self.theme, "输出目录", self.outdir,
            self._pick_outdir, "选择…", placeholder="留空则与视频同目录",
        )
        self.f_outdir.pack(fill=X, pady=(SPACE["sm"], 0))
        self.f_outdir.set_compact(True)
        self.open_when_done_check = ttk.Checkbutton(
            opt.body, text="完成后打开输出目录", variable=self.open_when_done,
            style="Option.TCheckbutton", cursor="hand2",
        )
        self.open_when_done_check.pack(anchor="w", pady=(SPACE["xs"], 0))
        self.spectral_snap_check = ttk.Checkbutton(
            opt.body, text="字级声谱吸附（实验性：微调逐字边界）", variable=self.spectral_snap,
            style="Option.TCheckbutton", cursor="hand2",
        )
        self.spectral_snap_check.pack(anchor="w", pady=(SPACE["xs"], 0))
        self.qwen_rescue_check = ttk.Checkbutton(
            opt.body, text="低置信行自动用 Qwen3 兜底", variable=self.qwen_rescue,
            style="Option.TCheckbutton", cursor="hand2",
        )
        self.qwen_rescue_check.pack(anchor="w", pady=(SPACE["xs"], 0))
        self.mms_check = ttk.Checkbutton(opt.body, style="Option.TCheckbutton")
        self.mms_check.pack(anchor="w", pady=(SPACE["xs"], 0))
        self._sync_mms_check()

        # 操作、真实阶段进度、日志
        act = ttk.Frame(outer, style="Page.TFrame")
        act.grid(row=2, column=0, columnspan=2, sticky="nsew")
        act.columnconfigure(0, weight=1)

        bar = ttk.Frame(act, style="Page.TFrame")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        self.run_btn = self.theme.button(bar, "开始打轴  Ctrl+Enter", self._primary_action, "primary")
        self.run_btn.pack(side=LEFT)
        self.stop_btn = self.theme.button(bar, "停止", self._request_cancel, "stop")
        self.stop_btn.pack(side=LEFT, padx=(SPACE["sm"], 0))
        self.stop_btn.state(["disabled"])
        self.realign_btn = self.theme.button(bar, '重新打轴', self._start, 'ghost')
        self.realign_btn.pack(side=LEFT, padx=(SPACE['sm'], 0))
        self.realign_btn.state(['disabled'])
        self.open_btn = self.theme.button(bar, "打开输出目录", self._open_outdir, "ghost")
        self.open_btn.pack(side=LEFT, padx=(SPACE["sm"], 0))
        self.open_btn.state(["disabled"])
        self.status = tk.Label(
            bar, text="就绪", font=self.theme.fonts["strong"],
            foreground=COLORS["success"], background=COLORS["success_soft"],
            padx=10, pady=4,
        )
        self.status.pack(side=RIGHT)

        prog = ttk.Frame(act, style="Page.TFrame")
        prog.grid(row=1, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        prog.columnconfigure(1, weight=1)
        self.stage_label = ttk.Label(prog, text="等待开始", style="Status.TLabel", width=14, anchor="w")
        self.stage_label.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(
            prog, mode="determinate", maximum=100, style="Bar.Horizontal.TProgressbar",
        )
        self.progress.grid(row=0, column=1, sticky="ew", padx=(SPACE["sm"], SPACE["sm"]))
        self.elapsed_label = ttk.Label(prog, text="", style="Status.TLabel", width=7, anchor="e")
        self.elapsed_label.grid(row=0, column=2, sticky="e")

        self.timeline = TimelinePanel(
            self.preview_page,
            self.theme,
            on_select=self._on_timeline_select,
            on_commit_timing=self._apply_timing_change,
            on_fill_selected_gaps=self._fill_selected_gaps,
            on_open_gap_fill=self._open_gap_fill,
            on_open_shift=self._open_shift_timing,
            on_undo=self._undo_timing,
            on_redo=self._redo_timing,
        )
        self.timeline.grid(row=0, column=0, sticky='ew', pady=(0, SPACE['sm']))
        self.timeline.grid_remove()
        self.preview = ProjectPreview(
            self.preview_page, self.theme, self._edit_row, on_select=self._on_table_select
        )
        self.preview.grid(row=1, column=0, sticky='nsew')
        details = ttk.Frame(act, style='Page.TFrame')
        details.grid(row=3, column=0, sticky='ew', pady=(4, 0))
        self.check_btn = self.theme.button(details, '检查素材', self._check_inputs, 'ghost')
        self.check_btn.pack(side=LEFT)
        self.reload_btn = self.theme.button(details, '重新读取文件', self._reload_inputs, 'ghost')
        self.reload_btn.pack(side=LEFT)
        self.project_note = ttk.Label(details, text='', style='Hint.TLabel', width=1)
        self.project_note.pack(side=LEFT, padx=8, fill=X, expand=True)
        self.log_toggle = self.theme.button(details, '展开详细日志', self._toggle_logs, 'ghost')
        self.log_toggle.pack(side=RIGHT)
        self.log_host = ttk.Frame(act, style='Page.TFrame', height=120)
        self.log_host.grid(row=4, column=0, sticky='ew')
        self.log_host.grid_propagate(False)
        self.log_host.columnconfigure(0, weight=1)
        self.log_host.rowconfigure(0, weight=1)
        self.log = LogView(self.log_host, self.theme, height=3)
        self.log.grid(row=0, column=0, sticky='nsew')
        self.log_host.grid_remove()

    def _sync_depth_hint(self) -> None:
        label = self.depth_combo.get()
        self.depth_hint.configure(text=self._depth_desc.get(label, ""))
        if hasattr(self, "mms_check"):
            self._sync_mms_check()

    def _sync_mms_check(self, enabled: bool = True) -> None:
        reason = ""
        if self._depth_by_label.get(self.depth_combo.get()) == "fast":
            reason = "快速模式跳过"
        elif os.getenv("ALLEGRO_MMS_MODEL_DIR", "").strip().lower() in {"off", "0"}:
            reason = "环境配置已关闭"
        elif not _mms_directory():
            reason = "未找到完整权重"
        self.mms_check.configure(
            text=f"MMS 日文歌唱时间校准（{reason or '已检测到模型，需 CUDA'}）",
            variable=self.mms_unavailable if reason else self.mms_enabled,
        )
        self.mms_check.state(["!disabled" if enabled and not reason else "disabled"])

    def _set_status(self, text: str, state: str = "idle") -> None:
        palette = {
            "idle": (COLORS["success"], COLORS["success_soft"]),
            "running": (COLORS["accent_active"], COLORS["accent_soft"]),
            "warning": (COLORS["warning"], COLORS["warning_soft"]),
            "error": (COLORS["danger"], COLORS["danger_soft"]),
            "success": (COLORS["success"], COLORS["success_soft"]),
        }
        fg, bg = palette.get(state, palette["idle"])
        self.status.configure(text=text, foreground=fg, background=bg)

    def _set_form_enabled(self, enabled: bool) -> None:
        state = "!disabled" if enabled else "disabled"
        for field in (self.f_media, self.f_lyrics, self.f_romaji, self.f_zh, self.f_en, self.f_outdir):
            field.entry.state([state])
            if field.browse_btn is not None:
                field.browse_btn.state([state])
        self.tracks_entry.state([state])
        self.depth_combo.state(["!disabled", "readonly"] if enabled else ["disabled"])
        self.open_when_done_check.state([state])
        self.spectral_snap_check.state([state])
        self.qwen_rescue_check.state([state])
        self._sync_mms_check(enabled)
        for chip in self.format_chips:
            chip.configure(
                state="normal" if enabled else "disabled",
                cursor="hand2" if enabled else "arrow",
                takefocus=True if enabled else False,
            )
        self._project_controls_enabled(enabled)

    # ---------------------------------------------------------------- 拖放 / 文件选择
    def _sync_drop_hint(self) -> None:
        if getattr(self, "dragdrop_enabled", False):
            text = "支持拖入 .txt。日文必填，其余可选；各条目与日文逐行对应。"
        else:
            text = "日文用于对齐；手工罗马音、中文、英文可分别选择 .txt，并逐行对应。"
        self.hint_wrap.configure(text=text)

    def _setup_dragdrop(self) -> bool:
        if not enable_dragdrop(self.root):
            return False
        targets = (
            ("media", self.f_media, self.media),
            ("lyrics", self.f_lyrics, self.lyrics),
            ("lyrics", self.f_romaji, self.romaji),
            ("lyrics", self.f_zh, self.zh),
            ("lyrics", self.f_en, self.en),
            ("outdir", self.f_outdir, self.outdir),
        )
        try:
            for kind, field, variable in targets:
                def accept(paths: tuple[str, ...], *, k=kind, f=field, v=variable) -> bool:
                    if self.worker and self.worker.is_alive():
                        self._set_status("任务运行中，暂不能替换素材", "warning")
                        return False
                    path, error = select_drop_path(k, paths)
                    if path is None:
                        f.set_error(error)
                        return False
                    v.set(str(path))
                    f.mark_ok()
                    if k == "media" and not self.f_outdir.value():
                        self.outdir.set(str(path.parent))
                        self.f_outdir.mark_ok()
                    return True

                widgets = [field, field.entry]
                if field._placeholder_label is not None:
                    widgets.append(field._placeholder_label)
                for widget in widgets:
                    bind_files(
                        self.root,
                        widget,
                        accept,
                        on_enter=lambda f=field: f.set_drop_active(True),
                        on_leave=lambda f=field: f.set_drop_active(False),
                    )
            return True
        except (AttributeError, OSError, RuntimeError, tk.TclError):
            return False

    def _pick_media(self) -> None:
        path = filedialog.askopenfilename(
            title="选择视频或音频",
            filetypes=[("视频 / 音频", "*.mp4 *.mkv *.mov *.wav *.m4a *.flac *.mp3"),
                       ("全部文件", "*.*")],
        )
        if path:
            self.media.set(path)
            if not self.f_outdir.value():
                self.outdir.set(str(Path(path).parent))
            self.f_media.mark_ok()

    def _pick_track(self, key: str) -> None:
        """选择一条纯文本轨道；日文对齐与三个输出轨道共用稳定的读取规则。"""
        labels = {
            "ja": "日文歌词（必填，用于对齐）",
            "romaji": "手工罗马音（可选，覆盖自动罗马音）",
            "zh": "中文字幕（可选）",
            "en": "英文字幕（可选）",
        }
        fields = {"ja": self.f_lyrics, "romaji": self.f_romaji, "zh": self.f_zh, "en": self.f_en}
        variables = {"ja": self.lyrics, "romaji": self.romaji, "zh": self.zh, "en": self.en}
        path = filedialog.askopenfilename(
            title=f"选择{labels[key]} · 一行对应一句",
            filetypes=[("纯文本轨道", "*.txt"), ("全部文件", "*.*")],
        )
        if path:
            variables[key].set(path)
            fields[key].mark_ok()

    def _pick_outdir(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.outdir.set(path)
            self.f_outdir.mark_ok()

    def _open_outdir(self, path: str | None = None) -> None:
        target = path or self.outdir.get().strip() or str(Path(self.media.get()).parent)
        if target and Path(target).is_dir():
            try:
                import os

                os.startfile(target)  # noqa: S606 - Windows 专用
            except Exception as exc:  # noqa: BLE001
                self.log.write(f"打不开目录：{exc}", "WARNING")

    # ---------------------------------------------------------------- 校验
    def _validate(self) -> bool:
        """内联校验 —— 错误挂在字段下方，不用弹窗。

        文案遵循「说清问题 + 怎么改」，而不是只说「无效」。
        """
        ok = True
        self.f_media.set_error("")
        self.f_lyrics.set_error("")
        self.f_romaji.set_error("")
        self.f_zh.set_error("")
        self.f_en.set_error("")
        self.f_outdir.set_error("")
        self.tracks_hint.configure(text="")
        self.formats_hint.configure(text="")

        media = self.f_media.value()
        if not media:
            self.f_media.set_error("请选择一个视频文件（mp4 / mkv / wav…）")
            ok = False
        elif not Path(media).is_file():
            self.f_media.set_error("找不到视频文件，请重新选择")
            ok = False
        else:
            self.f_media.mark_ok()

        lyrics = self.f_lyrics.value()
        if not lyrics:
            self.f_lyrics.set_error("请选择日文歌词文本，一行一句")
            ok = False
        elif not Path(lyrics).is_file():
            self.f_lyrics.set_error("找不到歌词文件，请重新选择")
            ok = False
        elif Path(lyrics).suffix.lower() != ".txt":
            self.f_lyrics.set_error("歌词请使用纯文本 .txt（LRC 时间标签会干扰对齐）")
            ok = False
        else:
            self.f_lyrics.mark_ok()

        track_fields = {
            "romaji": (self.f_romaji, self.romaji),
            "zh": (self.f_zh, self.zh),
            "en": (self.f_en, self.en),
        }
        for _key, (field, _variable) in track_fields.items():
            source = field.value()
            if not source:
                field.mark_empty()
            elif not Path(source).is_file():
                field.set_error("找不到轨道文件，请重新选择或留空")
                ok = False
            elif Path(source).suffix.lower() != ".txt":
                field.set_error("轨道请使用纯文本 .txt（一行对应一句）")
                ok = False
            else:
                field.mark_ok()

        # 在开始模型任务前检查有效行数，绝不让错位悄悄流到成片字幕。
        if lyrics and Path(lyrics).is_file() and Path(lyrics).suffix.lower() == ".txt":
            try:
                japanese_lines = read_track_lines(lyrics)
                if not japanese_lines:
                    self.f_lyrics.set_error("日文歌词里没有有效行，请一行写一句")
                    ok = False
            except (OSError, UnicodeError, ValueError) as exc:
                self.f_lyrics.set_error(f"读取日文歌词失败：{exc}")
                japanese_lines = []
                ok = False
            uploaded: dict[str, list[str] | None] = {}
            for key, (field, variable) in track_fields.items():
                source = variable.get().strip()
                if not source or not Path(source).is_file() or Path(source).suffix.lower() != ".txt":
                    uploaded[key] = None
                    continue
                try:
                    uploaded[key] = read_track_lines(source)
                except (OSError, UnicodeError, ValueError) as exc:
                    field.set_error(f"读取轨道失败：{exc}")
                    uploaded[key] = None
                    ok = False
            for key, lines in uploaded.items():
                for message in validate_track_lines(japanese_lines, {key: lines}):
                    track_fields[key][0].set_error(message)
                    ok = False

        outdir = self.f_outdir.value()
        if outdir and not Path(outdir).is_dir():
            self.f_outdir.set_error("目录不存在，请重新选择或留空")
            ok = False
        elif outdir:
            self.f_outdir.mark_ok()
        else:
            self.f_outdir.mark_empty()

        # 轨道写法自检 —— 早报比跑到一半才失败好
        spec = self.tracks.get().strip()
        try:
            from allegro_lyric_sync.caption_out import parse_tracks

            parse_tracks(spec)
        except Exception as exc:  # noqa: BLE001
            self.tracks_hint.configure(text=str(exc))
            ok = False

        if not any(v.get() for v in self.fmt_vars.values()):
            self.formats_hint.configure(text="至少选择一种输出格式")
            ok = False
        return ok

    # ---------------------------------------------------------------- 运行
    def _start(self) -> None:
        if self._busy() or (self.worker and self.worker.is_alive()):
            return
        try:
            self.project = self._capture_project()
        except (OSError, UnicodeError, ValueError):
            self._validate()
            return
        if not self.project.texts['ja'] or not Path(self.project.paths['media']).is_file():
            self._validate()
            self._set_status("请检查输入", "warning")
            # 把焦点给第一个出错的字段；轨道/格式错误则焦点落到对应控件。
            for field in (self.f_media, self.f_lyrics, self.f_romaji, self.f_zh, self.f_en, self.f_outdir):
                if field.error_label.cget("text"):
                    field.entry.focus_set()
                    break
            else:
                if self.tracks_hint.cget("text"):
                    self.tracks_entry.focus_set()
                elif self.formats_hint.cget("text") and self.format_chips:
                    self.format_chips[0].focus_set()
            return

        try:
            from allegro_lyric_sync.caption_out import parse_tracks

            if errors := self.project.text_errors():
                raise ValueError('；'.join(errors))
            parse_tracks(self.project.tracks)
            if not self._confirm_export(self.project):
                return
        except (OSError, ValueError) as exc:
            self._project_error('请检查素材与输出', exc)
            return

        self.log.clear()
        self.cancel.clear()
        self.force_cancel.clear()
        self._close_when_finished = False
        self._job_active = True
        self._set_form_enabled(False)
        self.run_btn.state(["disabled"])
        self.run_btn.configure(text="正在打轴…")
        self.stop_btn.state(["!disabled"])
        self.stop_btn.configure(text="完成当前步骤后停止")
        self.open_btn.state(["disabled"])
        self._set_status("运行中", "running")
        self.progress.configure(value=0)
        self.stage_label.configure(text="准备素材")
        self.started_at = time.monotonic()

        args = {
            "media": self.f_media.value(),
            "lyrics": self.f_lyrics.value(),
            "romaji": self.f_romaji.value() or None,
            "zh": self.f_zh.value() or None,
            "en": self.f_en.value() or None,
            "outdir": self.f_outdir.value() or str(Path(self.f_media.value()).parent),
            "tracks": self.tracks.get().strip() or DEFAULT_TRACKS,
            "depth": pipeline_min_depth(
                self._depth_by_label.get(self.depth_combo.get(), "heavy")
            ),
            "formats": [k for k, v in self.fmt_vars.items() if v.get()],
            "spectral_snap": bool(self.spectral_snap.get()),
            "qwen_rescue": bool(self.qwen_rescue.get()),
            "mms_enabled": bool(self.mms_enabled.get()),
            "project": self.project.clone(),
        }
        self.worker = threading.Thread(target=self._run_worker, args=(args,), daemon=True)
        self.worker.start()

    def _request_cancel(self) -> None:
        if not (self.worker and self.worker.is_alive()):
            if hasattr(self, "timeline"):
                self.timeline.stop_playback()
            return
        if not self.cancel.is_set():
            self.cancel.set()
            self._set_status("等待安全停止", "warning")
            self.stage_label.configure(text="当前步骤结束后停止（再点可强制中止）")
            self.stop_btn.configure(text="立即强制中止")
            self.log.write(
                "已请求停止；可等待当前步骤结束，或再次点击「立即强制中止」立即终止子进程",
                "WARNING",
            )
        elif not self.force_cancel.is_set():
            self.force_cancel.set()
            self._set_status("正在强制中止", "warning")
            self.stage_label.configure(text="正在终止打轴子进程…")
            self.stop_btn.configure(text="正在中止…")
            self.stop_btn.state(["disabled"])
            self.log.write("已请求立即强制中止；正在终止打轴子进程树", "WARNING")

    def _on_close(self) -> None:
        if not self._busy() and not (self.worker and self.worker.is_alive()):
            if self._confirm_discard():
                if hasattr(self, "timeline"):
                    self.timeline.close_audio()
                self.root.destroy()
            return
        from tkinter import messagebox

        close = messagebox.askyesno(
            "任务仍在运行",
            "当前模型步骤无法安全强制结束。\n\n"
            "选择“是”会请求安全停止，并在该步骤结束后自动关闭窗口；"
            "选择“否”返回工作台。",
            parent=self.root,
        )
        if close:
            self._close_when_finished = True
            self._request_cancel()

    def _run_worker(self, a: dict) -> None:
        """后台线程 —— 只与队列交互，绝不碰控件。"""
        handler = _QueueLogHandler(self.msgq)
        handler.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
        root_log = logging.getLogger()
        old_level = root_log.level
        root_log.setLevel(logging.INFO)
        root_log.addHandler(handler)
        try:
            from allegro_lyric_sync.caption_out import parse_tracks
            from allegro_lyric_sync.job_process import sync_file_isolated
            from allegro_lyric_sync.project import LyricProject, export_project, media_identity

            project = a.get("project")
            if project is None:  # Also supports the headless GUI profiling entry.
                project = LyricProject()
                project.paths = {k: a.get(k) or '' for k in project.paths}
                project.texts = dict(
                    ja=read_track_lines(a["lyrics"]),
                    **{k: read_track_lines(a[k]) if a.get(k) else None for k in ("romaji", "zh", "en")},
                )
                project.tracks, project.formats, project.outdir = a['tracks'], a['formats'], a['outdir']
            texts = project.texts['ja']
            manual_tracks = {k: project.texts[k] for k in ('romaji', 'zh', 'en')}
            track_errors = validate_track_lines(texts, manual_tracks)
            if track_errors:
                raise ValueError("；".join(track_errors))
            tracks = parse_tracks(a["tracks"])

            self.msgq.put(("log", (f"视频   {a['media']}", "INFO")))
            self.msgq.put(("log", (f"歌词   {len(texts)} 行", "INFO")))
            for key, lines in manual_tracks.items():
                if lines is not None:
                    self.msgq.put(("log", (f"{TRACK_LABELS[key]}   {len(lines)} 行（手工覆盖）", "INFO")))
            self.msgq.put(("log", (f"轨道   {' / '.join(tracks)}      格式   {', '.join(a['formats'])}", "INFO")))
            self.msgq.put(("log", ("", "INFO")))

            original_media = media_identity(project.paths['media'])
            force_cancel = getattr(self, "force_cancel", None)
            outcome = sync_file_isolated(
                project.paths['media'],
                texts,
                language="ja",
                min_depth=a["depth"],
                with_melody=True,
                spectral_snap=bool(a.get("spectral_snap", False)),
                qwen_rescue=bool(a.get("qwen_rescue", True)),
                mms_enabled=bool(a.get("mms_enabled", True)),
                cancel_check=self.cancel.is_set,
                force_cancel_check=force_cancel.is_set if force_cancel is not None else None,
            )
            if self.cancel.is_set():
                raise SyncCancelled("已请求停止")
            if media_identity(project.paths['media']) != original_media:
                raise ValueError('打轴期间视频文件发生变化，请重新选择素材并打轴')

            project.accept_alignment(outcome)
            # Keep the computed timeline even if a later disk write fails.
            self.msgq.put(("result", project.clone()))
            blocks = project.blocks()
            written = export_project(project, self.cancel.is_set)
            outdir = written[0].parent

            confs = [
                s["confidence"] for s in outcome.segments
                if s.get("confidence") is not None
            ]
            low = sum(1 for c in confs if c < 0.01)
            self.msgq.put(("log", ("", "INFO")))
            self.msgq.put(("log", (f"完成 · {len(blocks)} 个字幕块", "OK")))
            self.msgq.put(("log", (f"  深度   {outcome.depth}      引擎   {outcome.engine}", "INFO")))
            if outcome.quality_score is not None:
                self.msgq.put(("log", (f"  质量分 {outcome.quality_score:.4f}", "INFO")))
            if confs:
                note = "   ← 建议重点校对" if low else ""
                self.msgq.put(("log", (f"  低置信 {low}/{len(confs)} 行{note}", "INFO")))
            snap_info = outcome.routing.get("spectral_snap")
            if isinstance(snap_info, dict):
                self.msgq.put((
                    "log",
                    (
                        f"  声谱吸附 {snap_info.get('snapped_boundaries', 0)}/{snap_info.get('total_boundaries', 0)} "
                        f"边界（均移 {snap_info.get('mean_shift_ms', 0.0):.1f}ms）",
                        "INFO",
                    ),
                ))
            qwen_info = outcome.routing.get("qwen_rescue")
            if isinstance(qwen_info, dict) and qwen_info.get("rescued_lines", 0) > 0:
                self.msgq.put((
                    "log",
                    (
                        f"  Qwen3兜底 修正 {qwen_info.get('rescued_lines', 0)}/{qwen_info.get('candidate_lines', 0)} 行",
                        "INFO",
                    ),
                ))
            for p in written:
                self.msgq.put(("log", (f"  已写出 {p}", "INFO")))
            self.msgq.put(("done", str(outdir)))
        except SyncCancelled:
            self.msgq.put(("log", ("已在安全阶段停止；没有继续写出字幕", "WARNING")))
            self.msgq.put(("cancelled", "已停止"))
        except Exception as exc:  # noqa: BLE001 - 任何失败都要在界面上看得见
            self.msgq.put(("log", ("", "INFO")))
            self.msgq.put(("log", (f"失败  {exc}", "ERROR")))
            self.msgq.put(("log", (traceback.format_exc(), "DEBUG")))
            self.msgq.put(("fail", str(exc)))
        finally:
            root_log.removeHandler(handler)
            root_log.setLevel(old_level)

    # ---------------------------------------------------------------- 主线程轮询
    #
    # 队列消息形状：``(kind, payload)``，``log`` 的 payload 是 ``(text, level)``。
    # 生产方见 ``_run_worker`` / ``_QueueLogHandler``。
    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.msgq.get_nowait()
                if kind == "log":
                    # payload 是 (text, level)。**不要再往队列里塞第三种形状**：
                    # 曾经生产方发三元组 (kind, text, level) 而这里按两元组解包，
                    # tkinter 把回调异常打到 stderr 后继续跑，于是轮询静默停死、
                    # 日志区空着、界面永远显示「运行中」（用户实测报的 bug）。
                    if isinstance(payload, tuple):
                        text, level = payload[0], (payload[1] if len(payload) > 1 else "INFO")
                    else:
                        text, level = payload, "INFO"
                    self.log.write(text, level)
                    self._advance_stage(text)
                elif kind == "result":
                    self._timing_history.clear()
                    self._timing_note = ""
                    self.project = payload
                    self.project_dirty = True
                    self._render_project()
                    self.timeline.load_media_async(self.project.paths["media"])
                elif kind == "done":
                    self._finish("完成", ok=True)
                    if self.open_when_done.get() and not self._close_when_finished:
                        self._open_outdir(payload)
                elif kind == "fail":
                    self._finish("失败", ok=False)
                    self._toggle_logs(True)
                elif kind == "cancelled":
                    self._finish("已停止", ok=False)
        except queue.Empty:
            pass
        except Exception as exc:  # noqa: BLE001
            # **兜底防线**：任何未预料的异常都不能让轮询停死。
            #
            # 为什么需要它：tkinter 遇到回调里的异常会把 traceback 打到 stderr，
            # 然后**继续跑事件循环** —— 界面看着没事，但这个 after 链断了，
            # 之后队列再也没人消费，于是「界面永远显示运行中、日志区全空」。
            # 实测就栽在这上面（队列消息格式不一致导致解包 ValueError）。
            # 打出来 + 继续排下一次，比静默死掉强得多。
            self.log.write(f"界面内部错误（已忽略并继续）：{exc!r}", "ERROR")
            self.log.write(traceback.format_exc(), "DEBUG")

        if self.worker and self.worker.is_alive() and self.started_at:
            elapsed = int(time.monotonic() - self.started_at)
            self.elapsed_label.configure(text=f"{elapsed // 60}:{elapsed % 60:02d}")
        self.root.after(120, self._pump)

    def _advance_stage(self, text: str) -> None:
        """从 pipeline 日志里识别阶段，推进进度条。

        进度是**从真实阶段推出来的**，不是假的定时动画 —— 假进度比没进度更糟。
        """
        for needle, label, pct in STAGE_HINTS:
            if needle in text:
                self.stage_label.configure(text=label)
                self.progress.configure(value=max(self.progress["value"], pct))
                break

    def _finish(self, status: str, ok: bool) -> None:
        self._job_active = False
        self.stage_label.configure(text="字幕已写出" if ok else "等待下一次任务")
        self.elapsed_label.configure(text="")
        self.progress.configure(value=100 if ok else self.progress["value"])
        self._set_status(status, "success" if ok else ("warning" if status == "已停止" else "error"))
        self.run_btn.configure(text="开始打轴  Ctrl+Enter")
        self.run_btn.state(["!disabled"])
        self.stop_btn.configure(text="停止")
        self.stop_btn.state(["disabled"])
        self.open_btn.state(["!disabled"])
        self._set_form_enabled(True)
        if ok:
            self._toggle_form(False)
        if self._close_when_finished:
            self._close_when_finished = False
            self.root.after_idle(self._on_close)


def main() -> int:
    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)  # 高 DPI 不糊
        # 任务栏在 Win11 上按「进程身份」取图标：不设 AUMID 就一直是 python.exe 的图标，
        # 窗口自己的 WM_SETICON 不参与任务栏绘制。图标由注册表里同 ID 的 IconUri 提供。
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("YuAllegro.AllegroLyricSync.Workbench")
    except Exception:  # noqa: BLE001 - 非 Windows 或老系统忽略
        pass
    root = Tk()

    # tkinter 默认把回调异常打到 stderr 就完事（窗口照常开着）。
    # 打包成 windowed exe 后**没有 stderr**，于是异常完全消失，表现为界面静默卡死。
    # 所以显式接管：写进日志文件，用户遇到问题时有东西可看。
    def _report(exc, val, tb):  # noqa: ANN001, ANN201
        import traceback as _tb

        try:
            (Path(__file__).resolve().parents[1] / "gui-error.log").write_text(
                "".join(_tb.format_exception(exc, val, tb)), encoding="utf-8"
            )
        except OSError:
            pass

    root.report_callback_exception = _report
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
