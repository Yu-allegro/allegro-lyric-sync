"""图形界面 —— 双击 exe 后看到的就是这个窗口。

**为什么 GUI 是一个独立文件而不是包进 exe**

这个项目的依赖（torch + librosa + 模型）有十几 GB，打进 exe 会得到一个 8GB+ 的可执行文件，
既慢又没必要。所以 exe 只做启动器：它调用本机已有的 Python 环境跑本模块，计算和模型都在
原处。GUI 本身只用标准库 ``tkinter``（Python 自带），所以没有任何额外依赖。

**线程模型**：pipeline 在后台线程里跑（跑到两分钟，不能卡住界面），日志通过 ``queue.Queue``
转回主线程 —— tkinter 不是线程安全的，跨线程直接改控件会随机崩。主线程用 ``after(150ms)``
轮询队列，这是 tkinter 场景下的常规做法。
"""
from __future__ import annotations

import logging
import queue
import sys
import threading
import traceback
from pathlib import Path
from tkinter import BOTH, END, LEFT, RIGHT, X, Y, BooleanVar, StringVar, Tk, filedialog, messagebox
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

# 让「直接双击运行本文件」和「作为模块运行」都能工作
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# .env 必须在读取任何配置之前加载 —— 理由见 allegro_lyric_sync/env.py 的模块 docstring。
# GUI 曾经漏掉这一步，表现是点「开始」直接报「引擎不可用」（模型路径没进来）。
from allegro_lyric_sync.env import load_env  # noqa: E402

load_env()

DEFAULT_TRACKS = "日罗中英"
FORMATS = ["srt", "ass", "lrc", "json"]


class _QueueLogHandler(logging.Handler):
    """把日志推进队列，由 UI 线程消费 —— 见模块 docstring 的线程模型说明。"""

    def __init__(self, q: "queue.Queue[tuple[str, str]]") -> None:
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put(("log", self.format(record)))
        except Exception:  # noqa: BLE001 - 日志失败绝不能影响主流程
            pass


class App:
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.msgq: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self.worker: threading.Thread | None = None

        root.title("allegro-lyric-sync — 日文歌词打轴")
        root.geometry("860x640")
        root.minsize(720, 520)

        self.media = StringVar()
        self.lyrics = StringVar()
        self.translation = StringVar()
        self.outdir = StringVar()
        self.tracks = StringVar(value=DEFAULT_TRACKS)
        self.depth = StringVar(value="heavy")
        self.fmt_srt = BooleanVar(value=True)
        self.fmt_ass = BooleanVar(value=True)
        self.fmt_lrc = BooleanVar(value=False)
        self.fmt_json = BooleanVar(value=False)
        self.open_when_done = BooleanVar(value=True)

        self._build()
        self.root.after(150, self._pump)

    # ---------------------------------------------------------------- 界面
    def _build(self) -> None:
        pad = {"padx": 8, "pady": 4}
        frm = ttk.Frame(self.root, padding=10)
        frm.pack(fill=BOTH, expand=False)

        def row(label: str, var: StringVar, kind: str, r: int) -> None:
            ttk.Label(frm, text=label, width=10).grid(row=r, column=0, sticky="w", **pad)
            ttk.Entry(frm, textvariable=var).grid(row=r, column=1, sticky="ew", **pad)
            if kind != "dir":
                ttk.Button(
                    frm, text="选择…", width=8,
                    command=lambda: self._pick_file(var, kind),
                ).grid(row=r, column=2, **pad)
            else:
                ttk.Button(
                    frm, text="选择…", width=8,
                    command=lambda: self._pick_dir(var),
                ).grid(row=r, column=2, **pad)

        row("视频文件", self.media, "media", 0)
        row("日文歌词", self.lyrics, "lyrics", 1)
        row("译文文件", self.translation, "translation", 2)
        row("输出目录", self.outdir, "dir", 3)
        frm.columnconfigure(1, weight=1)

        ttk.Label(
            frm,
            text="译文可选：没有就只出日文+罗马音。格式见 README（原文|中文|英文，一行一条按顺序）。",
            foreground="#666",
        ).grid(row=4, column=1, columnspan=2, sticky="w", padx=8)

        # 选项区
        opt = ttk.LabelFrame(self.root, text="选项", padding=8)
        opt.pack(fill=X, padx=10, pady=(0, 6))

        ttk.Label(opt, text="字幕轨道").grid(row=0, column=0, sticky="w", padx=6)
        ttk.Entry(opt, textvariable=self.tracks, width=16).grid(row=0, column=1, sticky="w")
        ttk.Label(opt, text="（日/罗/中/英，可只写「日中」）", foreground="#666").grid(
            row=0, column=2, sticky="w", padx=6
        )

        ttk.Label(opt, text="对齐深度").grid(row=0, column=3, sticky="w", padx=(20, 6))
        ttk.Combobox(
            opt, textvariable=self.depth, width=10, state="readonly",
            values=["heavy", "fast", "auto"],
        ).grid(row=0, column=4, sticky="w")
        ttk.Label(opt, text="（成品用 heavy）", foreground="#666").grid(
            row=0, column=5, sticky="w", padx=6
        )

        ttk.Label(opt, text="输出格式").grid(row=1, column=0, sticky="w", padx=6, pady=(6, 0))
        box = ttk.Frame(opt)
        box.grid(row=1, column=1, columnspan=6, sticky="w", pady=(6, 0))
        for text, var in (("SRT", self.fmt_srt), ("ASS", self.fmt_ass),
                          ("LRC", self.fmt_lrc), ("JSON", self.fmt_json)):
            ttk.Checkbutton(box, text=text, variable=var).pack(side=LEFT, padx=4)
        ttk.Checkbutton(box, text="完成后打开输出目录", variable=self.open_when_done).pack(
            side=LEFT, padx=(20, 4)
        )

        # 按钮
        btns = ttk.Frame(self.root, padding=(10, 0))
        btns.pack(fill=X)
        self.run_btn = ttk.Button(btns, text="开始打轴", command=self._start)
        self.run_btn.pack(side=LEFT)
        self.open_btn = ttk.Button(btns, text="打开输出目录", command=self._open_out, state="disabled")
        self.open_btn.pack(side=LEFT, padx=8)
        self.status = ttk.Label(btns, text="就绪", foreground="#333")
        self.status.pack(side=RIGHT)

        # 日志区
        logfrm = ttk.LabelFrame(self.root, text="运行日志", padding=6)
        logfrm.pack(fill=BOTH, expand=True, padx=10, pady=(6, 10))
        self.log = ScrolledText(logfrm, height=16, wrap="word", state="disabled",
                                font=("Consolas", 9))
        self.log.pack(fill=BOTH, expand=True)

    # ---------------------------------------------------------------- 文件选择
    def _pick_file(self, var: StringVar, kind: str) -> None:
        if kind == "media":
            types = [("视频/音频", "*.mp4 *.mkv *.mov *.wav *.m4a *.flac *.mp3"), ("全部", "*.*")]
        elif kind == "lyrics":
            types = [("文本", "*.txt *.lrc"), ("全部", "*.*")]
        else:
            types = [("译文", "*.txt *.csv *.tsv"), ("全部", "*.*")]
        path = filedialog.askopenfilename(title="选择文件", filetypes=types)
        if path:
            var.set(path)
            if kind in ("media", "lyrics") and not self.outdir.get():
                self.outdir.set(str(Path(path).parent))

    def _pick_dir(self, var: StringVar) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            var.set(path)

    def _open_out(self) -> None:
        out = self.outdir.get().strip()
        if out and Path(out).is_dir():
            try:
                import os

                os.startfile(out)  # noqa: S606 - Windows 专用，打开资源管理器
            except Exception as exc:  # noqa: BLE001
                messagebox.showwarning("打不开", str(exc))

    # ---------------------------------------------------------------- 运行
    def _log_line(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert(END, text + "\n")
        self.log.see(END)
        self.log.configure(state="disabled")

    def _start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        media = self.media.get().strip()
        lyrics = self.lyrics.get().strip()
        if not media or not Path(media).is_file():
            messagebox.showerror("缺文件", "请先选择存在的视频文件")
            return
        if not lyrics or not Path(lyrics).is_file():
            messagebox.showerror("缺文件", "请先选择存在的日文歌词文件")
            return
        formats = [
            name.lower()
            for name, var in (("srt", self.fmt_srt), ("ass", self.fmt_ass),
                              ("lrc", self.fmt_lrc), ("json", self.fmt_json))
            if var.get()
        ]
        if not formats:
            messagebox.showerror("缺格式", "至少选一个输出格式")
            return

        self.log.configure(state="normal")
        self.log.delete("1.0", END)
        self.log.configure(state="disabled")
        self.run_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        self.status.configure(text="运行中…")

        args = {
            "media": media,
            "lyrics": lyrics,
            "translation": self.translation.get().strip() or None,
            "outdir": self.outdir.get().strip() or str(Path(media).parent),
            "tracks": self.tracks.get().strip() or DEFAULT_TRACKS,
            "depth": None if self.depth.get() == "auto" else self.depth.get(),
            "formats": formats,
        }
        self.worker = threading.Thread(target=self._run_worker, args=(args,), daemon=True)
        self.worker.start()

    def _run_worker(self, a: dict) -> None:
        """后台线程 —— 只与队列交互，绝不碰控件。"""
        handler = _QueueLogHandler(self.msgq)
        handler.setFormatter(logging.Formatter("%(levelname)-7s %(message)s"))
        root_log = logging.getLogger()
        root_log.setLevel(logging.INFO)
        root_log.addHandler(handler)
        try:
            from allegro_lyric_sync.caption_out import FORMATS as OUT_FORMATS
            from allegro_lyric_sync.caption_out import build_blocks, load_translations, parse_tracks
            from allegro_lyric_sync.pipeline import LyricSyncPipeline

            texts = [
                ln.strip()
                for ln in Path(a["lyrics"]).read_text(encoding="utf-8-sig").splitlines()
                if ln.strip()
            ]
            translations = load_translations(Path(a["translation"])) if a["translation"] else []
            tracks = parse_tracks(a["tracks"])

            self.msgq.put(("log", f"媒体   : {a['media']}"))
            self.msgq.put(("log", f"歌词   : {len(texts)} 行"))
            if translations:
                self.msgq.put(("log", f"译文   : {len(translations)} 行"))
            self.msgq.put(("log", f"轨道   : {' / '.join(tracks)}   格式: {', '.join(a['formats'])}"))
            self.msgq.put(("log", ""))

            outcome = LyricSyncPipeline().sync_file(
                a["media"], texts, language="ja", min_depth=a["depth"], with_melody=True
            )
            blocks, warns = build_blocks(outcome.segments, translations)
            for w in warns:
                self.msgq.put(("log", f"警告: {w}"))

            outdir = Path(a["outdir"])
            outdir.mkdir(parents=True, exist_ok=True)
            stem = Path(a["media"]).stem
            written = []
            for fmt in a["formats"]:
                fn, ext = OUT_FORMATS[fmt]
                content = fn(blocks, tracks) if fmt != "json" else fn(blocks, outcome)
                p = outdir / f"{stem}.{ext}"
                p.write_text(content, encoding="utf-8")
                written.append(p)

            confs = [s["confidence"] for s in outcome.segments if s.get("confidence")]
            low = sum(1 for c in confs if c < 0.01)
            self.msgq.put(("log", ""))
            self.msgq.put(("log", f"完成：{len(blocks)} 个字幕块"))
            self.msgq.put(("log", f"  深度 {outcome.depth} / 引擎 {outcome.engine}"))
            if outcome.quality_score is not None:
                self.msgq.put(("log", f"  质量分 {outcome.quality_score:.4f}"))
            if confs:
                self.msgq.put(("log", f"  低置信行 {low}/{len(confs)}" + ("   ← 建议重点校对" if low else "")))
            for p in written:
                self.msgq.put(("log", f"  {p}"))
            self.msgq.put(("done", str(outdir)))
        except Exception as exc:  # noqa: BLE001 - 任何失败都要在界面上看得见
            self.msgq.put(("log", ""))
            self.msgq.put(("log", "失败：" + str(exc)))
            self.msgq.put(("log", traceback.format_exc()))
            self.msgq.put(("fail", str(exc)))
        finally:
            root_log.removeHandler(handler)

    # ---------------------------------------------------------------- 主线程轮询
    def _pump(self) -> None:
        try:
            while True:
                kind, payload = self.msgq.get_nowait()
                if kind == "log":
                    self._log_line(payload)
                elif kind == "done":
                    self.status.configure(text="完成")
                    self.run_btn.configure(state="normal")
                    self.open_btn.configure(state="normal")
                    if self.open_when_done.get():
                        self._open_out()
                elif kind == "fail":
                    self.status.configure(text="失败")
                    self.run_btn.configure(state="normal")
                    messagebox.showerror("运行失败", payload)
        except queue.Empty:
            pass
        self.root.after(150, self._pump)


def main() -> int:
    root = Tk()
    try:
        # Windows 高 DPI：不设的话界面在缩放屏上会糊
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001 - 非 Windows 或老系统上忽略
        pass
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
