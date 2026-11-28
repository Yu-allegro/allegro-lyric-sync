"""A compact, read-only timing table with row-scoped manual-track editing."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from allegro_lyric_sync.caption_out import parse_tracks, srt_ts
from allegro_lyric_sync.project import LyricProject
from allegro_lyric_sync.ui_theme import COLORS, Theme


class ProjectPreview(ttk.Frame):
    def __init__(self, parent, theme: Theme, edit: Callable[[int], None]):
        super().__init__(parent, style='Card.TFrame')
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._edit = edit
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
                                  selectmode='browse', style='Lyrics.Treeview')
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
        self.empty = ttk.Label(self, text='先选择日文歌词；中文、罗马音和英文可稍后补充。',
                               style='CardHint.TLabel', anchor='center', wraplength=420)
        self.empty.place(relx=.5, rely=.6, anchor='center')

    def edit_selected(self):
        selected = self.table.selection()
        if not self.locked and selected:
            self._edit(int(selected[0]))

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
        scroll = self.table.yview()[0]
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
            chosen = selection[0] if selection and self.table.exists(selection[0]) else self.table.get_children()[0]
            self.table.selection_set(chosen)
            self.table.focus(chosen)
            self.table.yview_moveto(scroll)
        else:
            self.empty.configure(text='没有低置信行；仍建议结合原视频校对。' if count else
                                 '先选择日文歌词；中文、罗马音和英文可稍后补充。')
            self.empty.place(relx=.5, rely=.6, anchor='center')


class RowEditor(tk.Toplevel):
    def __init__(self, root, theme: Theme, project: LyricProject, index: int,
                 apply: Callable[[dict[str, str]], None]):
        super().__init__(root)
        self.title(f'第 {index+1} 行 · 逐行校对')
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
        ttk.Label(body, text=f'第 {index+1} 行    {timing}', style='Status.TLabel').grid(sticky='w', pady=(0, 10))
        for row, (key, label) in enumerate((('ja', '日文（只读）'), ('zh', '中文'),
                                            ('romaji', '罗马音（可修改；留空使用自动读音）'), ('en', '英文')), 1):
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
        self.error.grid(row=5, sticky='w')

        def save():
            result = {k: entry.get('1.0', 'end-1c').strip() for k, entry in self.fields.items()}
            if any('\n' in value or '\r' in value for value in result.values()):
                self.error.configure(text='每个轨道只能写这一句；请去掉换行后再应用。')
                return
            if used_automatic and result['romaji'] == automatic_romaji:
                result['romaji'] = ''
            apply(result)
            self.destroy()

        bar = ttk.Frame(body, style='Page.TFrame')
        bar.grid(row=6, sticky='ew', pady=(8, 0))
        ttk.Label(bar, text='应用后请保存工程，原 .txt 不变。', style='Hint.TLabel').pack(side='left')
        theme.button(bar, '应用', save, 'primary').pack(side='right')
        self.bind('<Escape>', lambda event: self.destroy())
        self.bind('<Control-Return>', lambda event: save())
        self.update_idletasks()
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.grab_set()
        self.fields['zh'].focus_set()
