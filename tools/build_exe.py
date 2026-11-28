"""打包 exe —— 双击即可运行图形界面。

    python tools/build_exe.py

**产物**：项目根目录下的 `allegro-lyric-sync.exe`（约 8 MB）。

**为什么这么小**：exe 只是启动器。真正干活的 Python 环境（torch + 对齐模型，十几 GB）
留在原处，由启动器在运行时查找 —— 打包进去会得到一个 8 GB 的 exe，构建一次几十分钟，
每次启动还要解压到临时目录。

**为什么用独立 venv 打包**：Everyric2 的 venv 是 uv 建的、里面没有 pip，
而且往里面装 PyInstaller 会被下次 `uv sync` 清掉（等于弄坏用户环境）。
启动器只依赖标准库，所以一个干净的 python -m venv 就够。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_VENV = ROOT / "tools" / "build-venv"
BUILD_PY = BUILD_VENV / "Scripts" / "python.exe"
if not BUILD_PY.is_file():  # 非 Windows 布局
    BUILD_PY = BUILD_VENV / "bin" / "python"
EXE_NAME = "allegro-lyric-sync"
ENTRY = ROOT / "launcher.py"


def ensure_build_env() -> Path:
    """确保打包用的 venv 存在且装了 PyInstaller。"""
    if not BUILD_PY.is_file():
        print(f"创建打包 venv: {BUILD_VENV}")
        subprocess.run([sys.executable, "-m", "venv", str(BUILD_VENV)], check=True)
    probe = subprocess.run(
        [str(BUILD_PY), "-c", "import PyInstaller;print(PyInstaller.__version__)"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if probe.returncode != 0:
        print("安装 PyInstaller …")
        subprocess.run(
            [str(BUILD_PY), "-m", "pip", "install", "--quiet", "--upgrade", "pip"], check=False
        )
        subprocess.run(
            [str(BUILD_PY), "-m", "pip", "install", "--quiet", "pyinstaller"], check=True
        )
        probe = subprocess.run(
            [str(BUILD_PY), "-c", "import PyInstaller;print(PyInstaller.__version__)"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    print(f"PyInstaller {probe.stdout.strip()}")
    return BUILD_PY


def build() -> Path:
    python = ensure_build_env()
    work = ROOT / "tools" / "build"
    dist = ROOT / "tools" / "dist"
    for d in (work, dist):
        shutil.rmtree(d, ignore_errors=True)

    icon = ROOT / "assets" / "allegro-lyric-sync.ico"
    cmd = [
        str(python), "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",          # 单文件：用户拿到的就是一个 exe
        "--windowed",         # 不弹控制台黑窗 —— 界面自带日志区
        "--name", EXE_NAME,
        *(("--icon", str(icon)) if icon.is_file() else ()),
        "--distpath", str(dist),
        "--workpath", str(work),
        "--specpath", str(work),
        # 启动器只用标准库。排除掉这些能显著缩小体积，也避免 PyInstaller
        # 误把本机装了的大包（torch 等）拖进来。
        "--exclude-module", "torch",
        "--exclude-module", "torchaudio",
        "--exclude-module", "librosa",
        "--exclude-module", "numpy",
        "--exclude-module", "soundfile",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "PIL",
        "--exclude-module", "pandas",
        str(ENTRY),
    ]
    print("打包中（约 30 秒）…")
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT)
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-3000:], file=sys.stderr)
        raise SystemExit(f"PyInstaller 失败（退出码 {proc.returncode}）")

    built = dist / f"{EXE_NAME}.exe"
    if not built.is_file():  # 非 Windows
        built = dist / EXE_NAME
    target = ROOT / built.name
    shutil.copy2(built, target)
    size_mb = target.stat().st_size / 1024 / 1024
    print(f"\n完成: {target}  ({size_mb:.1f} MB)")
    print("双击它即可打开图形界面。")
    return target


if __name__ == "__main__":
    build()
