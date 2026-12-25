"""Visual waveform timeline, fine-tune controls, and Jianying-style gap-fill dialogs."""
from __future__ import annotations

import copy
import math
import os
import threading
import tkinter as tk
from collections.abc import Callable, Sequence
from pathlib import Path
from tkinter import ttk
from typing import Any

from allegro_lyric_sync.audio_preview import (
    WaveAudioPlayer,
    WaveformData,
    prepare_preview_audio,
)
from allegro_lyric_sync.project import LyricProject
from allegro_lyric_sync.timing_edit import (
    GapFillReport,
    fill_text_gaps,
    find_gaps,
    format_index_range,
    format_ms_ts,
    nudge_segment,
    parse_ts,
    preview_fill_text_gaps,
    shift_segments,
    update_segment_timing,
)
from allegro_lyric_sync.ui_theme import COLORS, SPACE, Theme

_RULER_H = 20
_WAVE_TOP = 22
_WAVE_BOT = 66
_TRACK_TOP = 68
_TRACK_BOT = 108
_CANVAS_H = 112
_EDGE_HIT_PX = 6
_MIN_PX_PER_SEC = 25.0
_MAX_PX_PER_SEC = 360.0
_DEFAULT_PX_PER_SEC = 90.0


def _media_signature(media_path: str) -> tuple[str, int, int] | None:
    if not media_path:
        return None
    path = Path(media_path).expanduser()
    if not path.is_file():
        return None
    try:
        resolved = path.resolve()
        st = resolved.stat()
        return (os.path.normcase(str(resolved)), st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _short_ruler_ts(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


class TimelinePanel(ttk.Frame):
    """Compact waveform + draggable subtitle track with precision timing controls."""

    def __init__(
        self,
        parent: tk.Misc,
        theme: Theme,
        *,
        on_select: Callable[[list[int], int | None], None],
        on_commit_timing: Callable[[str, list[dict[str, Any]], list[dict[str, Any]]], None],
        on_fill_selected_gaps: Callable[[], None],
        on_open_gap_fill: Callable[[], None],
        on_open_shift: Callable[[], None],
        on_undo: Callable[[], None],
        on_redo: Callable[[], None],
    ) -> None:
        super().__init__(parent, style="CardShell.TFrame", padding=(10, 8))
        self.theme = theme
        self._on_select = on_select
        self._on_commit_timing = on_commit_timing
        self._on_fill_selected_gaps = on_fill_selected_gaps
        self._on_open_gap_fill = on_open_gap_fill
        self._on_open_shift = on_open_shift
        self._on_undo = on_undo
        self._on_redo = on_redo

        self._project = LyricProject()
        self._segments: list[dict[str, Any]] = []
        self._selected_index: int | None = None
        self._selected_indices: set[int] = set()
        self._locked = False

        self._waveform: WaveformData | None = None
        self._loaded_media_sig: tuple[str, int, int] | None = None
        self._load_gen = 0
        self._player = WaveAudioPlayer()
        self._poll_after: str | None = None
        self._play_mode: str = ""  # '', 'line', 'cont'
        self._play_stop_at: float | None = None
        self._is_paused = False

        self._px_per_sec = _DEFAULT_PX_PER_SEC
        self._view_start = 0.0
        self._playhead = 0.0

        self._drag_mode: str = ""  # '', 'playhead', 'start', 'end', 'move', 'marquee'
        self._drag_index: int = -1
        self._drag_anchor_t: float = 0.0
        self._drag_orig_start: float = 0.0
        self._drag_orig_end: float = 0.0
        self._drag_before: list[dict[str, Any]] | None = None
        self._drag_working: list[dict[str, Any]] | None = None
        self._drag_moved = False
        self._marquee_x0: float = 0.0
        self._marquee_x1: float = 0.0

        self.start_var = tk.StringVar()
        self.end_var = tk.StringVar()
        self._syncing_entries = False
        self._audio_status_text = "导入或打开带视频的工程后可播放波形；无音频时仍可手动调轴"

        self.columnconfigure(0, weight=1)
        self._build()
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _build(self) -> None:
        # Row 0: 播放与缩放工具条
        top = ttk.Frame(self, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.play_line_btn = self.theme.button(
            top, "播放本句", self.toggle_play_selected, "tool"
        )
        self.play_line_btn.pack(side="left")
        self.play_cont_btn = self.theme.button(
            top, "从此处连播", self.play_continuous, "tool"
        )
        self.play_cont_btn.pack(side="left", padx=(4, 0))
        self.stop_play_btn = self.theme.button(
            top, "停止播放", self.stop_playback, "tool"
        )
        self.stop_play_btn.pack(side="left", padx=(4, 8))

        self.playhead_label = ttk.Label(
            top,
            text="00:00.000 / 00:00.000",
            style="CardHint.TLabel",
            font=self.theme.fonts["mono_small"],
        )
        self.playhead_label.pack(side="left")

        self.center_btn = self.theme.button(
            top, "定位选中行", self.center_on_selected, "tool"
        )
        self.center_btn.pack(side="right")
        self.zoom_in_btn = self.theme.button(
            top, "放大", lambda: self.zoom(1.35), "tool"
        )
        self.zoom_in_btn.pack(side="right", padx=(0, 4))
        self.zoom_out_btn = self.theme.button(
            top, "缩小", lambda: self.zoom(1 / 1.35), "tool"
        )
        self.zoom_out_btn.pack(side="right", padx=(0, 4))

        self.audio_hint = ttk.Label(
            top, text=self._audio_status_text, style="CardHint.TLabel"
        )
        self.audio_hint.pack(side="right", padx=(8, 10))

        # Row 1: 可视化波形与字幕轴画布
        canvas_wrap = ttk.Frame(self, style="Card.TFrame")
        canvas_wrap.grid(row=1, column=0, sticky="ew")
        canvas_wrap.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            canvas_wrap,
            height=_CANVAS_H,
            background=COLORS["bg"],
            highlightthickness=1,
            highlightbackground=COLORS["border"],
            borderwidth=0,
        )
        self.canvas.grid(row=0, column=0, sticky="ew")
        self.hbar = ttk.Scrollbar(
            canvas_wrap, orient="horizontal", command=self._on_hscroll
        )
        self.hbar.grid(row=1, column=0, sticky="ew", pady=(2, 0))

        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Control-MouseWheel>", self._on_ctrl_wheel)

        # Row 2: 当前选中句的毫秒级微调
        fine = ttk.Frame(self, style="Card.TFrame")
        fine.grid(row=2, column=0, sticky="ew", pady=(6, 0))

        ttk.Label(fine, text="开始", style="FieldLabel.TLabel").pack(side="left")
        self.start_entry = ttk.Entry(
            fine,
            textvariable=self.start_var,
            width=10,
            style="Field.TEntry",
            font=self.theme.fonts["mono_small"],
        )
        self.start_entry.pack(side="left", padx=(4, 2))
        self.start_entry.bind("<Return>", lambda _e: self._commit_entry_edit())
        self.start_entry.bind("<FocusOut>", lambda _e: self._commit_entry_edit())

        self.start_minus_btn = self.theme.button(
            fine, "-50ms", lambda: self.nudge_selected(start_delta=-0.05), "tool"
        )
        self.start_minus_btn.pack(side="left", padx=(2, 0))
        self.start_plus_btn = self.theme.button(
            fine, "+50ms", lambda: self.nudge_selected(start_delta=0.05), "tool"
        )
        self.start_plus_btn.pack(side="left", padx=(2, 0))
        self.start_snap_btn = self.theme.button(
            fine, "对齐播放位", self.align_start_to_playhead, "tool"
        )
        self.start_snap_btn.pack(side="left", padx=(2, 10))

        ttk.Label(fine, text="结束", style="FieldLabel.TLabel").pack(side="left")
        self.end_entry = ttk.Entry(
            fine,
            textvariable=self.end_var,
            width=10,
            style="Field.TEntry",
            font=self.theme.fonts["mono_small"],
        )
        self.end_entry.pack(side="left", padx=(4, 2))
        self.end_entry.bind("<Return>", lambda _e: self._commit_entry_edit())
        self.end_entry.bind("<FocusOut>", lambda _e: self._commit_entry_edit())

        self.end_minus_btn = self.theme.button(
            fine, "-50ms", lambda: self.nudge_selected(end_delta=-0.05), "tool"
        )
        self.end_minus_btn.pack(side="left", padx=(2, 0))
        self.end_plus_btn = self.theme.button(
            fine, "+50ms", lambda: self.nudge_selected(end_delta=0.05), "tool"
        )
        self.end_plus_btn.pack(side="left", padx=(2, 0))
        self.end_snap_btn = self.theme.button(
            fine, "对齐播放位", self.align_end_to_playhead, "tool"
        )
        self.end_snap_btn.pack(side="left", padx=(2, 10))

        ttk.Label(fine, text="整句", style="CardHint.TLabel").pack(side="left")
        self.move_minus_btn = self.theme.button(
            fine, "-50ms", lambda: self.nudge_selected(start_delta=-0.05, end_delta=-0.05), "tool"
        )
        self.move_minus_btn.pack(side="left", padx=(4, 0))
        self.move_plus_btn = self.theme.button(
            fine, "+50ms", lambda: self.nudge_selected(start_delta=0.05, end_delta=0.05), "tool"
        )
        self.move_plus_btn.pack(side="left", padx=(2, 0))

        # Row 3: 多选填充空隙与批量调轴
        batch = ttk.Frame(self, style="Card.TFrame")
        batch.grid(row=3, column=0, sticky="ew", pady=(6, 0))

        self.selection_hint = ttk.Label(
            batch,
            text="在列表按 Shift/Ctrl 多选，或在轨道拖动框选多句后，可一键填充句间空隙",
            style="CardHint.TLabel",
        )
        self.selection_hint.pack(side="left")

        self.redo_btn = self.theme.button(batch, "重做", self._on_redo, "tool")
        self.redo_btn.pack(side="right")
        self.undo_btn = self.theme.button(batch, "撤销", self._on_undo, "tool")
        self.undo_btn.pack(side="right", padx=(0, 4))
        self.shift_btn = self.theme.button(batch, "整体偏移…", self._on_open_shift, "tool")
        self.shift_btn.pack(side="right", padx=(0, 6))
        self.gap_fill_btn = self.theme.button(
            batch, "批量填补空隙…", self._on_open_gap_fill, "tool"
        )
        self.gap_fill_btn.pack(side="right", padx=(0, 4))
        self.fill_selected_btn = self.theme.button(
            batch, "填充选中空隙", self._on_fill_selected_gaps, "accent_soft"
        )
        self.fill_selected_btn.pack(side="right", padx=(0, 6))

        self._sync_control_states()

    # ---------------------------------------------------------------- 数据与状态
    def _active_segments(self) -> list[dict[str, Any]]:
        if self._drag_working is not None:
            return self._drag_working
        return self._segments

    def _total_duration(self) -> float:
        segs = self._active_segments()
        seg_max = max((float(s.get("end", 0.0)) for s in segs), default=0.0)
        wf_dur = self._waveform.duration if self._waveform is not None else 0.0
        return max(seg_max, wf_dur, 10.0) + 2.0

    def _canvas_width(self) -> int:
        w = self.canvas.winfo_width()
        return w if w > 20 else 780

    def _view_duration(self) -> float:
        return self._canvas_width() / self._px_per_sec

    def _t_to_x(self, t: float) -> float:
        return (t - self._view_start) * self._px_per_sec

    def _x_to_t(self, x: float) -> float:
        return max(0.0, self._view_start + x / self._px_per_sec)

    def _clamp_view_start(self, start: float) -> float:
        max_start = max(0.0, self._total_duration() - self._view_duration())
        return max(0.0, min(start, max_start))

    def set_project(self, project: LyricProject) -> None:
        self._project = project
        valid = project.outcome is not None and not project.reuse_error()
        self._segments = project.outcome.segments if valid and project.outcome else []
        n = len(self._segments)
        self._selected_indices = {i for i in self._selected_indices if 0 <= i < n}
        if not self._segments:
            self._selected_index = None
            self._selected_indices.clear()
        elif self._selected_index is None or self._selected_index >= n:
            self._selected_index = 0
            if not self._selected_indices:
                self._selected_indices = {0}
        elif not self._selected_indices:
            self._selected_indices = {self._selected_index}
        self._sync_entries()
        self._sync_playhead_label()
        self._sync_control_states()
        self.redraw()

    def select_indices(
        self,
        indices: Sequence[int],
        primary: int | None = None,
        *,
        ensure_visible: bool = False,
    ) -> None:
        segs = self._active_segments()
        n = len(segs)
        valid_indices = sorted({int(i) for i in indices if 0 <= int(i) < n})
        self._selected_indices = set(valid_indices)
        if primary is not None and 0 <= primary < n:
            self._selected_index = primary
            self._selected_indices.add(primary)
        elif valid_indices:
            self._selected_index = valid_indices[0]
        else:
            self._selected_index = None
        if self._selected_index is not None:
            seg = segs[self._selected_index]
            if self._play_mode == "":
                self._playhead = float(seg["start"])
            if ensure_visible:
                self._ensure_time_visible(float(seg["start"]), float(seg["end"]))
        self._sync_entries()
        self._sync_playhead_label()
        self._sync_control_states()
        self.redraw()

    def select_index(self, index: int | None, *, ensure_visible: bool = False) -> None:
        if index is None:
            self.select_indices([], primary=None, ensure_visible=ensure_visible)
        else:
            self.select_indices([index], primary=index, ensure_visible=ensure_visible)

    def _ensure_time_visible(self, start: float, end: float) -> None:
        view_dur = self._view_duration()
        if start < self._view_start or start > self._view_start + view_dur * 0.85:
            margin = min(view_dur * 0.2, 1.5)
            self._view_start = self._clamp_view_start(start - margin)
        elif end > self._view_start + view_dur:
            self._view_start = self._clamp_view_start(end - view_dur * 0.85)

    def center_on_selected(self) -> None:
        segs = self._active_segments()
        if self._selected_index is None or not (0 <= self._selected_index < len(segs)):
            return
        seg = segs[self._selected_index]
        mid = (float(seg["start"]) + float(seg["end"])) * 0.5
        self._view_start = self._clamp_view_start(mid - self._view_duration() * 0.5)
        self.redraw()

    def zoom(self, factor: float, anchor_x: float | None = None) -> None:
        old_px = self._px_per_sec
        new_px = max(_MIN_PX_PER_SEC, min(_MAX_PX_PER_SEC, old_px * factor))
        if abs(new_px - old_px) < 1e-3:
            return
        if anchor_x is None:
            anchor_x = self._canvas_width() * 0.5
        anchor_t = self._view_start + anchor_x / old_px
        self._px_per_sec = new_px
        self._view_start = self._clamp_view_start(anchor_t - anchor_x / new_px)
        self.redraw()

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        if self._locked:
            self.stop_playback()
        self._sync_control_states()

    def update_history_buttons(
        self, can_undo: bool, can_redo: bool, undo_label: str = "", redo_label: str = ""
    ) -> None:
        enabled = not self._locked and bool(self._segments)
        self.undo_btn.state(["!disabled"] if enabled and can_undo else ["disabled"])
        self.redo_btn.state(["!disabled"] if enabled and can_redo else ["disabled"])
        self.undo_btn.configure(text=f"撤销（{undo_label}）" if can_undo and undo_label else "撤销")
        self.redo_btn.configure(text=f"重做（{redo_label}）" if can_redo and redo_label else "重做")

    def _sync_entries(self) -> None:
        segs = self._active_segments()
        self._syncing_entries = True
        try:
            if self._selected_index is not None and 0 <= self._selected_index < len(segs):
                seg = segs[self._selected_index]
                self.start_var.set(format_ms_ts(float(seg["start"])))
                self.end_var.set(format_ms_ts(float(seg["end"])))
            else:
                self.start_var.set("")
                self.end_var.set("")
        finally:
            self._syncing_entries = False

    def _sync_playhead_label(self) -> None:
        dur = self._waveform.duration if self._waveform is not None else max(
            (float(s.get("end", 0.0)) for s in self._active_segments()), default=0.0
        )
        self.playhead_label.configure(
            text=f"{format_ms_ts(self._playhead)} / {format_ms_ts(dur)}"
        )

    def _sync_control_states(self) -> None:
        has_segs = bool(self._segments)
        has_sel = has_segs and self._selected_index is not None and 0 <= self._selected_index < len(self._segments)
        ordered = sorted(i for i in self._selected_indices if 0 <= i < len(self._segments))
        can_edit = has_segs and not self._locked
        can_edit_sel = has_sel and not self._locked
        can_audio = self._player.is_loaded and not self._locked

        for btn in (self.gap_fill_btn, self.shift_btn, self.zoom_in_btn, self.zoom_out_btn):
            btn.state(["!disabled"] if can_edit else ["disabled"])
        self.center_btn.state(["!disabled"] if can_edit_sel else ["disabled"])

        if len(ordered) >= 2 and has_segs:
            report = preview_fill_text_gaps(
                self._segments, max_gap=None, keep_gap=0.0, indices=ordered
            )
            range_label = format_index_range(ordered)
            if report.filled_count > 0:
                self.selection_hint.configure(
                    text=f"已选 {len(ordered)} 句（{range_label}）· 句间共有 {report.filled_count} 处空隙"
                )
                self.fill_selected_btn.configure(text=f"填充选中空隙（{report.filled_count}处）")
            else:
                self.selection_hint.configure(
                    text=f"已选 {len(ordered)} 句（{range_label}）· 句间已无空隙"
                )
                self.fill_selected_btn.configure(text="填充选中空隙")
            self.fill_selected_btn.state(["!disabled"] if can_edit else ["disabled"])
        else:
            self.selection_hint.configure(
                text="在列表按 Shift/Ctrl 多选，或在轨道拖动框选多句后，可一键填充句间空隙"
            )
            self.fill_selected_btn.configure(text="填充选中空隙")
            self.fill_selected_btn.state(["disabled"])

        for btn in (
            self.start_minus_btn,
            self.start_plus_btn,
            self.start_snap_btn,
            self.end_minus_btn,
            self.end_plus_btn,
            self.end_snap_btn,
            self.move_minus_btn,
            self.move_plus_btn,
        ):
            btn.state(["!disabled"] if can_edit_sel else ["disabled"])
        for entry in (self.start_entry, self.end_entry):
            entry.state(["!disabled"] if can_edit_sel else ["disabled"])

        self.play_line_btn.state(["!disabled"] if can_audio and has_sel else ["disabled"])
        self.play_cont_btn.state(["!disabled"] if can_audio else ["disabled"])
        self.stop_play_btn.state(["!disabled"] if can_audio and (self._play_mode != "") else ["disabled"])
        self.play_line_btn.configure(
            text="暂停播放" if (self._play_mode == "line" and not self._is_paused) else "播放本句"
        )

    # ---------------------------------------------------------------- 音频加载与播放
    def load_media_async(self, media_path: str) -> None:
        sig = _media_signature(media_path)
        if sig is None:
            self._load_gen += 1
            self._loaded_media_sig = None
            self.close_audio()
            self._waveform = None
            self._audio_status_text = "未找到原音频文件 · 仍可手动调轴或填充空隙"
            self.audio_hint.configure(text=self._audio_status_text)
            self._sync_playhead_label()
            self._sync_control_states()
            self.redraw()
            return

        if sig == self._loaded_media_sig and self._player.is_loaded:
            return

        self._load_gen += 1
        gen = self._load_gen
        self.stop_playback()
        self._player.close()
        self._waveform = None
        self._loaded_media_sig = None
        self._audio_status_text = "正在生成波形…"
        self.audio_hint.configure(text=self._audio_status_text)
        self._sync_control_states()

        source = Path(media_path).expanduser()

        def worker() -> None:
            try:
                wf = prepare_preview_audio(source)
                err: Exception | None = None
            except Exception as exc:  # noqa: BLE001
                wf = None
                err = exc

            def finish() -> None:
                if gen != self._load_gen or not self.winfo_exists():
                    return
                if err is not None or wf is None:
                    self._loaded_media_sig = None
                    self._waveform = None
                    self._audio_status_text = "无法读取音频 · 仍可手动调轴或填充空隙"
                    self.audio_hint.configure(text=self._audio_status_text)
                    self._sync_control_states()
                    self.redraw()
                    return
                loaded = self._player.load(wf.wav_path)
                self._waveform = wf
                self._loaded_media_sig = sig if loaded else None
                self._audio_status_text = (
                    "音频就绪 · 拖动左右边调长短，拖动字幕块调位置"
                    if loaded
                    else "波形已就绪 · 当前环境不支持播放"
                )
                self.audio_hint.configure(text=self._audio_status_text)
                self._sync_playhead_label()
                self._sync_control_states()
                self.redraw()

            try:
                self.after(0, finish)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True, name="allegro-waveform").start()

    def toggle_play_selected(self) -> None:
        if self._locked or not self._player.is_loaded:
            return
        if self._selected_index is None or not (0 <= self._selected_index < len(self._segments)):
            return
        if self._play_mode == "line":
            if self._is_paused:
                self._player.resume()
                self._is_paused = False
                self._schedule_poll()
            else:
                self._player.pause()
                self._is_paused = True
                self._cancel_poll()
            self._sync_control_states()
            return
        seg = self._segments[self._selected_index]
        start = float(seg["start"])
        end = float(seg["end"])
        if end <= start:
            end = start + 0.1
        if self._player.play(start, end):
            self._play_mode = "line"
            self._play_stop_at = end
            self._is_paused = False
            self._playhead = start
            self._ensure_time_visible(start, end)
            self._sync_playhead_label()
            self._sync_control_states()
            self.redraw()
            self._schedule_poll()

    def play_continuous(self) -> None:
        if self._locked or not self._player.is_loaded:
            return
        if self._play_mode == "cont" and not self._is_paused:
            self._player.pause()
            self._is_paused = True
            self._cancel_poll()
            self._sync_control_states()
            return
        if self._play_mode == "cont" and self._is_paused:
            self._player.resume()
            self._is_paused = False
            self._sync_control_states()
            self._schedule_poll()
            return
        if self._player.play(self._playhead, None):
            self._play_mode = "cont"
            self._play_stop_at = None
            self._is_paused = False
            self._sync_control_states()
            self._schedule_poll()

    def stop_playback(self) -> None:
        self._cancel_poll()
        self._play_mode = ""
        self._play_stop_at = None
        self._is_paused = False
        self._player.stop()
        self._sync_control_states()
        self.redraw()

    def close_audio(self) -> None:
        self._cancel_poll()
        self._play_mode = ""
        self._play_stop_at = None
        self._is_paused = False
        self._player.close()

    def _schedule_poll(self) -> None:
        self._cancel_poll()
        self._poll_after = self.after(40, self._poll_playback)

    def _cancel_poll(self) -> None:
        if self._poll_after is not None:
            try:
                self.after_cancel(self._poll_after)
            except tk.TclError:
                pass
            self._poll_after = None

    def _poll_playback(self) -> None:
        self._poll_after = None
        if not self._player.is_loaded or self._play_mode == "" or self._is_paused:
            return
        pos = self._player.position()
        playing = self._player.is_playing()
        if self._play_stop_at is not None and pos >= self._play_stop_at:
            self.stop_playback()
            return
        self._playhead = pos
        view_dur = self._view_duration()
        if self._play_mode == "cont" and (
            pos < self._view_start or pos > self._view_start + view_dur * 0.9
        ):
            self._view_start = self._clamp_view_start(pos - view_dur * 0.15)
        self._sync_playhead_label()
        self.redraw()
        if not playing:
            self._play_mode = ""
            self._play_stop_at = None
            self._sync_control_states()
            return
        self._schedule_poll()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._load_gen += 1
            self.close_audio()

    # ---------------------------------------------------------------- 精确微调
    def nudge_selected(self, *, start_delta: float = 0.0, end_delta: float = 0.0) -> None:
        if self._locked or self._selected_index is None:
            return
        if not (0 <= self._selected_index < len(self._segments)):
            return
        before = copy.deepcopy(self._segments)
        updated = nudge_segment(
            self._segments,
            self._selected_index,
            start_delta=start_delta,
            end_delta=end_delta,
            prevent_overlap=True,
        )
        if updated == before:
            return
        if abs(start_delta - end_delta) < 1e-9:
            label = f"整句移动 {start_delta:+.2f}s"
        elif start_delta != 0.0:
            label = f"微调开始 {start_delta:+.2f}s"
        else:
            label = f"微调结束 {end_delta:+.2f}s"
        self._on_commit_timing(label, updated, before)

    def align_start_to_playhead(self) -> None:
        if self._locked or self._selected_index is None:
            return
        if not (0 <= self._selected_index < len(self._segments)):
            return
        seg = self._segments[self._selected_index]
        before = copy.deepcopy(self._segments)
        updated = update_segment_timing(
            self._segments,
            self._selected_index,
            self._playhead,
            float(seg["end"]),
            prevent_overlap=True,
        )
        if updated != before:
            self._on_commit_timing("对齐开始到播放位", updated, before)

    def align_end_to_playhead(self) -> None:
        if self._locked or self._selected_index is None:
            return
        if not (0 <= self._selected_index < len(self._segments)):
            return
        seg = self._segments[self._selected_index]
        before = copy.deepcopy(self._segments)
        updated = update_segment_timing(
            self._segments,
            self._selected_index,
            float(seg["start"]),
            self._playhead,
            prevent_overlap=True,
        )
        if updated != before:
            self._on_commit_timing("对齐结束到播放位", updated, before)

    def _commit_entry_edit(self) -> None:
        if self._syncing_entries or self._locked or self._selected_index is None:
            return
        if not (0 <= self._selected_index < len(self._segments)):
            return
        seg = self._segments[self._selected_index]
        raw_s = self.start_var.get().strip()
        raw_e = self.end_var.get().strip()
        if raw_s == format_ms_ts(float(seg["start"])) and raw_e == format_ms_ts(float(seg["end"])):
            return
        try:
            new_s = parse_ts(raw_s)
            new_e = parse_ts(raw_e)
            before = copy.deepcopy(self._segments)
            updated = update_segment_timing(
                self._segments,
                self._selected_index,
                new_s,
                new_e,
                prevent_overlap=False,
                strict=True,
            )
        except ValueError as exc:
            self.audio_hint.configure(text=str(exc))
            self._sync_entries()
            return
        self.audio_hint.configure(text=self._audio_status_text)
        if updated != before:
            self._on_commit_timing("输入调整起止时间", updated, before)

    # ---------------------------------------------------------------- 画布渲染与交互
    def _update_scrollbar(self) -> None:
        total = self._total_duration()
        view_dur = self._view_duration()
        if total <= 0:
            self.hbar.set(0.0, 1.0)
            return
        first = max(0.0, min(1.0, self._view_start / total))
        last = max(first, min(1.0, (self._view_start + view_dur) / total))
        self.hbar.set(first, last)

    def _on_hscroll(self, action: str, *args: str) -> None:
        total = self._total_duration()
        view_dur = self._view_duration()
        if action == "moveto" and args:
            frac = float(args[0])
            self._view_start = self._clamp_view_start(frac * total)
        elif action == "scroll" and len(args) >= 2:
            step = int(args[0])
            unit = args[1]
            delta = (view_dur * 0.7 if unit == "pages" else view_dur * 0.12) * step
            self._view_start = self._clamp_view_start(self._view_start + delta)
        self.redraw()

    def _on_wheel(self, event: tk.Event) -> None:
        delta = -1 if event.delta > 0 else 1
        step = self._view_duration() * 0.14 * delta
        self._view_start = self._clamp_view_start(self._view_start + step)
        self.redraw()

    def _on_ctrl_wheel(self, event: tk.Event) -> None:
        factor = 1.2 if event.delta > 0 else (1.0 / 1.2)
        self.zoom(factor, anchor_x=float(event.x))

    def _hit_test(self, x: float, y: float) -> tuple[str, int]:
        """Return ``(hit_kind, index)`` for canvas coordinates."""
        if y <= _RULER_H:
            return ("ruler", -1)
        segs = self._active_segments()
        if _TRACK_TOP - 2 <= y <= _TRACK_BOT + 2:
            # 优先命中当前选中行，再从前向后检查其余行。
            order = []
            if self._selected_index is not None and 0 <= self._selected_index < len(segs):
                order.append(self._selected_index)
            order.extend(i for i in range(len(segs)) if i != self._selected_index)
            for idx in order:
                s = segs[idx]
                x0 = self._t_to_x(float(s["start"]))
                x1 = self._t_to_x(float(s["end"]))
                if x1 - x0 < 12:
                    if abs(x - x0) <= _EDGE_HIT_PX and x <= (x0 + x1) * 0.5:
                        return ("start", idx)
                    if abs(x - x1) <= _EDGE_HIT_PX and x >= (x0 + x1) * 0.5:
                        return ("end", idx)
                else:
                    if abs(x - x0) <= _EDGE_HIT_PX:
                        return ("start", idx)
                    if abs(x - x1) <= _EDGE_HIT_PX:
                        return ("end", idx)
                if x0 <= x <= x1:
                    return ("body", idx)
        return ("empty", -1)

    def _on_mouse_move(self, event: tk.Event) -> None:
        if self._drag_mode:
            return
        if self._locked:
            self.canvas.configure(cursor="arrow")
            return
        kind, idx = self._hit_test(float(event.x), float(event.y))
        if kind in ("start", "end"):
            self.canvas.configure(cursor="sb_h_double_arrow")
        elif kind == "body":
            self.canvas.configure(cursor="fleur" if idx == self._selected_index else "hand2")
        elif kind == "ruler":
            self.canvas.configure(cursor="sb_h_double_arrow")
        else:
            self.canvas.configure(cursor="arrow")

    def _on_mouse_down(self, event: tk.Event) -> None:
        if self._locked:
            return
        x, y = float(event.x), float(event.y)
        t = self._x_to_t(x)
        kind, idx = self._hit_test(x, y)
        shift_held = bool(getattr(event, "state", 0) & 0x0001)
        ctrl_held = bool(getattr(event, "state", 0) & 0x0004)
        if kind == "ruler":
            self._drag_mode = "playhead"
            self._playhead = t
            self._sync_playhead_label()
            self.redraw()
            return
        if kind in ("start", "end", "body") and 0 <= idx < len(self._segments):
            if shift_held and self._selected_index is not None:
                lo, hi = sorted((self._selected_index, idx))
                self._selected_indices = set(range(lo, hi + 1))
                self._selected_index = idx
                self._on_select(sorted(self._selected_indices), idx)
                self._sync_entries()
                self._sync_control_states()
                self.redraw()
                return
            if ctrl_held:
                if idx in self._selected_indices and len(self._selected_indices) > 1:
                    self._selected_indices.remove(idx)
                    if self._selected_index == idx:
                        self._selected_index = sorted(self._selected_indices)[0]
                else:
                    self._selected_indices.add(idx)
                    self._selected_index = idx
                self._on_select(sorted(self._selected_indices), self._selected_index)
                self._sync_entries()
                self._sync_control_states()
                self.redraw()
                return
            if self._selected_indices != {idx} or idx != self._selected_index:
                self._selected_indices = {idx}
                self._selected_index = idx
                self._on_select([idx], idx)
            seg = self._segments[idx]
            self._drag_mode = "move" if kind == "body" else kind
            self._drag_index = idx
            self._drag_anchor_t = t
            self._drag_orig_start = float(seg["start"])
            self._drag_orig_end = float(seg["end"])
            self._drag_before = copy.deepcopy(self._segments)
            self._drag_working = copy.deepcopy(self._segments)
            self._drag_moved = False
            if kind == "body":
                self._playhead = self._drag_orig_start
                self._sync_playhead_label()
            self._sync_entries()
            self._sync_control_states()
            self.redraw()
            return
        self._drag_mode = "marquee"
        self._marquee_x0 = x
        self._marquee_x1 = x
        self._drag_anchor_t = t
        self._drag_moved = False

    def _snap_time(self, t: float, targets: list[float]) -> float:
        tol = 6.0 / self._px_per_sec
        best = t
        best_dist = tol
        for target in targets:
            dist = abs(t - target)
            if dist <= best_dist:
                best = target
                best_dist = dist
        return best

    def _on_mouse_drag(self, event: tk.Event) -> None:
        if self._locked or not self._drag_mode:
            return
        x = float(event.x)
        t = self._x_to_t(x)
        if self._drag_mode == "playhead":
            self._playhead = t
            self._sync_playhead_label()
            self.redraw()
            return
        if self._drag_mode == "marquee":
            if not self._drag_moved and abs(x - self._marquee_x0) >= 5.0:
                self._drag_moved = True
            self._marquee_x1 = x
            if self._drag_moved:
                self.redraw()
            return
        if self._drag_working is None or self._drag_before is None:
            return
        dt = t - self._drag_anchor_t
        if not self._drag_moved and abs(dt) * self._px_per_sec < 3.0:
            return
        self._drag_moved = True
        idx = self._drag_index
        snap_targets = [self._playhead]
        if idx > 0:
            snap_targets.append(float(self._drag_before[idx - 1]["end"]))
        if idx + 1 < len(self._drag_before):
            snap_targets.append(float(self._drag_before[idx + 1]["start"]))

        if self._drag_mode == "start":
            cand = self._snap_time(self._drag_orig_start + dt, snap_targets)
            self._drag_working = update_segment_timing(
                self._drag_before, idx, cand, self._drag_orig_end, prevent_overlap=True
            )
        elif self._drag_mode == "end":
            cand = self._snap_time(self._drag_orig_end + dt, snap_targets)
            self._drag_working = update_segment_timing(
                self._drag_before, idx, self._drag_orig_start, cand, prevent_overlap=True
            )
        elif self._drag_mode == "move":
            dur = self._drag_orig_end - self._drag_orig_start
            cand_s = self._snap_time(self._drag_orig_start + dt, snap_targets)
            applied_dt = cand_s - self._drag_orig_start
            if idx + 1 < len(self._drag_before):
                next_s = float(self._drag_before[idx + 1]["start"])
                if abs((self._drag_orig_start + applied_dt + dur) - next_s) <= 6.0 / self._px_per_sec:
                    applied_dt = next_s - dur - self._drag_orig_start
            self._drag_working = nudge_segment(
                self._drag_before,
                idx,
                start_delta=applied_dt,
                end_delta=applied_dt,
                prevent_overlap=True,
            )
        self._sync_entries()
        self.redraw()

    def _on_mouse_up(self, _event: tk.Event) -> None:
        if not self._drag_mode:
            return
        mode = self._drag_mode
        moved = self._drag_moved
        before = self._drag_before
        working = self._drag_working
        x0 = self._marquee_x0
        x1 = self._marquee_x1
        anchor_t = self._drag_anchor_t
        self._drag_mode = ""
        self._drag_index = -1
        self._drag_before = None
        self._drag_working = None
        self._drag_moved = False

        if mode == "marquee":
            if moved:
                t0, t1 = sorted((self._x_to_t(x0), self._x_to_t(x1)))
                hits = [
                    i
                    for i, seg in enumerate(self._segments)
                    if float(seg["end"]) >= t0 and float(seg["start"]) <= t1
                ]
                if hits:
                    self._selected_indices = set(hits)
                    self._selected_index = hits[0]
                    self._on_select(hits, hits[0])
                    self._sync_entries()
                    self._sync_control_states()
            else:
                self._playhead = anchor_t
                self._sync_playhead_label()
            self.redraw()
            return
        if mode == "playhead":
            if self._play_mode == "cont" and self._player.is_loaded:
                self._player.play(self._playhead, None)
            return
        if moved and before is not None and working is not None and working != before:
            labels = {
                "start": "拖动调整开始时间",
                "end": "拖动调整结束时间",
                "move": "拖动移动本句时间",
            }
            self._on_commit_timing(labels.get(mode, "拖动调轴"), working, before)
        else:
            self._sync_entries()
            self.redraw()

    def _on_double_click(self, event: tk.Event) -> None:
        if self._locked:
            return
        kind, idx = self._hit_test(float(event.x), float(event.y))
        if kind in ("body", "start", "end") and 0 <= idx < len(self._segments):
            self._selected_indices = {idx}
            self._selected_index = idx
            self._on_select([idx], idx)
            self.toggle_play_selected()

    def redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        width = self._canvas_width()
        view_start = self._view_start
        view_end = view_start + width / self._px_per_sec

        # 1. 刻度尺底色
        c.create_rectangle(0, 0, width, _RULER_H, fill=COLORS["bg_tint"], outline="")
        c.create_line(0, _RULER_H, width, _RULER_H, fill=COLORS["border"])

        if self._px_per_sec >= 160:
            step = 0.5
        elif self._px_per_sec >= 80:
            step = 1.0
        elif self._px_per_sec >= 40:
            step = 2.0
        else:
            step = 5.0

        tick = math.floor(view_start / step) * step
        while tick <= view_end + step:
            x = self._t_to_x(tick)
            if -40 <= x <= width + 40:
                is_major = abs(tick - round(tick)) < 1e-6 and (step < 1.0 or int(round(tick)) % int(max(1, step)) == 0)
                top_y = 6 if is_major else 12
                c.create_line(x, top_y, x, _RULER_H, fill=COLORS["border_strong"])
                if step >= 1.0 or abs(tick - round(tick)) < 1e-6:
                    c.create_text(
                        x + 3, 2, text=_short_ruler_ts(tick), anchor="nw",
                        fill=COLORS["fg_secondary"], font=self.theme.fonts["caption"],
                    )
            tick += step

        # 2. 波形区
        mid_y = (_WAVE_TOP + _WAVE_BOT) * 0.5
        half_h = (_WAVE_BOT - _WAVE_TOP) * 0.46
        c.create_line(0, mid_y, width, mid_y, fill=COLORS["border"], dash=(3, 3))
        if self._waveform is not None and self._waveform.peaks.size > 0:
            peaks = self._waveform.peaks
            bin_sec = self._waveform.bin_sec
            n_bins = len(peaks)
            for px in range(0, width, 2):
                t0 = view_start + px / self._px_per_sec
                t1 = view_start + (px + 2) / self._px_per_sec
                i0 = max(0, int(t0 / bin_sec))
                i1 = min(n_bins, max(i0 + 1, int(math.ceil(t1 / bin_sec))))
                if i0 >= n_bins:
                    break
                amp = float(peaks[i0:i1].max()) if i1 > i0 else 0.0
                bar_h = max(1.0, amp * half_h)
                c.create_line(
                    px, mid_y - bar_h, px, mid_y + bar_h,
                    fill="#B7A3DE", width=1,
                )

        # 3. 字幕轨道与空隙提示
        c.create_rectangle(0, _TRACK_TOP - 2, width, _CANVAS_H, fill=COLORS["surface_alt"], outline="")
        segs = self._active_segments()
        for gap_idx, end_i, start_next, gap in find_gaps(segs):
            if start_next < view_start or end_i > view_end:
                continue
            gx0 = max(0.0, self._t_to_x(end_i))
            gx1 = min(float(width), self._t_to_x(start_next))
            if gx1 - gx0 < 3.0:
                continue
            in_sel = gap_idx in self._selected_indices and (gap_idx + 1) in self._selected_indices
            is_short = gap <= 0.5 + 1e-6
            if in_sel:
                fill = COLORS["accent_soft"]
                outline = COLORS["accent"]
                text_color = COLORS["accent_active"]
            elif is_short:
                fill = COLORS["mint_soft"]
                outline = COLORS["mint"]
                text_color = COLORS["success"]
            else:
                fill = COLORS["surface"]
                outline = COLORS["border"]
                text_color = COLORS["fg_muted"]
            c.create_rectangle(
                gx0, _TRACK_TOP + 9, gx1, _TRACK_BOT - 9,
                fill=fill, outline=outline, dash=(2, 2),
            )
            if gx1 - gx0 >= 32:
                c.create_text(
                    (gx0 + gx1) * 0.5, (_TRACK_TOP + _TRACK_BOT) * 0.5,
                    text=f"{gap:.2f}s", fill=text_color,
                    font=self.theme.fonts["caption"],
                )

        for i, seg in enumerate(segs):
            s_t = float(seg["start"])
            e_t = float(seg["end"])
            if e_t < view_start or s_t > view_end:
                continue
            x0 = max(-2.0, self._t_to_x(s_t))
            x1 = min(float(width) + 2.0, max(x0 + 4.0, self._t_to_x(e_t)))
            is_primary = i == self._selected_index
            in_sel = i in self._selected_indices
            low = seg.get("confidence") is not None and float(seg["confidence"]) < 0.01
            if is_primary or in_sel:
                fill = COLORS["accent_soft"]
                outline = COLORS["accent"]
                line_w = 2 if is_primary else 1
            elif low:
                fill = COLORS["warning_soft"]
                outline = COLORS["warning"]
                line_w = 1
            else:
                fill = COLORS["surface"]
                outline = COLORS["border_strong"]
                line_w = 1
            c.create_rectangle(
                x0, _TRACK_TOP, x1, _TRACK_BOT,
                fill=fill, outline=outline, width=line_w,
            )
            if is_primary:
                c.create_line(x0, _RULER_H, x0, _TRACK_TOP, fill=COLORS["accent"], dash=(2, 2))
                c.create_line(x1, _RULER_H, x1, _TRACK_TOP, fill=COLORS["accent"], dash=(2, 2))
                handle_w = min(5.0, (x1 - x0) * 0.25)
                c.create_rectangle(x0, _TRACK_TOP, x0 + handle_w, _TRACK_BOT, fill=COLORS["accent"], outline="")
                c.create_rectangle(x1 - handle_w, _TRACK_TOP, x1, _TRACK_BOT, fill=COLORS["accent"], outline="")

            box_w = x1 - x0
            if box_w >= 24:
                raw_text = (seg.get("text") or "").strip()
                max_chars = max(2, int((box_w - 12) / 9))
                label = f"{i + 1} {raw_text}"
                if len(label) > max_chars:
                    label = label[: max(1, max_chars - 1)] + "…"
                c.create_text(
                    x0 + 6, (_TRACK_TOP + _TRACK_BOT) * 0.5,
                    text=label, anchor="w",
                    fill=COLORS["accent_active"] if (is_primary or in_sel) else COLORS["fg"],
                    font=self.theme.fonts["caption"],
                )

        if self._drag_mode == "marquee" and self._drag_moved:
            mx0, mx1 = sorted((self._marquee_x0, self._marquee_x1))
            c.create_rectangle(
                mx0, _WAVE_TOP, mx1, _TRACK_BOT,
                fill="", outline=COLORS["accent"], dash=(4, 2), width=1,
            )

        # 4. 播放指针
        px = self._t_to_x(self._playhead)
        if -4 <= px <= width + 4:
            c.create_polygon(
                px - 5, 0, px + 5, 0, px, 8,
                fill=COLORS["pink"], outline="",
            )
            c.create_line(px, 0, px, _CANVAS_H, fill=COLORS["pink"], width=2)

        self._update_scrollbar()


class GapFillDialog(tk.Toplevel):
    """Jianying-style '自动填充文本空隙' dialog with live impact preview."""

    def __init__(
        self,
        root: tk.Misc,
        theme: Theme,
        segments: list[dict[str, Any]],
        selected_index: int | None,
        on_apply: Callable[[list[dict[str, Any]], str, GapFillReport], None],
        selected_indices: Sequence[int] | None = None,
    ) -> None:
        super().__init__(root)
        self.title("自动填充文本空隙")
        self.transient(root)
        self.configure(background=COLORS["bg"])
        self.resizable(False, False)
        self._segments = segments
        self._selected_index = selected_index
        self._selected_indices = sorted(
            {
                int(i)
                for i in (selected_indices if selected_indices is not None else ([] if selected_index is None else [selected_index]))
                if 0 <= int(i) < len(segments)
            }
        )
        self._has_multi = len(self._selected_indices) >= 2
        self._on_apply = on_apply

        self.mode_var = tk.StringVar(value="all" if self._has_multi else "limit")
        self.max_gap_var = tk.StringVar(value="0.50")
        self.keep_gap_var = tk.StringVar(value="0")
        self.scope_var = tk.StringVar(value="selected" if self._has_multi else "all")

        body = ttk.Frame(self, style="Page.TFrame", padding=18)
        body.grid(sticky="nsew")
        body.columnconfigure(0, weight=1)

        ttk.Label(
            body,
            text="将每句字幕的结束时间延长至下一句开始，消除短停顿引起的字幕闪烁（同剪映“自动填充文本空隙”）。",
            style="PageCaption.TLabel",
            wraplength=440,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, SPACE["md"]))

        mode_box = ttk.Frame(body, style="CardShell.TFrame", padding=12)
        mode_box.grid(row=1, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        ttk.Label(mode_box, text="填充规则", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 6))

        ttk.Radiobutton(
            mode_box,
            text="仅填补短空隙（推荐 · 保留较长间奏或换段停顿）",
            variable=self.mode_var,
            value="limit",
            style="Option.TCheckbutton",
        ).pack(anchor="w")

        thresh_row = ttk.Frame(mode_box, style="Card.TFrame")
        thresh_row.pack(fill="x", padx=(22, 0), pady=(4, 6))
        ttk.Label(thresh_row, text="最大填补间隔", style="CardHint.TLabel").pack(side="left")
        self.max_gap_entry = ttk.Entry(
            thresh_row, textvariable=self.max_gap_var, width=7, style="Field.TEntry"
        )
        self.max_gap_entry.pack(side="left", padx=(6, 4))
        ttk.Label(thresh_row, text="秒", style="CardHint.TLabel").pack(side="left", padx=(0, 8))
        for preset in ("0.30", "0.50", "1.00", "2.00"):
            theme.button(
                thresh_row,
                f"{preset}秒",
                lambda v=preset: self._pick_preset(v),
                "tool",
            ).pack(side="left", padx=(0, 4))

        ttk.Radiobutton(
            mode_box,
            text="填满全部空隙（不限间隔，所有停顿均首尾相接）",
            variable=self.mode_var,
            value="all",
            style="Option.TCheckbutton",
        ).pack(anchor="w")

        keep_row = ttk.Frame(mode_box, style="Card.TFrame")
        keep_row.pack(fill="x", pady=(8, 0))
        ttk.Label(keep_row, text="衔接保留间隙", style="FieldLabel.TLabel").pack(side="left")
        self.keep_gap_entry = ttk.Entry(
            keep_row, textvariable=self.keep_gap_var, width=7, style="Field.TEntry"
        )
        self.keep_gap_entry.pack(side="left", padx=(6, 4))
        ttk.Label(
            keep_row, text="毫秒（0 表示完全无缝衔接）", style="CardHint.TLabel"
        ).pack(side="left")

        scope_box = ttk.Frame(body, style="CardShell.TFrame", padding=12)
        scope_box.grid(row=2, column=0, sticky="ew", pady=(0, SPACE["sm"]))
        ttk.Label(scope_box, text="应用范围", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 4))
        if self._has_multi:
            ttk.Radiobutton(
                scope_box,
                text=f"仅已选中的 {len(self._selected_indices)} 句之间（{format_index_range(self._selected_indices)}）",
                variable=self.scope_var,
                value="selected",
                style="Option.TCheckbutton",
            ).pack(anchor="w")
        ttk.Radiobutton(
            scope_box,
            text=f"全部字幕行（共 {len(segments)} 行）",
            variable=self.scope_var,
            value="all",
            style="Option.TCheckbutton",
        ).pack(anchor="w")
        sel_text = (
            f"仅当前选中行及之后（第 {selected_index + 1} 行起）"
            if selected_index is not None
            else "仅当前选中行及之后（请先在表格选中一行）"
        )
        self.from_sel_radio = ttk.Radiobutton(
            scope_box,
            text=sel_text,
            variable=self.scope_var,
            value="from_selected",
            style="Option.TCheckbutton",
        )
        self.from_sel_radio.pack(anchor="w")
        if selected_index is None:
            self.from_sel_radio.state(["disabled"])

        self.preview_label = tk.Label(
            body,
            text="",
            font=theme.fonts["body"],
            background=COLORS["surface_mint"],
            foreground=COLORS["success"],
            padx=10,
            pady=8,
            anchor="w",
            justify="left",
            wraplength=420,
        )
        self.preview_label.grid(row=3, column=0, sticky="ew", pady=(0, SPACE["sm"]))

        self.error_label = ttk.Label(body, text="", style="Editor.FieldError.TLabel")
        self.error_label.grid(row=4, column=0, sticky="w", pady=(0, SPACE["xs"]))

        bar = ttk.Frame(body, style="Page.TFrame")
        bar.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        ttk.Label(bar, text="可随时按 Ctrl+Z 撤销", style="Status.TLabel").pack(side="left")
        self.apply_btn = theme.button(bar, "应用填充", self._apply, "primary")
        self.apply_btn.pack(side="right")
        self.cancel_btn = theme.button(bar, "取消", self.destroy, "secondary")
        self.cancel_btn.pack(side="right", padx=(0, 8))

        for var in (self.mode_var, self.max_gap_var, self.keep_gap_var, self.scope_var):
            var.trace_add("write", lambda *_a: self._refresh_preview())

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Control-Return>", lambda _e: self._apply())
        self._refresh_preview()
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.grab_set()
        self.max_gap_entry.focus_set()

    def _pick_preset(self, value: str) -> None:
        self.mode_var.set("limit")
        self.max_gap_var.set(value)

    def _parse_params(self) -> tuple[float | None, float, int, list[int] | None]:
        mode = self.mode_var.get()
        if mode == "all":
            max_gap: float | None = None
        else:
            raw_max = self.max_gap_var.get().strip()
            try:
                max_gap = float(raw_max)
            except ValueError as exc:
                raise ValueError("最大填补间隔请输入有效数字，例如 0.50") from exc
            if not math.isfinite(max_gap) or max_gap <= 0:
                raise ValueError("最大填补间隔必须大于 0 秒")

        raw_keep = self.keep_gap_var.get().strip()
        try:
            keep_ms = float(raw_keep)
        except ValueError as exc:
            raise ValueError("衔接保留间隙请输入整数或小数毫秒，例如 0") from exc
        if not math.isfinite(keep_ms) or keep_ms < 0:
            raise ValueError("衔接保留间隙不能为负数")
        keep_gap = round(keep_ms / 1000.0, 3)

        scope = self.scope_var.get()
        if scope == "selected" and self._has_multi:
            return max_gap, keep_gap, 0, self._selected_indices
        start_index = (
            self._selected_index
            if scope == "from_selected" and self._selected_index is not None
            else 0
        )
        return max_gap, keep_gap, start_index, None

    def _refresh_preview(self) -> None:
        is_limit = self.mode_var.get() == "limit"
        self.max_gap_entry.state(["!disabled"] if is_limit else ["disabled"])
        try:
            max_gap, keep_gap, start_index, indices = self._parse_params()
            report = preview_fill_text_gaps(
                self._segments,
                max_gap=max_gap,
                keep_gap=keep_gap,
                start_index=start_index,
                indices=indices,
            )
        except ValueError as exc:
            self.error_label.configure(text=str(exc))
            self.preview_label.configure(
                text="请修正上方参数后查看预计影响。",
                background=COLORS["surface_alt"],
                foreground=COLORS["fg_secondary"],
            )
            self.apply_btn.state(["disabled"])
            return

        self.error_label.configure(text="")
        if report.filled_count > 0:
            parts = [
                f"预计填补 {report.filled_count} 处空隙（累计延长 {report.total_filled_seconds:.2f} 秒）"
            ]
            if report.skipped_long_count > 0:
                parts.append(f"保留 {report.skipped_long_count} 处较长间奏")
            if report.skipped_overlap_count > 0:
                parts.append(f"跳过 {report.skipped_overlap_count} 处重叠")
            self.preview_label.configure(
                text="，".join(parts) + "。",
                background=COLORS["surface_mint"],
                foreground=COLORS["success"],
            )
            self.apply_btn.state(["!disabled"])
        else:
            self.preview_label.configure(
                text="当前条件下没有可填补的空隙。",
                background=COLORS["surface_alt"],
                foreground=COLORS["fg_secondary"],
            )
            self.apply_btn.state(["disabled"])

    def _apply(self) -> None:
        if self.apply_btn.instate(["disabled"]):
            return
        try:
            max_gap, keep_gap, start_index, indices = self._parse_params()
        except ValueError as exc:
            self.error_label.configure(text=str(exc))
            return
        new_segs, report = fill_text_gaps(
            self._segments,
            max_gap=max_gap,
            keep_gap=keep_gap,
            start_index=start_index,
            indices=indices,
        )
        if report.filled_count <= 0:
            self.destroy()
            return
        label = f"填充文本空隙 {report.filled_count} 处"
        self._on_apply(new_segs, label, report)
        self.destroy()


class ShiftTimingDialog(tk.Toplevel):
    """Dialog for shifting all lines or selected/ranged lines."""

    def __init__(
        self,
        root: tk.Misc,
        theme: Theme,
        segments: list[dict[str, Any]],
        selected_index: int | None,
        on_apply: Callable[[list[dict[str, Any]], str], None],
        selected_indices: Sequence[int] | None = None,
    ) -> None:
        super().__init__(root)
        self.title("整体偏移时间轴")
        self.transient(root)
        self.configure(background=COLORS["bg"])
        self.resizable(False, False)
        self._segments = segments
        self._selected_index = selected_index
        self._selected_indices = sorted(
            {
                int(i)
                for i in (selected_indices if selected_indices is not None else ([] if selected_index is None else [selected_index]))
                if 0 <= int(i) < len(segments)
            }
        )
        self._has_multi = len(self._selected_indices) >= 2
        self._on_apply = on_apply

        self.offset_ms_var = tk.StringVar(value="0")
        self.scope_var = tk.StringVar(value="selected" if self._has_multi else "all")

        body = ttk.Frame(self, style="Page.TFrame", padding=18)
        body.grid(sticky="nsew")
        body.columnconfigure(0, weight=1)

        ttk.Label(
            body,
            text="正数将字幕整体延后，负数将字幕整体提前；可随时按 Ctrl+Z 撤销。",
            style="PageCaption.TLabel",
            wraplength=420,
            justify="left",
        ).grid(row=0, column=0, sticky="w", pady=(0, SPACE["md"]))

        box = ttk.Frame(body, style="CardShell.TFrame", padding=12)
        box.grid(row=1, column=0, sticky="ew", pady=(0, SPACE["sm"]))

        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 8))
        ttk.Label(row, text="偏移量（毫秒）", style="FieldLabel.TLabel").pack(side="left")
        self.offset_entry = ttk.Entry(
            row, textvariable=self.offset_ms_var, width=9, style="Field.TEntry"
        )
        self.offset_entry.pack(side="left", padx=(8, 4))
        ttk.Label(row, text="ms", style="CardHint.TLabel").pack(side="left")

        preset_row = ttk.Frame(box, style="Card.TFrame")
        preset_row.pack(fill="x", pady=(0, 8))
        for val in (-200, -100, -50, 50, 100, 200):
            theme.button(
                preset_row,
                f"{val:+d}ms",
                lambda v=val: self.offset_ms_var.set(str(v)),
                "tool",
            ).pack(side="left", padx=(0, 4))

        if self._has_multi:
            ttk.Radiobutton(
                box,
                text=f"仅已选中的 {len(self._selected_indices)} 句（{format_index_range(self._selected_indices)}）",
                variable=self.scope_var,
                value="selected",
                style="Option.TCheckbutton",
            ).pack(anchor="w")
        ttk.Radiobutton(
            box,
            text=f"全部字幕行（第 1–{len(segments)} 行）",
            variable=self.scope_var,
            value="all",
            style="Option.TCheckbutton",
        ).pack(anchor="w")
        sel_text = (
            f"仅当前选中行及之后（第 {selected_index + 1}–{len(segments)} 行）"
            if selected_index is not None
            else "仅当前选中行及之后（请先在表格选中一行）"
        )
        self.from_sel_radio = ttk.Radiobutton(
            box,
            text=sel_text,
            variable=self.scope_var,
            value="from_selected",
            style="Option.TCheckbutton",
        )
        self.from_sel_radio.pack(anchor="w")
        if selected_index is None:
            self.from_sel_radio.state(["disabled"])

        self.preview_label = ttk.Label(body, text="", style="Status.TLabel")
        self.preview_label.grid(row=2, column=0, sticky="w", pady=(0, SPACE["xs"]))

        self.error_label = ttk.Label(body, text="", style="Editor.FieldError.TLabel")
        self.error_label.grid(row=3, column=0, sticky="w", pady=(0, SPACE["xs"]))

        bar = ttk.Frame(body, style="Page.TFrame")
        bar.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.apply_btn = theme.button(bar, "应用偏移", self._apply, "primary")
        self.apply_btn.pack(side="right")
        self.cancel_btn = theme.button(bar, "取消", self.destroy, "secondary")
        self.cancel_btn.pack(side="right", padx=(0, 8))

        for var in (self.offset_ms_var, self.scope_var):
            var.trace_add("write", lambda *_a: self._refresh_preview())

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Control-Return>", lambda _e: self._apply())
        self._refresh_preview()
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.grab_set()
        self.offset_entry.focus_set()

    def _parse_params(self) -> tuple[float, int, list[int] | None]:
        raw = self.offset_ms_var.get().strip()
        try:
            ms = float(raw)
        except ValueError as exc:
            raise ValueError("偏移量请输入整数或小数毫秒，例如 -150 或 100") from exc
        if not math.isfinite(ms):
            raise ValueError("偏移量必须是有效数字")
        scope = self.scope_var.get()
        if scope == "selected" and self._has_multi:
            return ms / 1000.0, 0, self._selected_indices
        start_index = (
            self._selected_index
            if scope == "from_selected" and self._selected_index is not None
            else 0
        )
        return ms / 1000.0, start_index, None

    def _effective_shift(
        self, delta: float, start_index: int, indices: list[int] | None
    ) -> tuple[list[dict], float]:
        new_segs = shift_segments(
            self._segments, delta, start_index=start_index, indices=indices
        )
        candidates = (
            [i for i in indices if 0 <= i < len(self._segments)]
            if indices is not None
            else ([start_index] if 0 <= start_index < len(self._segments) else [])
        )
        if not candidates:
            return new_segs, 0.0
        first = min(candidates)
        eff = round(float(new_segs[first]["start"]) - float(self._segments[first]["start"]), 3)
        return new_segs, eff

    def _refresh_preview(self) -> None:
        try:
            delta, start_index, indices = self._parse_params()
        except ValueError as exc:
            self.error_label.configure(text=str(exc))
            self.preview_label.configure(text="")
            self.apply_btn.state(["disabled"])
            return

        self.error_label.configure(text="")
        if abs(delta) < 1e-6:
            self.preview_label.configure(text="请输入非零偏移量。")
            self.apply_btn.state(["disabled"])
            return
        _new_segs, eff = self._effective_shift(delta, start_index, indices)
        if abs(eff) < 1e-6:
            self.preview_label.configure(text="受相邻句或 00:00.000 边界限制，无法继续偏移。")
            self.apply_btn.state(["disabled"])
            return
        direction = "延后" if eff > 0 else "提前"
        target_desc = (
            f"已选中的 {format_index_range(indices)}"
            if indices is not None
            else f"第 {start_index + 1}–{len(self._segments)} 行"
        )
        note = "（已按边界限制）" if abs(eff) < abs(delta) - 1e-6 else ""
        self.preview_label.configure(
            text=f"将把{target_desc}整体{direction} {abs(eff):.3f} 秒{note}。"
        )
        self.apply_btn.state(["!disabled"])

    def _apply(self) -> None:
        if self.apply_btn.instate(["disabled"]):
            return
        try:
            delta, start_index, indices = self._parse_params()
        except ValueError as exc:
            self.error_label.configure(text=str(exc))
            return
        if abs(delta) < 1e-6:
            self.destroy()
            return
        new_segs, eff = self._effective_shift(delta, start_index, indices)
        if abs(eff) < 1e-6:
            self.destroy()
            return
        label = f"整体偏移 {eff:+.3f}s"
        self._on_apply(new_segs, label)
        self.destroy()
