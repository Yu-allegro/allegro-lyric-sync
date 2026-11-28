"""Profile a real GUI job, including its child processes (requires psutil).

Use --project to compare a saved checkout with the current implementation.
Writes all outputs to --output; never overwrites the input media's subtitles.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--media', required=True)
    parser.add_argument('--lyrics', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.child:
        sys.path.insert(0, str(args.project.resolve()))
        from allegro_lyric_sync.gui import App

        class Messages:
            def put(self, msg):
                if msg[0] == 'result':
                    print('TIMELINE_READY', flush=True)
                    return
                print(json.dumps(msg, ensure_ascii=False), flush=True)
                if msg[0] == 'fail':
                    self.failed = True

            failed = False

        class FakeApp:
            msgq = Messages()
            cancel = threading.Event()

        app = FakeApp()
        App._run_worker(app, dict(media=args.media, lyrics=args.lyrics,
                                 tracks='日中', depth='heavy', formats=['srt', 'json'],
                                 outdir=str(args.output)))
        # Keep the GUI process alive briefly to measure retained memory.
        print('IDLE', flush=True)
        time.sleep(3)
        return int(app.msgq.failed)

    import psutil

    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    command = [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], '--child']
    peak_rss = peak_private = idle_rss = idle_private = 0
    idle_measured = False
    started = time.monotonic()
    with (args.output/'run.log').open('w', encoding='utf-8') as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        parent = psutil.Process(proc.pid)
        while proc.poll() is None:
            rss = private = 0
            try:
                processes = [parent, *parent.children(recursive=True)]
            except psutil.NoSuchProcess:
                processes = []
            for process in processes:
                try:
                    info = process.memory_info()
                    rss += info.rss
                    private += getattr(info, 'private', info.vms)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            peak_rss = max(peak_rss, rss)
            peak_private = max(peak_private, private)
            # Capture the explicit idle window, not interpreter teardown (which
            # frees models just before exit and would under-report GUI retention).
            with (args.output/'run.log').open('rb') as check:
                check.seek(max(0, check.seek(0, 2)-128))
                idle = b'\nIDLE\r\n' in check.read()
            if rss and idle and not idle_measured:
                idle_rss, idle_private = rss, private
                idle_measured = True
            time.sleep(0.2)
    report = dict(exit_code=proc.returncode, elapsed_sec=round(time.monotonic()-started, 1),
                  peak_rss_mb=round(peak_rss/2**20, 1),
                  peak_private_mb=round(peak_private/2**20, 1),
                  idle_rss_mb=round(idle_rss/2**20, 1),
                  idle_private_mb=round(idle_private/2**20, 1))
    (args.output/'memory.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2), flush=True)
    return proc.returncode


if __name__ == '__main__':
    raise SystemExit(main())
