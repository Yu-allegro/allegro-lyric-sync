"""双击 exe 时，launcher 选中哪个 python，那个 python 能不能跑起来？

用法： python tools/ui/check_launcher.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import launcher  # noqa: E402

py, tried = launcher._find_python()
print(f"launcher 选中的 python: {py}")
print(f"  存在: {py.exists() if py else '—'}")
for line in tried:
    print(f"  试过: {line}")

probe = "import sys; sys.path.insert(0, r'%s'); import allegro_lyric_sync.gui; print('GUI 模块可导入')" % ROOT
r = subprocess.run([str(py), "-c", probe], capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
print(f"  退出码: {r.returncode}")
print(f"  输出  : {r.stdout.strip()}")
if r.returncode != 0:
    print(f"  错误  : {r.stderr.strip()[-800:]}")

exe = ROOT / "allegro-lyric-sync.exe"
if exe.exists():
    st = exe.stat()
    print(f"\nexe: {exe.name}  {st.st_size / 1024 / 1024:.1f} MB  "
          f"修改于 {__import__('datetime').datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M:%S}")

raise SystemExit(0 if r.returncode == 0 else 1)
