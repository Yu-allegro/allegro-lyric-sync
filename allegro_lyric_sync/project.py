"""Portable lyric projects and subtitle export; no ML or GUI dependencies."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from allegro_lyric_sync.caption_out import FORMATS, CaptionBlock, build_blocks, parse_tracks
from allegro_lyric_sync.lyric_tracks import validate_track_lines
from allegro_lyric_sync.pipeline import SyncOutcome, _check_cancel

_RULES = json.loads(Path(__file__).with_name("project_contract.json").read_text(encoding="utf-8"))
TRACK_KEYS = tuple(_RULES["tracks"])
PATH_KEYS = tuple(_RULES["paths"])


def media_identity(path: str) -> dict[str, Any]:
    if not path:
        return {'path': ''}
    source = Path(path).expanduser().resolve()
    result: dict[str, Any] = {'path': os.path.normcase(str(source))}
    try:
        stat = source.stat()
        result.update(size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    except OSError:
        pass
    return result


def lyric_digest(lines: list[str]) -> str:
    return hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode('utf-8')).hexdigest()


@dataclass
class LyricProject:
    paths: dict[str, str] = field(default_factory=lambda: dict.fromkeys(PATH_KEYS, ''))
    texts: dict[str, list[str] | None] = field(
        default_factory=lambda: dict(ja=[], romaji=None, zh=None, en=None)
    )
    tracks: str = '日罗中英'
    formats: list[str] = field(default_factory=lambda: ['srt', 'ass'])
    depth: str = 'heavy'
    outdir: str = ''
    open_when_done: bool = True
    outcome: SyncOutcome | None = None
    aligned_media: dict[str, Any] = field(default_factory=dict)
    aligned_lyrics: str = ''

    def clone(self) -> LyricProject:
        return copy.deepcopy(self)

    @property
    def stem(self) -> str:
        return Path(self.paths.get('media') or '字幕').stem

    def accept_alignment(self, outcome: SyncOutcome) -> None:
        lines = self.texts['ja'] or []
        if [s.get('text', '').strip() for s in outcome.segments] != lines:
            raise ValueError('对齐结果与日文歌词不一致，未接收此时间轴')
        self.outcome = outcome
        self.aligned_media = media_identity(self.paths['media'])
        self.aligned_lyrics = lyric_digest(lines)

    def reuse_error(self) -> str:
        if self.outcome is None:
            return '还没有时间轴，请先开始打轴'
        if self.aligned_lyrics != lyric_digest(self.texts['ja'] or []):
            return '日文歌词已改变，请重新打轴'
        current = media_identity(self.paths['media'])
        if current['path'] != self.aligned_media.get('path'):
            return '视频已更换，请重新打轴'
        if 'size' in current and any(
            current[k] != self.aligned_media.get(k) for k in ('size', 'mtime_ns')
        ):
            return '视频文件已改变，请重新打轴'
        return ''

    def text_errors(self) -> list[str]:
        lines = self.texts['ja'] or []
        errors = [] if lines else ['请导入日文歌词']
        return errors + validate_track_lines(lines, {k: self.texts[k] for k in TRACK_KEYS[1:]})

    def blocks(self) -> list[CaptionBlock]:
        errors = self.text_errors()
        if errors:
            raise ValueError('；'.join(errors))
        if error := self.reuse_error():
            raise ValueError(error)
        blocks, warnings = build_blocks(
            self.outcome.segments,
            romaji_lines=self.texts['romaji'], zh_lines=self.texts['zh'], en_lines=self.texts['en'],
        )
        if warnings:
            raise ValueError('；'.join(warnings))
        return blocks

    def export_paths(self) -> list[Path]:
        if not self.formats or any(f not in FORMATS for f in self.formats):
            raise ValueError('请选择有效的输出格式')
        directory = Path(self.outdir or Path(self.paths['media']).parent)
        return [directory / f'{self.stem}.{FORMATS[f][1]}' for f in self.formats]


def _stage_text(target: Path, content: str) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
    stage = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        stage.unlink(missing_ok=True)
        raise
    return stage


def save_project(project: LyricProject, target: Path) -> None:
    payload = {'kind': _RULES['kind'], 'version': _RULES['version'], 'project': asdict(project)}
    # Validate our own output before replacing a previously saved project.
    _decode_project(payload)
    content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    stage = _stage_text(target, content)
    try:
        stage.replace(target)
    finally:
        stage.unlink(missing_ok=True)


def _contains_line_break(value: object) -> bool:
    if isinstance(value, str):
        return '\n' in value or '\r' in value
    if isinstance(value, dict):
        return any(_contains_line_break(v) for v in value.values())
    if isinstance(value, list):
        return any(_contains_line_break(v) for v in value)
    return False


def _decode_project(payload: Any) -> LyricProject:
    if not isinstance(payload, dict) or payload.get('kind') not in (_RULES['kind'], _RULES['legacy_kind']):
        raise ValueError('这不是歌词打轴工程文件，请选择 .lyric.json 或 .pjsk.json 文件')
    if type(payload.get('version')) is not int or payload['version'] != _RULES['version']:
        raise ValueError('工程版本不受支持，请使用创建它的版本打开')
    raw = payload.get('project')
    if not isinstance(raw, dict):
        raise ValueError('工程内容损坏')
    try:
        project = LyricProject(**raw)
        if not isinstance(project.paths, dict) or set(project.paths) != set(PATH_KEYS):
            raise ValueError('素材路径不完整')
        if not all(isinstance(v, str) for v in project.paths.values()):
            raise ValueError('素材路径格式错误')
        if not isinstance(project.texts, dict) or set(project.texts) != set(TRACK_KEYS):
            raise ValueError('轨道内容不完整')
        for key, lines in project.texts.items():
            if lines is None and key != 'ja':
                continue
            if not isinstance(lines, list) or not all(
                isinstance(line, str) and '\n' not in line and '\r' not in line for line in lines
            ):
                raise ValueError('轨道必须是逐行文本')
        if any(not line.strip() for line in project.texts['ja']):
            raise ValueError('日文歌词不能包含空行')
        if project.depth not in _RULES['depths']:
            raise ValueError('对齐深度无效')
        if not isinstance(project.outdir, str) or type(project.open_when_done) is not bool:
            raise ValueError('输出设置无效')
        if not isinstance(project.formats, list) or any(f not in FORMATS for f in project.formats):
            raise ValueError('输出格式无效')
        if len(set(project.formats)) != len(project.formats):
            raise ValueError('输出格式重复')
        if not isinstance(project.tracks, str):
            raise ValueError('字幕轨道格式无效')
        parse_tracks(project.tracks)
        if not isinstance(project.aligned_media, dict) or not isinstance(project.aligned_lyrics, str):
            raise ValueError('时间轴来源无效')
        if project.outcome is not None:
            if not isinstance(project.outcome, dict):
                raise ValueError('时间轴格式无效')
            project.outcome = SyncOutcome(**project.outcome)
            segments = project.outcome.segments
            if not isinstance(segments, list) or not segments:
                raise ValueError('时间轴为空')
            for segment in segments:
                if not isinstance(segment, dict) or not isinstance(segment.get('text'), str):
                    raise ValueError('时间轴文本无效')
                if any(_contains_line_break(segment.get(k)) for k in _RULES['single_line']):
                    raise ValueError('时间轴文本不能包含换行符')
                start, end = segment.get('start'), segment.get('end')
                if any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end)):
                    raise ValueError('时间轴含有无效时间')
                if not 0 <= start <= end:
                    raise ValueError('时间轴起止顺序无效')
                confidence = segment.get('confidence')
                if confidence is not None and (
                    type(confidence) not in (int, float) or not math.isfinite(confidence)
                ):
                    raise ValueError('置信度无效')
                pron = segment.get('pron')
                if pron is not None and (
                    not isinstance(pron, dict) or not all(isinstance(v, str) for v in pron.values())
                ):
                    raise ValueError('时间轴读音格式无效')
            digest = lyric_digest([s['text'].strip() for s in segments])
            if digest != project.aligned_lyrics:
                raise ValueError('时间轴与来源歌词不一致')
        return project
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError('工程数据格式错误') from exc


def load_project(source: Path) -> LyricProject:
    return _decode_project(json.loads(source.read_text(encoding='utf-8-sig')))


def export_project(
    project: LyricProject, cancel_check: Callable[[], bool] | None = None,
) -> list[Path]:
    blocks = project.blocks()
    tracks = parse_tracks(project.tracks)
    targets = project.export_paths()
    return export_blocks(blocks, tracks, project.formats, targets, project.outcome, cancel_check)


def export_blocks(blocks, tracks, formats, targets, outcome, cancel_check=None) -> list[Path]:
    """Publish a single-directory batch. Keep recovery files if rollback fails."""
    if not targets or len(set(targets)) != len(targets):
        raise ValueError('请选择输出格式且不要重复')
    directory = targets[0].parent
    if any(path.parent != directory for path in targets):
        raise ValueError('同批字幕必须输出到同一目录')
    rendered = []
    for fmt, target in zip(formats, targets, strict=True):
        _check_cancel(cancel_check)
        fn, _ = FORMATS[fmt]
        try:
            if fmt == 'json':
                content = (json.dumps(outcome, ensure_ascii=False, indent=1)
                           if isinstance(outcome, dict) else fn(blocks, outcome))
            elif fmt in ('kass', 'elrc'):
                segments = outcome.get('segments') if isinstance(outcome, dict) else outcome
                content = fn(blocks, tracks, segments)
            else:
                content = fn(blocks, tracks)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ValueError(f'渲染失败：{target} — {exc}') from exc
        rendered.append((target, content))

    _check_cancel(cancel_check)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix='.allegro-export-', dir=directory))
    except OSError as exc:
        raise OSError(f'准备导出失败：{directory} — {exc}') from exc
    staged = []
    committed = []
    keep = False
    phase = '准备导出'
    try:
        for target, content in rendered:
            _check_cancel(cancel_check)
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise OSError('目标不是普通文件')
            backup = None
            if target.exists():
                backup = work / target.name
                shutil.copy2(target, backup)
            staged.append((_stage_text(work / target.name, content), target, backup))
        phase = '写入字幕'
        for stage, target, backup in staged:
            _check_cancel(cancel_check)
            stage.replace(target)
            committed.append((target, backup))
    except BaseException as exc:
        failures = []
        for path, original in reversed(committed):
            try:
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    original.replace(path)
            except OSError as rollback:
                failures.append(f'{path} — {rollback}')
        if failures:
            keep = True
            raise OSError(f'{phase}失败：{target} — {exc}。回滚未完成，备份目录：{work}。'
                          + '；'.join(failures)) from exc
        if isinstance(exc, OSError):
            raise OSError(f'{phase}失败：{target} — {exc}。本批未生效，请检查文件占用和目录权限') from exc
        raise
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)
    return targets
