"""Exercise real Tk widgets, persistence and export without loading models."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path

import pytest

from allegro_lyric_sync.gui import App
from allegro_lyric_sync.pipeline import SyncOutcome
from allegro_lyric_sync.project import LyricProject, load_project
from allegro_lyric_sync.project_view import RowEditor
from allegro_lyric_sync.timeline_view import GapFillDialog, ShiftTimingDialog


@pytest.fixture(scope='module')
def tk_root():
    # Match the application's one-interpreter lifetime. Repeatedly unloading
    # Tk/tkdnd in one Windows process can fail while reopening Tcl libraries.
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(tk_root):
    root = tk_root
    result = App(root)
    yield result
    for callback in root.tk.splitlist(root.tk.call('after', 'info')):
        root.after_cancel(callback)
    for child in root.winfo_children():
        child.destroy()


@pytest.fixture
def aligned(tmp_path):
    project = LyricProject(outdir=str(tmp_path), formats=['srt'], open_when_done=False)
    project.paths['media'] = str(tmp_path/'missing.mp4')
    project.texts['ja'] = ['星', '歌']
    project.texts['zh'] = ['星星', '歌声']
    project.accept_alignment(SyncOutcome(
        segments=[dict(text='星', start=1, end=2, confidence=.001),
                  dict(text='歌', start=3, end=4, confidence=.5)],
        depth='heavy', engine='owsm', alignment_text='heavy',
    ))
    return project


def test_save_reopen_edit_and_export_without_inference(app, aligned, tmp_path, monkeypatch):
    aligned.outcome.segments[0]['pron'] = {'romaji': 'hoshi'}
    app._adopt_project(aligned)
    target = tmp_path/'song.pjsk.json'
    monkeypatch.setattr('allegro_lyric_sync.project_actions.filedialog.asksaveasfilename', lambda **k: str(target))
    assert app._save_project()
    assert not app.project_dirty
    # Use the real row dialog and its apply button.
    app._edit_row(0)
    editor = next(w for w in app.root.winfo_children() if isinstance(w, RowEditor))
    assert editor.fields['romaji'].get('1.0', 'end-1c') == 'hoshi'
    editor.fields['zh'].delete('1.0', 'end')
    editor.fields['zh'].insert('1.0', '修改后的中文')
    buttons = []

    def visit(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == 'TButton' and child.cget('text') == '应用':
                buttons.append(child)
            visit(child)

    visit(editor)
    buttons[0].invoke()
    assert app.project.texts['zh'][0] == '修改后的中文'
    assert app.project.texts['romaji'] is None
    assert app.project_dirty
    assert app._save_project()
    app._adopt_project(load_project(target), target)
    assert app.preview.table.item('0', 'values')[3] == '修改后的中文'
    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', lambda *a, **k: pytest.fail('inference invoked'))
    app._primary_action()
    srt = (tmp_path/'missing.srt').read_text(encoding='utf-8')
    assert '修改后的中文' in srt and '00:00:01,000 --> 00:00:02,000' in srt
    assert app.project.outcome.segments[0]['start'] == 1


def test_preview_and_low_confidence_filter(app, aligned):
    aligned.tracks = '日中'
    app._adopt_project(aligned)
    assert app.preview.table.cget('displaycolumns') == ('index', 'time', 'ja', 'zh')
    assert len(app.preview.table.get_children()) == 2
    app.preview.only_low.set(True)
    app.preview.show(app.project)
    assert app.preview.table.get_children() == ('0',)
    assert '!' in app.preview.table.item('0', 'values')[0]


def test_failure_to_open_keeps_current_project(app, aligned, tmp_path, monkeypatch):
    app._adopt_project(aligned, dirty=True)
    broken = tmp_path/'broken.pjsk.json'
    broken.write_text('{broken', encoding='utf-8')
    monkeypatch.setattr('allegro_lyric_sync.project_actions.filedialog.askopenfilename', lambda **k: str(broken))
    monkeypatch.setattr('allegro_lyric_sync.project_actions.messagebox.showerror', lambda *a, **k: None)
    app._open_project()
    assert app.project == aligned and app.project_dirty
    assert app._logs_visible


def test_cancel_save_keeps_dirty_state(app, aligned, monkeypatch):
    app._adopt_project(aligned, dirty=True)
    monkeypatch.setattr('allegro_lyric_sync.project_actions.filedialog.asksaveasfilename', lambda **k: '')
    monkeypatch.setattr('allegro_lyric_sync.project_actions.messagebox.askyesnocancel', lambda *a, **k: True)
    assert not app._confirm_discard()
    assert app.project_dirty


def test_changed_text_path_invalidates_old_timeline(app, aligned, tmp_path):
    app._adopt_project(aligned)
    source = tmp_path/'new.txt'
    source.write_text('新しい歌詞\n歌', encoding='utf-8')
    app.lyrics.set(str(source))
    app._refresh_preview()
    assert '重新打轴' in app.project.reuse_error()
    assert '开始打轴' in app.run_btn.cget('text')


def test_running_job_locks_project_actions(app, aligned, monkeypatch):
    app._adopt_project(aligned)
    app._job_active = True
    app._set_form_enabled(False)
    monkeypatch.setattr('allegro_lyric_sync.project_actions.filedialog.askopenfilename', lambda **k: pytest.fail('opened'))
    app._open_project()
    app._new_project()
    assert app.project == aligned
    assert app.project_save_btn.instate(['disabled'])
    assert app.preview.locked


def test_worker_retains_timeline_when_export_fails(aligned, monkeypatch):
    class FakeApp:
        msgq = queue.Queue()
        cancel = threading.Event()

    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', lambda *a, **k: aligned.outcome)

    def fail(*args):
        raise PermissionError('locked output')

    monkeypatch.setattr('allegro_lyric_sync.project.export_project', fail)
    app = FakeApp()
    App._run_worker(app, dict(project=aligned.clone(), media=aligned.paths['media'],
                             tracks='日中', formats=['srt'], depth='heavy'))
    messages = []
    while not app.msgq.empty():
        messages.append(app.msgq.get())
    assert any(kind == 'result' and payload.outcome == aligned.outcome for kind, payload in messages)
    assert any(kind == 'fail' for kind, payload in messages)


def test_worker_rejects_media_changed_during_alignment(aligned, monkeypatch):
    class FakeApp:
        msgq = queue.Queue()
        cancel = threading.Event()

    def changed(*args, **kwargs):
        Path(aligned.paths['media']).write_bytes(b'replaced during alignment')
        return aligned.outcome

    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', changed)
    app = FakeApp()
    App._run_worker(app, dict(project=aligned.clone(), media=aligned.paths['media'],
                             tracks='日中', formats=['srt'], depth='heavy'))
    messages = list(app.msgq.queue)
    assert not any(kind == 'result' for kind, _ in messages)
    assert any(kind == 'fail' and '视频文件发生变化' in payload for kind, payload in messages)


def test_failed_gui_save_keeps_unsaved_edits(app, aligned, tmp_path, monkeypatch):
    app._adopt_project(aligned, tmp_path/'song.pjsk.json', dirty=True)

    def fail(*args):
        raise PermissionError('locked project')

    monkeypatch.setattr('allegro_lyric_sync.project_actions.save_project', fail)
    monkeypatch.setattr('allegro_lyric_sync.project_actions.messagebox.showerror', lambda *a, **k: None)
    assert not app._save_project()
    assert app.project_dirty and app.project == aligned


def test_first_log_replaces_idle_placeholder(app):
    app.log.write('已写出 song.srt', 'OK')
    content = app.log.text.get('1.0', 'end-1c')
    assert content == '已写出 song.srt\n'


def test_completed_job_queue_updates_preview_and_export_action(app, aligned):
    app._adopt_project(LyricProject(open_when_done=False))
    app._job_active = True
    app.msgq.put(('result', aligned.clone()))
    app.msgq.put(('done', aligned.outdir))
    app._pump()
    assert app.project_dirty and not app._busy()
    assert '重新导出' in app.run_btn.cget('text')
    assert app.workspace_tabs.select() == str(app.preview_page)
    assert len(app.preview.table.get_children()) == 2


def test_opened_project_uses_snapshot_until_explicit_reload(app, aligned, tmp_path, monkeypatch):
    lyrics = tmp_path/'lyrics.txt'
    lyrics.write_text('新しい歌詞\n別の歌', encoding='utf-8')
    aligned.paths['lyrics'] = str(lyrics)
    app._adopt_project(aligned)
    assert app._capture_project().texts['ja'] == ['星', '歌']
    monkeypatch.setattr('allegro_lyric_sync.project_actions.messagebox.askyesno', lambda *a, **k: True)
    app._reload_inputs()
    assert app.project.texts['ja'] == ['新しい歌詞', '別の歌']
    assert app.project.reuse_error()


def test_missing_output_directory_can_be_replaced(app, aligned, tmp_path, monkeypatch):
    aligned.outdir = str(tmp_path/'unavailable'/'old')
    app._adopt_project(aligned)
    monkeypatch.setattr('allegro_lyric_sync.project_actions.filedialog.askdirectory', lambda **k: str(tmp_path))
    app._primary_action()
    assert (tmp_path/'missing.srt').is_file()
    assert app.project.outdir == str(tmp_path)
    assert app.project_dirty


def _find_button(widget, text):
    for child in widget.winfo_children():
        if child.winfo_class() == 'TButton' and child.cget('text') == text:
            return child
        found = _find_button(child, text)
        if found is not None:
            return found
    return None


def test_timeline_nudge_undo_redo_and_export(app, aligned, tmp_path, monkeypatch):
    app._adopt_project(aligned)
    app.preview.select_row(0)
    app.timeline.select_index(0)
    app.timeline.nudge_selected(end_delta=0.25)
    assert app.project.outcome.segments[0]['end'] == 2.25
    assert app.project_dirty

    app._undo_timing()
    assert app.project.outcome.segments[0]['end'] == 2.0

    app._redo_timing()
    assert app.project.outcome.segments[0]['end'] == 2.25

    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', lambda *a, **k: pytest.fail('inference invoked'))
    app._primary_action()
    srt = (tmp_path/'missing.srt').read_text(encoding='utf-8')
    assert '00:00:01,000 --> 00:00:02,250' in srt


def test_gap_fill_dialog_fills_short_gap_and_preserves_long_break(app, tmp_path, monkeypatch):
    project = LyricProject(outdir=str(tmp_path), formats=['srt'], open_when_done=False)
    project.paths['media'] = str(tmp_path/'missing.mp4')
    project.texts['ja'] = ['星', '歌', '夜']
    project.texts['zh'] = ['星星', '歌声', '夜晚']
    project.accept_alignment(SyncOutcome(
        segments=[
            dict(text='星', start=1.0, end=2.0, confidence=0.8),
            dict(text='歌', start=2.3, end=3.0, confidence=0.8),
            dict(text='夜', start=6.0, end=7.0, confidence=0.8),
        ],
        depth='heavy', engine='owsm', alignment_text='heavy',
    ))
    app._adopt_project(project)
    app._open_gap_fill()
    dlg = next(w for w in app.root.winfo_children() if isinstance(w, GapFillDialog))
    assert '预计填补 1 处空隙' in dlg.preview_label.cget('text')
    _find_button(dlg, '应用填充').invoke()

    assert app.project.outcome.segments[0]['end'] == 2.3
    assert app.project.outcome.segments[1]['end'] == 3.0

    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', lambda *a, **k: pytest.fail('inference invoked'))
    app._primary_action()
    srt = (tmp_path/'missing.srt').read_text(encoding='utf-8')
    assert '00:00:01,000 --> 00:00:02,300' in srt

    app._undo_timing()
    assert app.project.outcome.segments[0]['end'] == 2.0


def test_shift_dialog_and_row_editor_timing_update(app, aligned):
    app._adopt_project(aligned)
    app._open_shift_timing()
    dlg = next(w for w in app.root.winfo_children() if isinstance(w, ShiftTimingDialog))
    dlg.offset_ms_var.set('100')
    _find_button(dlg, '应用偏移').invoke()
    assert app.project.outcome.segments[0]['start'] == 1.1
    assert app.project.outcome.segments[1]['start'] == 3.1

    app._edit_row(0)
    editor = next(w for w in app.root.winfo_children() if isinstance(w, RowEditor))
    editor.start_var.set('00:01.250')
    editor.end_var.set('00:02.400')
    _find_button(editor, '应用').invoke()
    assert app.project.outcome.segments[0]['start'] == 1.25
    assert app.project.outcome.segments[0]['end'] == 2.4


def test_running_job_locks_timeline_controls(app, aligned):
    app._adopt_project(aligned)
    app._job_active = True
    app._project_controls_enabled(False)
    assert app.timeline.gap_fill_btn.instate(['disabled'])
    assert app.timeline.fill_selected_btn.instate(['disabled'])
    assert app.timeline.shift_btn.instate(['disabled'])


def test_multiselect_one_click_fill_selected_gaps_and_export(app, tmp_path, monkeypatch):
    project = LyricProject(outdir=str(tmp_path), formats=['srt'], open_when_done=False)
    project.paths['media'] = str(tmp_path / 'missing.mp4')
    project.texts['ja'] = ['星', '歌', '夜', '朝']
    project.texts['zh'] = ['星星', '歌声', '夜晚', '清晨']
    project.accept_alignment(SyncOutcome(
        segments=[
            dict(text='星', start=1.0, end=2.0, confidence=0.8),
            dict(text='歌', start=2.4, end=3.0, confidence=0.8),
            dict(text='夜', start=3.8, end=4.5, confidence=0.8),
            dict(text='朝', start=5.5, end=6.5, confidence=0.8),
        ],
        depth='heavy', engine='owsm', alignment_text='heavy',
    ))
    app._adopt_project(project)
    app.preview.select_rows([0, 1, 2], primary=0)
    app._on_table_select([0, 1, 2], 0)
    assert '填充选中空隙（2处）' == app.timeline.fill_selected_btn.cget('text')
    app.timeline.fill_selected_btn.invoke()

    # Rows 0->1 and 1->2 filled seamlessly; row 2->3 outside selection stays untouched.
    assert app.project.outcome.segments[0]['end'] == 2.4
    assert app.project.outcome.segments[1]['end'] == 3.8
    assert app.project.outcome.segments[2]['end'] == 4.5
    assert app.preview.selected_indices() == [0, 1, 2]

    monkeypatch.setattr('allegro_lyric_sync.job_process.sync_file_isolated', lambda *a, **k: pytest.fail('inference invoked'))
    app._primary_action()
    srt = (tmp_path / 'missing.srt').read_text(encoding='utf-8')
    assert '00:00:01,000 --> 00:00:02,400' in srt
    assert '00:00:02,400 --> 00:00:03,800' in srt
    assert '00:00:03,800 --> 00:00:04,500' in srt

    app._undo_timing()
    assert app.project.outcome.segments[0]['end'] == 2.0
    assert app.project.outcome.segments[1]['end'] == 3.0


def test_gap_fill_dialog_defaults_to_selected_scope_on_multiselect(app, tmp_path):
    project = LyricProject(outdir=str(tmp_path), formats=['srt'], open_when_done=False)
    project.paths['media'] = str(tmp_path / 'missing.mp4')
    project.texts['ja'] = ['星', '歌', '夜']
    project.texts['zh'] = ['星星', '歌声', '夜晚']
    project.accept_alignment(SyncOutcome(
        segments=[
            dict(text='星', start=1.0, end=2.0, confidence=0.8),
            dict(text='歌', start=3.2, end=4.0, confidence=0.8),
            dict(text='夜', start=5.0, end=6.0, confidence=0.8),
        ],
        depth='heavy', engine='owsm', alignment_text='heavy',
    ))
    app._adopt_project(project)
    app.preview.select_rows([0, 1], primary=0)
    app._open_gap_fill()
    dlg = next(w for w in app.root.winfo_children() if isinstance(w, GapFillDialog))
    assert dlg.scope_var.get() == 'selected'
    assert '预计填补 1 处空隙' in dlg.preview_label.cget('text')
    _find_button(dlg, '应用填充').invoke()
    assert app.project.outcome.segments[0]['end'] == 3.2
    assert app.project.outcome.segments[1]['end'] == 4.0
