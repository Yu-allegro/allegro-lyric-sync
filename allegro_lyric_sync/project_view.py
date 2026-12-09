"""Timing preview table with selection sync and row-scoped text/timing editing."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk
from typing import Any

from allegro_lyric_sync.caption_out import parse_tracks, srt_ts
from allegro_lyric_sync.project import LyricProject
from allegro_lyric_sync.timing_edit import format_ms_ts, parse_ts
from allegro_lyric_sync.ui_theme import COLORS, Theme


class ProjectPreview(ttk.Frame):
    def __init__(
        self,
        parent,
        theme: Theme,
        edit: Callable[[int], None],
        on_select: Callable[[list[int], int | None], None] | None = None,
    ):
        super().__init__(parent, style='Card.TFrame')
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._edit = edit
        self._on_select = on_select
        self._suppress_select = False
        self.project = LyricProject()
        self.only_low = tk.BooleanVar(value=False)
        self.locked = False
        toolbar = ttk.Frame(self, style='Card.TFrame', padding=(12, 6))
        toolbar.grid(row=0, column=0, columnspan=2, sticky='ew')
        self.summary = ttk.Label(toolbar, text='导入歌词后，在这里逐行核对', style='CardHint.TLabel')
        self.summary.pack(side='left')
        self.edit_button = theme.button(toolbar, '查看 / 编辑选中行', self.edit_selected, 'secondary')
        self.edit_button.pack(side='right')
        self.filter_button = ttk.Checkbutton(
            toolbar, text='仅低置信', variable=self.only_low,
            command=lambda: self.show(self.project), style='Option.TCheckbutton',
        )
        self.filter_button.pack(side='right', padx=8)
        columns = ('index', 'time', 'ja', 'zh', 'romaji', 'en')
        self.table = ttk.Treeview(self, columns=columns, show='headings', height=3,
                                  selectmode='extended', style='Lyrics.Treeview')
        scale = max(1.0, theme.fonts['body'].measure('00000000') / 64)
        for key, label, width in zip(columns,
                                    ('行', '起止时间', '日文', '中文', '罗马音', '英文'),
                                    (48, 220, 230, 230, 190, 190), strict=True):
            self.table.heading(key, text=label)
            self.table.column(key, width=round(width*scale), minwidth=round(width*scale),
                              stretch=key in ('ja', 'zh'))
        self.table.grid(row=1, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(self, command=self.table.yview)
        vertical.grid(row=1, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(self, orient='horizontal', command=self.table.xview)
        horizontal.grid(row=2, column=0, sticky='ew')
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.table.tag_configure('low', foreground=COLORS['warning'], background=COLORS['warning_soft'])
        self.table.tag_configure('odd', background=COLORS['surface_alt'])
        self.table.bind('<Double-1>', lambda event: self.edit_selected())
        self.table.bind('<Return>', lambda event: self.edit_selected())
        self.table.bind('<Control-a>', self._select_all)
        self.table.bind('<<TreeviewSelect>>', self._handle_select)
        self.empty = ttk.Label(self, text='先选择日文歌词；中文、罗马音和英文可稍后补充。',
                               style='CardHint.TLabel', anchor='center', wraplength=420)
        self.empty.place(relx=.5, rely=.6, anchor='center')

    def _select_all(self, _event=None):
        children = self.table.get_children()
        if not children:
            return 'break'
        self._suppress_select = True
        try:
            self.table.selection_set(children)
            if not self.table.focus() or self.table.focus() not in children:
                self.table.focus(children[0])
        finally:
            self._suppress_select = False
        self._handle_select()
        return 'break'

    def _handle_select(self, _event=None):
        if self._suppress_select or self._on_select is None:
            return
        self._on_select(self.selected_indices(), self.selected_index())

    def selected_indices(self) -> list[int]:
        return sorted(int(iid) for iid in self.table.selection())

    def selected_index(self) -> int | None:
        selection = self.table.selection()
        if not selection:
            return None
        focus = self.table.focus()
        if focus and focus in selection:
            return int(focus)
        return sorted(int(iid) for iid in selection)[0]

    def select_rows(self, indices: Sequence[int], primary: int | None = None) -> None:
        iids = [str(i) for i in sorted(set(indices)) if self.table.exists(str(i))]
        if not iids:
            return
        focus_iid = str(primary) if primary is not None and str(primary) in iids else iids[0]
        self._suppress_select = True
        try:
            self.table.selection_set(iids)
            self.table.focus(focus_iid)
            self.table.see(focus_iid)
        finally:
            self._suppress_select = False

    def select_row(self, index: int) -> None:
        self.select_rows([index], primary=index)

    def edit_selected(self):
        selected = self.selected_index()
        if not self.locked and selected is not None:
            self._edit(selected)

    def show(self, project: LyricProject) -> None:
        self.project = project
        try:
            tracks = parse_tracks(project.tracks)
        except ValueError:
            tracks = ('ja', 'zh', 'romaji', 'en')
        self.table.configure(displaycolumns=('index', 'time', 'ja', *(
            key for key in ('zh', 'romaji', 'en') if key in tracks
        )))
        selection = self.table.selection()
        prev_focus = self.table.focus()
        scroll = self.table.yview()[0]
        self._suppress_select = True
        try:
            self.table.delete(*self.table.get_children())
            texts = project.texts
            count = max((len(lines or []) for lines in texts.values()), default=0)
            valid = project.outcome is not None and not project.reuse_error()
            segments = project.outcome.segments if valid else []
            low_count = sum(s.get('confidence') is not None and s['confidence'] < .01 for s in segments)
            shown = 0
            for i in range(count):
                segment = segments[i] if i < len(segments) else {}
                low = segment.get('confidence') is not None and segment['confidence'] < .01
                if self.only_low.get() and valid and not low:
                    continue
                values = {k: lines[i] if lines is not None and i < len(lines) else ''
                          for k, lines in texts.items()}
                if not values['romaji']:
                    values['romaji'] = (segment.get('pron') or {}).get('romaji', '')
                def stamp(value):
                    full = srt_ts(value)
                    return full[3:] if full.startswith('00:') else full

                timing = f'{stamp(segment["start"])} – {stamp(segment["end"])}' if segment else '待打轴'
                self.table.insert('', 'end', iid=str(i), values=(f'{i+1} !' if low else i+1, timing, values['ja'], values['zh'],
                                                                values['romaji'], values['en']),
                                  tags=('low' if low else ('odd' if i % 2 else 'even'),))
                shown += 1
            errors = project.text_errors()
            if errors and count:
                summary = '行数未对应 · 点击「检查素材」查看原因'
            elif valid:
                summary = f'{len(segments)} 行已对齐 · {low_count} 行低置信，仅供校对参考'
            elif project.outcome:
                summary = project.reuse_error()
            else:
                summary = f'{count} 行待核对 · 双击一行查看完整内容' if count else '导入歌词后，在这里逐行核对'
            self.summary.configure(text=summary)
            self.filter_button.state(['!disabled'] if valid else ['disabled'])
            self.edit_button.state(['!disabled'] if count and not self.locked else ['disabled'])
            if shown:
                self.empty.place_forget()
                children = self.table.get_children()
                kept = [iid for iid in selection if self.table.exists(iid)]
                chosen = kept if kept else [children[0]]
                focus_iid = prev_focus if prev_focus in chosen else chosen[0]
                self.table.selection_set(chosen)
                self.table.focus(focus_iid)
                self.table.yview_moveto(scroll)
            else:
                self.empty.configure(text='没有低置信行；仍建议结合原视频校对。' if count else
                                     '先选择日文歌词；中文、罗马音和英文可稍后补充。')
                self.empty.place(relx=.5, rely=.6, anchor='center')
        finally:
            self._suppress_select = False


class RowEditor(tk.Toplevel):
    def __init__(self, root, theme: Theme, project: LyricProject, index: int,
                 apply: Callable[[dict[str, Any]], None]):
        super().__init__(root)
        self.title(f'第 {index+1} 行 · 逐行校对与调轴')
        self.transient(root)
        self.configure(background=COLORS['bg'])
        self.columnconfigure(0, weight=1)
        self.resizable(True, True)
        body = ttk.Frame(self, style='Page.TFrame', padding=16)
        body.grid(sticky='nsew')
        body.columnconfigure(0, weight=1)
        self.fields = {}
        values = {k: lines[index] if lines and index < len(lines) else ''
                  for k, lines in project.texts.items()}
        segment = (project.outcome.segments[index] if not project.reuse_error() and
                   index < len(project.outcome.segments) else {})
        automatic_romaji = (segment.get('pron') or {}).get('romaji', '')
        used_automatic = not values['romaji']
        if used_automatic:
            values['romaji'] = automatic_romaji
        timing = f'{srt_ts(segment["start"])} → {srt_ts(segment["end"])}' if segment else '尚无可用时间轴'
        ttk.Label(body, text=f'第 {index+1} 行    {timing}', style='Status.TLabel').grid(sticky='w', pady=(0, 8))

        self.start_var: tk.StringVar | None = None
        self.end_var: tk.StringVar | None = None
        initial_start_text = ''
        initial_end_text = ''
        if segment:
            initial_start_text = format_ms_ts(float(segment['start']))
            initial_end_text = format_ms_ts(float(segment['end']))
            self.start_var = tk.StringVar(value=initial_start_text)
            self.end_var = tk.StringVar(value=initial_end_text)
            time_row = ttk.Frame(body, style='Page.TFrame')
            time_row.grid(row=1, column=0, sticky='ew', pady=(0, 10))
            ttk.Label(time_row, text='开始时间', style='Editor.FieldLabel.TLabel').pack(side='left')
            self.start_entry = ttk.Entry(
                time_row, textvariable=self.start_var, width=12, style='Field.TEntry',
                font=theme.fonts['mono_small'],
            )
            self.start_entry.pack(side='left', padx=(6, 12))
            ttk.Label(time_row, text='结束时间', style='Editor.FieldLabel.TLabel').pack(side='left')
            self.end_entry = ttk.Entry(
                time_row, textvariable=self.end_var, width=12, style='Field.TEntry',
                font=theme.fonts['mono_small'],
            )
            self.end_entry.pack(side='left', padx=(6, 10))
            ttk.Label(time_row, text='格式如 01:23.450', style='Status.TLabel').pack(side='left')

        for row, (key, label) in enumerate((('ja', '日文（只读）'), ('zh', '中文'),
                                            ('romaji', '罗马音（可修改；留空使用自动读音）'), ('en', '英文')), 2):
            frame = ttk.Frame(body, style='Page.TFrame')
            frame.grid(row=row, column=0, sticky='ew', pady=(0, 8))
            ttk.Label(frame, text=label, style='Editor.FieldLabel.TLabel').pack(anchor='w')
            entry = tk.Text(frame, height=2, width=58, wrap='word', font=theme.fonts['body'],
                            background=COLORS['surface'], foreground=COLORS['fg'],
                            relief='flat', borderwidth=0, padx=7, pady=5,
                            highlightcolor=COLORS['accent'], highlightthickness=1,
                            highlightbackground=COLORS['border'])
            entry.pack(fill='x')
            entry.insert('1.0', values[key])
            if key == 'ja':
                entry.configure(state='disabled', background=COLORS['surface_alt'])
            else:
                self.fields[key] = entry
        self.error = ttk.Label(body, text='', style='Editor.FieldError.TLabel')
        self.error.grid(row=6, sticky='w')

        def save():
            result: dict[str, Any] = {
                k: entry.get('1.0', 'end-1c').strip() for k, entry in self.fields.items()
            }
            if any('\n' in value or '\r' in value for value in result.values()):
                self.error.configure(text='每个轨道只能写这一句；请去掉换行后再应用。')
                return
            if self.start_var is not None and self.end_var is not None:
                s_raw = self.start_var.get().strip()
                e_raw = self.end_var.get().strip()
                if s_raw != initial_start_text or e_raw != initial_end_text:
                    try:
                        new_start = parse_ts(s_raw)
                        new_end = parse_ts(e_raw)
                    except ValueError as exc:
                        self.error.configure(text=str(exc))
                        return
                    if new_end <= new_start:
                        self.error.configure(text='结束时间必须晚于开始时间。')
                        return
                    result['start'] = new_start
                    result['end'] = new_end
            if used_automatic and result['romaji'] == automatic_romaji:
                result['romaji'] = ''
            apply(result)
            self.destroy()

        bar = ttk.Frame(body, style='Page.TFrame')
        bar.grid(row=7, sticky='ew', pady=(8, 0))
        ttk.Label(bar, text='应用后请保存工程，原 .txt 不变。', style='Hint.TLabel').pack(side='left')
        theme.button(bar, '应用', save, 'primary').pack(side='right')
        self.bind('<Escape>', lambda event: self.destroy())
        self.bind('<Control-Return>', lambda event: save())
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.grab_set()
        self.fields['zh'].focus_set()
