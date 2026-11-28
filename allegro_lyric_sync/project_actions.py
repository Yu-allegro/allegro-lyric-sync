"""Project workflow actions for the Tk app; computation stays in job_process."""
from __future__ import annotations

from pathlib import Path
from tkinter import filedialog, messagebox

from allegro_lyric_sync.lyric_tracks import read_track_lines
from allegro_lyric_sync.project import PATH_KEYS, LyricProject, export_project, load_project, save_project
from allegro_lyric_sync.project_view import RowEditor


class ProjectActions:
    def _init_project(self):
        self.project = LyricProject()
        self.project_path: Path | None = None
        self.project_dirty = False
        self._syncing_project = False
        self._preview_after = None
        self._logs_visible = False
        self._log_animation = None
        self._form_visible = True
        self._job_active = False

    def _watch_project(self):
        for key in (*PATH_KEYS, 'tracks', 'depth', 'outdir', 'open_when_done'):
            getattr(self, key).trace_add('write', self._project_changed)
        for variable in self.fmt_vars.values():
            variable.trace_add('write', self._project_changed)
        self.root.bind('<Control-s>', lambda event: self._save_project())
        self.root.bind('<Control-o>', lambda event: self._open_project())
        self._render_project()

    def _busy(self):
        return self._job_active

    def _project_changed(self, *_args):
        if self._syncing_project:
            return
        self.project_dirty = True
        self._update_project_title()
        if self._preview_after:
            self.root.after_cancel(self._preview_after)
        self._preview_after = self.root.after(350, self._refresh_preview)

    def _capture_project(self, reload_files=False):
        project = self.project.clone()
        for key in PATH_KEYS:
            value = getattr(self, key).get().strip()
            value = str(Path(value).expanduser().resolve()) if value else ''
            changed = value != project.paths[key]
            if key != 'media' and (changed or reload_files):
                track = 'ja' if key == 'lyrics' else key
                project.texts[track] = read_track_lines(value) if value else ([] if track == 'ja' else None)
            project.paths[key] = value
        project.tracks = self.tracks.get().strip() or '日罗中英'
        project.formats = [k for k, v in self.fmt_vars.items() if v.get()]
        project.depth = self._depth_by_label.get(self.depth_combo.get(), 'heavy')
        directory = self.outdir.get().strip()
        project.outdir = str(Path(directory).expanduser().resolve()) if directory else ''
        project.open_when_done = self.open_when_done.get()
        return project

    def _refresh_preview(self):
        self._preview_after = None
        if self._busy():
            return
        try:
            self.project = self._capture_project()
            self._render_project()
        except (OSError, UnicodeError, ValueError) as exc:
            self.preview.summary.configure(text='素材未能读取，请检查路径或选择其他文件')
            self._set_status('素材未就绪', 'warning')
            self.run_btn.configure(text='开始打轴  Ctrl+Enter')
            self.run_btn.state(['disabled'])
            self.project_note.configure(text=str(exc)[:90])

    def _reload_inputs(self):
        if self._busy():
            return
        if any(self.project.texts.values()) and not messagebox.askyesno(
            '重新读取素材', '将重新读取当前 .txt，替换工程中的文本修改。继续吗？', parent=self.root
        ):
            return
        try:
            project = self._capture_project(reload_files=True)
            self.project = project
            self.project_dirty = True
            self._render_project()
        except (OSError, UnicodeError, ValueError) as exc:
            self._project_error('读取素材失败', exc)

    def _check_inputs(self):
        if self._busy():
            return
        try:
            self.project = self._capture_project()
            errors = self.project.text_errors()
            self._render_project()
            if errors:
                messagebox.showwarning('请检查素材', '\n'.join(errors), parent=self.root)
            else:
                self._set_status('行数已对应', 'success')
        except (OSError, UnicodeError, ValueError) as exc:
            self._project_error('检查素材失败', exc)

    def _render_project(self):
        self.preview.show(self.project)
        self._update_project_title()
        valid = not self.project.reuse_error()
        self.run_btn.configure(text='重新导出  Ctrl+Enter' if valid else '开始打轴  Ctrl+Enter')
        self.run_btn.state(['disabled'] if self._busy() else ['!disabled'])
        self.realign_btn.state(['!disabled'] if self.project.outcome and not self._busy() else ['disabled'])
        self.preview.locked = self._busy()
        if self.project.outcome:
            note = self.project.reuse_error() or '时间轴可复用 · 修改译文后可直接重新导出'
        else:
            note = '先核对歌词，再开始打轴'
        self.project_note.configure(text=note)

    def _update_project_title(self):
        title = self.project_path.name if self.project_path else '未命名工程'
        self.project_label.configure(text=title + (' · 未保存' if self.project_dirty else ''))
        self.root.title(f'{title}{" *" if self.project_dirty else ""} · Allegro Lyric Sync')

    def _edit_row(self, index):
        if self._busy():
            return
        if index >= len(self.project.texts['ja'] or []):
            messagebox.showwarning('请检查素材', '这行没有对应的日文歌词，请先修正轨道行数。', parent=self.root)
            return
        if self.project.text_errors():
            self._check_inputs()
            return

        def apply(values):
            n = len(self.project.texts['ja'])
            for key, value in values.items():
                if self.project.texts[key] is None:
                    if not value:
                        continue
                    self.project.texts[key] = [''] * n
                self.project.texts[key][index] = value
            self.project_dirty = True
            self._render_project()

        RowEditor(self.root, self.theme, self.project, index, apply)

    def _project_error(self, title, exc):
        self._set_status(title, 'error')
        self.log.write(f'{title}：{exc}', 'ERROR')
        self._toggle_logs(True)
        messagebox.showerror(title, str(exc), parent=self.root)

    def _save_project(self, save_as=False):
        if self._busy():
            return False
        try:
            project = self._capture_project()
            target = self.project_path if not save_as else None
            if target is None:
                name = filedialog.asksaveasfilename(
                    parent=self.root, title='保存歌词工程', defaultextension='.lyric.json',
                    initialfile=f'{project.stem}.lyric.json',
                    filetypes=[('歌词工程', '*.lyric.json *.pjsk.json')],
                )
                if not name:
                    return False
                target = Path(name)
            save_project(project, target)
            self.project, self.project_path, self.project_dirty = project, target, False
            self._render_project()
            self._set_status('工程已保存', 'success')
            return True
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            self._project_error('保存工程失败', exc)
            return False

    def _confirm_discard(self):
        if not self.project_dirty:
            return True
        answer = messagebox.askyesnocancel(
            '保存当前工程？', '当前工程有未保存的修改。是否先保存？', parent=self.root,
        )
        if answer is None:
            return False
        return self._save_project() if answer else True

    def _open_project(self):
        if self._busy():
            return
        name = filedialog.askopenfilename(parent=self.root, title='打开歌词工程',
                                          filetypes=[('歌词工程', '*.lyric.json *.pjsk.json'), ('JSON', '*.json')])
        if not name:
            return
        # Validate before prompting to replace the current work.
        try:
            loaded = load_project(Path(name))
        except (OSError, UnicodeError, ValueError) as exc:
            self._project_error('打开工程失败', exc)
            return
        if self._confirm_discard():
            self._adopt_project(loaded, Path(name))

    def _adopt_project(self, project, path=None, dirty=False):
        if self._preview_after:
            self.root.after_cancel(self._preview_after)
            self._preview_after = None
        self._syncing_project = True
        try:
            self.project, self.project_path, self.project_dirty = project, path, dirty
            for key in PATH_KEYS:
                getattr(self, key).set(project.paths[key])
            self.tracks.set(project.tracks)
            self.outdir.set(project.outdir)
            self.open_when_done.set(project.open_when_done)
            for key, variable in self.fmt_vars.items():
                variable.set(key in project.formats)
            label = next((k for k, v in self._depth_by_label.items() if v == project.depth), '完整')
            self.depth_combo.set(label)
            self._sync_depth_hint()
            for field in (self.f_media, self.f_lyrics, self.f_romaji, self.f_zh, self.f_en, self.f_outdir):
                field.set_error('')
        finally:
            self._syncing_project = False
        self.preview.only_low.set(False)
        self._render_project()
        if project.outcome:
            self._toggle_form(False)
        self.progress.configure(value=100 if not project.reuse_error() else 0)
        self.stage_label.configure(text='可直接重新导出' if not project.reuse_error() else '等待开始')
        self._set_status('工程已打开' if path else '时间轴已就绪', 'success')

    def _primary_action(self):
        if self._busy():
            return
        try:
            self.project = self._capture_project()
        except (OSError, UnicodeError, ValueError) as exc:
            self._project_error('读取素材失败', exc)
            return
        if self.project.reuse_error():
            self._start()
        else:
            self._export_current()

    def _confirm_export(self, project):
        # Missing original directories are common when opening a saved project
        # on another machine. Export must never depend on the original media.
        directory = Path(project.outdir or Path(project.paths['media']).parent)
        if not directory.is_dir():
            name = filedialog.askdirectory(parent=self.root, title='选择字幕输出目录')
            if not name:
                return False
            self.outdir.set(name)
            project.outdir = name
        targets = project.export_paths()
        if self.project_path and any(t.resolve() == self.project_path.resolve() for t in targets):
            raise ValueError('字幕输出路径与工程文件相同，请更换输出目录')
        existing = [p.name for p in targets if p.exists()]
        if existing and not messagebox.askyesno(
            '替换已有字幕？', '以下文件已存在：\n' + '\n'.join(existing) + '\n\n是否替换？', parent=self.root,
        ):
            return False
        return True

    def _export_current(self):
        if self._busy():
            return
        try:
            project = self._capture_project()
            project.blocks()  # Reject stale alignment and mismatched tracks first.
            if not self._confirm_export(project):
                return
            written = export_project(project)
            self.project = project
            self._render_project()
            self._set_status('字幕已导出', 'success')
            self.stage_label.configure(text=f'已导出 {len(written)} 个文件')
            for path in written:
                self.log.write(f'已写出 {path}', 'OK')
            self.open_btn.state(['!disabled'])
            if self.open_when_done.get():
                self._open_outdir(str(written[0].parent))
        except (OSError, UnicodeError, ValueError) as exc:
            self._project_error('导出失败', exc)

    def _toggle_form(self, visible=None):
        self._form_visible = not self._form_visible if visible is None else visible
        self.workspace_tabs.select(self.material_page if self._form_visible else self.preview_page)

    def _new_project(self):
        if not self._busy() and self._confirm_discard():
            self._adopt_project(LyricProject())
            self._toggle_form(True)
            self.log.clear()
            self._set_status('请选择素材', 'idle')
            self.stage_label.configure(text='等待开始')
            self.progress.configure(value=0)

    def _toggle_logs(self, visible=None):
        self._logs_visible = not self._logs_visible if visible is None else visible
        self.log_toggle.configure(text='收起详细日志' if self._logs_visible else '展开详细日志')
        # 120 ms expansion gives the drawer a visible origin; no ongoing animation.
        if self._log_animation:
            self.root.after_cancel(self._log_animation)
        start = self.log_host.winfo_height() if self.log_host.winfo_ismapped() else 0
        target = min(140, max(80, self.root.winfo_height() // 6)) if self._logs_visible else 0
        self.log_host.grid()

        def frame(step=1):
            height = round(start + (target-start) * step/6)
            self.log_host.configure(height=max(1, height))
            if step < 6:
                self._log_animation = self.root.after(20, lambda: frame(step+1))
            else:
                self._log_animation = None
                if not self._logs_visible:
                    self.log_host.grid_remove()

        frame()

    def _project_controls_enabled(self, enabled):
        for button in (self.project_new_btn, self.project_open_btn, self.project_save_btn, self.project_save_as_btn,
                       self.reload_btn, self.check_btn, self.realign_btn):
            button.state(['!disabled'] if enabled else ['disabled'])
        self.preview.locked = not enabled
        self.preview.edit_button.state(['!disabled'] if enabled else ['disabled'])
        if enabled:
            self._render_project()
