"""Projects must retain timings and remain exportable without source media."""
from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from allegro_lyric_sync.pipeline import SyncCancelled, SyncOutcome
from allegro_lyric_sync.project import LyricProject, export_project, load_project, save_project


@pytest.fixture
def project(tmp_path):
    media = tmp_path/'歌曲.mp4'
    media.write_bytes(b'media')
    value = LyricProject(outdir=str(tmp_path/'exports'), formats=['srt', 'ass', 'json'])
    value.paths['media'] = str(media)
    value.texts['ja'] = ['星を探して', 'また会おう']
    value.texts['zh'] = ['寻找星星', '再会吧']
    value.accept_alignment(SyncOutcome(
        segments=[dict(text='星を探して', start=1.25, end=3.5, confidence=.005),
                  dict(text='また会おう', start=5, end=6, confidence=.5)],
        depth='heavy', engine='owsm', alignment_text='heavy-2pass',
    ))
    return value


@pytest.mark.parametrize("field", ["text", "pron", "words", "pron_segs"])
def test_reject_multiline_alignment(project, tmp_path, field):
    project.outcome.segments[0][field] = "first\r\nsecond" if field == "text" else {"ja": "a\nb"}
    with pytest.raises(ValueError, match="换行"):
        save_project(project, tmp_path / "bad.lyric.json")


def test_round_trip_survives_missing_sources(project, tmp_path):
    target = tmp_path/'歌曲.pjsk.json'
    save_project(project, target)
    (tmp_path/'歌曲.mp4').unlink()
    restored = load_project(target)
    assert restored == project
    assert not restored.reuse_error()
    written = export_project(restored)
    assert len(written) == 3
    assert '00:00:01,250 --> 00:00:03,500' in written[0].read_text(encoding='utf-8')


def test_translation_edit_reuses_exact_timings(project, tmp_path):
    original = asdict(project.outcome)
    project.texts['zh'][0] = '新的中文字幕'
    project.tracks = '日中'
    written = export_project(project)
    assert '新的中文字幕' in written[0].read_text(encoding='utf-8')
    assert asdict(project.outcome) == original


@pytest.mark.parametrize('change', ['japanese', 'media_path', 'media_contents'])
def test_changed_alignment_input_prevents_export(project, tmp_path, change):
    if change == 'japanese':
        project.texts['ja'][0] = '違う歌詞'
    elif change == 'media_path':
        project.paths['media'] = str(tmp_path/'another.mp4')
    else:
        (tmp_path/'歌曲.mp4').write_bytes(b'different media')
    assert project.reuse_error()
    with pytest.raises(ValueError, match='重新打轴'):
        export_project(project)
    assert not (tmp_path/'exports').exists()


def test_mismatch_can_be_saved_as_draft_but_not_exported(project, tmp_path):
    project.texts['zh'].append('多余的行')
    target = tmp_path/'draft.pjsk.json'
    save_project(project, target)
    assert len(load_project(target).texts['zh']) == 3
    with pytest.raises(ValueError, match='逐行对应'):
        export_project(project)


@pytest.mark.parametrize('change', ['version', 'nan', 'negative', 'lyrics', 'tracks', 'paths', 'pron'])
def test_invalid_project_rejected(project, tmp_path, change):
    target = tmp_path/'project.pjsk.json'
    save_project(project, target)
    data = json.loads(target.read_text(encoding='utf-8'))
    if change == 'version':
        data['version'] = 999
    elif change == 'nan':
        data['project']['outcome']['segments'][0]['start'] = float('nan')
    elif change == 'negative':
        data['project']['outcome']['segments'][0]['end'] = -1
    elif change == 'lyrics':
        data['project']['outcome']['segments'][0]['text'] = '不一致'
    elif change == 'tracks':
        data['project']['texts']['ja'] = 'not a list'
    elif change == 'pron':
        data['project']['outcome']['segments'][0]['pron'] = ['invalid']
    else:
        data['project']['paths'] = []
    target.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError):
        load_project(target)


def test_failed_save_preserves_previous_project(project, tmp_path, monkeypatch):
    from pathlib import Path

    target = tmp_path/'project.pjsk.json'
    save_project(project, target)
    original = target.read_bytes()
    project.texts['zh'][0] = '修改'

    def fail(*args):
        raise PermissionError('locked')

    monkeypatch.setattr(Path, 'replace', fail)
    with pytest.raises(PermissionError):
        save_project(project, target)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob('*.tmp'))


def test_export_render_failure_does_not_overwrite_existing(project, tmp_path, monkeypatch):
    from allegro_lyric_sync import project as module

    outputs = export_project(project)
    original = outputs[0].read_bytes()
    project.texts['zh'][0] = '修改'

    def fail(*args):
        raise ValueError('render failed')

    monkeypatch.setitem(module.FORMATS, 'ass', (fail, 'ass'))
    with pytest.raises(ValueError):
        export_project(project)
    assert outputs[0].read_bytes() == original
    assert not list((tmp_path/'exports').glob('*.tmp'))


def test_cancelled_export_cleans_staged_files(project, tmp_path):
    with pytest.raises(SyncCancelled):
        export_project(project, lambda: True)
    assert not (tmp_path/'exports').exists()


def test_empty_draft_round_trip(tmp_path):
    target = tmp_path/'empty.pjsk.json'
    project = LyricProject()
    save_project(project, target)
    assert load_project(target) == project


def test_rollback_failure_preserves_backup(project, tmp_path, monkeypatch):
    from pathlib import Path

    outputs = export_project(project)
    first, second = outputs[:2]
    before = first.read_bytes()
    project.texts['zh'][0] = '修改'
    replace = Path.replace

    def locked(path, target):
        if target == second or path.name == first.name:
            raise PermissionError("locked")
        return replace(path, target)

    monkeypatch.setattr(Path, 'replace', locked)
    with pytest.raises(OSError, match='回滚未完成') as error:
        export_project(project)
    backup, = (tmp_path / 'exports').glob('.allegro-export-*')
    assert str(backup) in str(error.value)
    assert (backup / first.name).read_bytes() == before


def test_cli_inspect_validates_batch_before_writing(tmp_path):
    from allegro_lyric_sync.cli import main

    source = tmp_path / 'song.json'
    data = dict(blocks=[dict(start=0, end=1, ja='音')], segments=[dict(text='音')])
    source.write_text(json.dumps(data), encoding='utf8')
    assert main(['inspect', str(source), '--format', 'srt,bad']) == 2
    assert not source.with_suffix('.srt').exists()
    assert main(['inspect', str(source), '--format', 'srt,json']) == 0
    assert json.loads(source.read_text(encoding='utf8')) == data
