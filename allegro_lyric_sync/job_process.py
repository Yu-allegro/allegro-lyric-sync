"""Run one GUI inference job in a disposable process, keeping ML out of Tk."""
from __future__ import annotations

import codecs
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from allegro_lyric_sync.memory import cuda_exhausted, release_models
from allegro_lyric_sync.pipeline import SyncCancelled, SyncOutcome, _check_cancel

logger = logging.getLogger(__name__)


def _stop_process_tree(proc: subprocess.Popen) -> None:
    """Emergency cleanup also stops a nested ffmpeg/OWSM worker."""
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(
            ['taskkill', '/PID', str(proc.pid), '/T', '/F'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=10)


def sync_file_isolated(
    media_path: str | Path, lyric_texts: list[str], language: str = 'ja',
    *, min_depth: str | None = None, with_melody: bool = True,
    spectral_snap: bool = False,
    qwen_rescue: bool = True,
    mms_enabled: bool = True,
    cancel_check: Callable[[], bool] | None = None,
    force_cancel_check: Callable[[], bool] | None = None,
    _cpu_only: bool = False,
) -> SyncOutcome:
    """Forward logs and cooperative cancellation; only JSON crosses processes.

    A completed process returns CUDA contexts, native heaps and model memory to
    the OS even when Python's allocator would otherwise retain them in the GUI.
    """
    _check_cancel(cancel_check)
    with tempfile.TemporaryDirectory(prefix='allegro_job_') as directory:
        work = Path(directory)
        request = work/'request.json'
        response = work/'response.json'
        cancel = work/'cancel'
        log = work/'worker.log'
        request.write_text(json.dumps(dict(
            media_path=str(Path(media_path).resolve()), lyric_texts=lyric_texts,
            language=language, min_depth=min_depth, with_melody=with_melody,
            spectral_snap=spectral_snap, qwen_rescue=qwen_rescue, mms_enabled=mms_enabled,
        ), ensure_ascii=False), encoding='utf-8')
        env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
        if _cpu_only:
            env.update(CUDA_VISIBLE_DEVICES='-1', ALLEGRO_CPU_RETRY='1', ALLEGRO_JOB_EVENTS='0')
        root = str(Path(__file__).resolve().parents[1])
        env['PYTHONPATH'] = os.pathsep.join(filter(None, (root, env.get('PYTHONPATH'))))
        command = [sys.executable, '-u', '-m', 'allegro_lyric_sync.job_process', str(work)]
        # A file avoids pipe deadlocks when a dependency writes verbose output.
        with log.open('wb') as writer, log.open('rb') as reader:
            proc = subprocess.Popen(
                command, stdout=writer, stderr=subprocess.STDOUT, env=env,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                start_new_session=os.name != 'nt',
            )
            decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
            pending = ''

            def relay(final: bool = False) -> None:
                nonlocal pending
                pending += decoder.decode(reader.read(), final=final)
                lines = pending.split('\n')
                pending = lines.pop()
                if final and pending:
                    lines.append(pending)
                    pending = ''
                for line in lines:
                    level, _, message = line.strip().partition(' ')
                    if level in ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'):
                        logger.log(getattr(logging, level), message.strip())
                    elif line.strip():
                        logger.info('%s', line.rstrip())

            forced = False
            try:
                while proc.poll() is None:
                    if force_cancel_check is not None and force_cancel_check():
                        forced = True
                        break
                    if cancel_check is not None and cancel_check() and not cancel.exists():
                        cancel.touch()
                    relay()
                    time.sleep(0.2)
                if not forced:
                    relay(final=True)
            finally:
                _stop_process_tree(proc)
        if forced:
            raise SyncCancelled('已强制停止')
        _check_cancel(cancel_check)
        if not response.is_file():
            raise RuntimeError(f'打轴进程异常退出（退出码 {proc.returncode}），请查看上方日志')
        result = json.loads(response.read_text(encoding='utf-8'))
        if result['status'] == 'cancelled':
            raise SyncCancelled('已请求停止')
        if proc.returncode != 0 or result['status'] != 'ok':
            raise RuntimeError(result.get('error') or f'打轴进程失败（{proc.returncode}）')
        return SyncOutcome(**result['outcome'])


def run_resilient(pipeline, *, cancel_check=None, **request) -> SyncOutcome:
    try:
        return pipeline.sync_file(**request, cancel_check=cancel_check)
    except SyncCancelled:
        raise
    except Exception as exc:
        if os.environ.get('ALLEGRO_CPU_RETRY') == '1' or not cuda_exhausted(exc):
            raise
        logger.warning('CUDA 显存不足，准备切换 CPU 快速对齐：%s', str(exc)[-500:])

    # Leave the exception handler before collecting the failed model's traceback.
    _check_cancel(cancel_check)
    release_models()
    pipeline.progress('cpu_retry', 90, '显存不足，使用 CPU 快速对齐')
    result = sync_file_isolated(
        request['media_path'], request['lyric_texts'], request.get('language', 'ja'),
        min_depth='fast', with_melody=False, spectral_snap=False, qwen_rescue=False,
        cancel_check=cancel_check, _cpu_only=True,
    )
    result.routing.update(cuda_fallback='cpu_fast', requested_depth=request.get('min_depth') or 'auto')
    logger.warning('已使用 CPU 快速对齐，跳过人声分离、完整校准和音高分析，请校对时间轴')
    return result


def _run_job(work: Path) -> int:
    # Environment settings must precede imports of the actual ML pipeline.
    from allegro_lyric_sync.env import load_env

    load_env()
    from allegro_lyric_sync.pipeline import LyricSyncPipeline

    logging.basicConfig(level=logging.INFO, format='%(levelname)-7s %(message)s')
    try:
        request = json.loads((work/'request.json').read_text(encoding='utf-8'))
        pipeline = LyricSyncPipeline()
        if request.pop('vocal_preview', False):
            pipeline.vocal_preview = work / 'vocals.wav'
        desktop = os.environ.get('ALLEGRO_JOB_EVENTS') == '1'
        if desktop:
            from allegro_lyric_sync.telemetry import monitor, stage

            pipeline.progress = stage
            stage("start", 3, "载入对齐环境")
        with monitor() if desktop else nullcontext():
            outcome = run_resilient(
                pipeline, **request, cancel_check=(work/'cancel').exists,
            )
        if desktop:
            stage("result", 98, "整理时间轴")
        result = dict(status='ok', outcome=asdict(outcome))
        code = 0
    except SyncCancelled:
        result = dict(status='cancelled')
        code = 0
    except Exception as exc:
        logger.exception('打轴失败')
        result = dict(status='error', error=str(exc))
        code = 1
    (work/'response.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    return code


if __name__ == '__main__':
    import faulthandler

    faulthandler.enable()
    raise SystemExit(_run_job(Path(sys.argv[1])))
