"""exe 启动器 —— 双击后打开图形界面。

**为什么不把整个项目打进 exe**

这个项目的依赖（torch + librosa + 对齐模型）有十几 GB，打进 exe 会得到一个 8GB+ 的
可执行文件：构建几十分钟、每次启动解压到临时目录、还要把模型也一起打进去。而本机
**已经有**一个装好全部依赖的 Python 环境（Everyric2 的 venv），复用它既快又省。

所以 exe 只做一件事：**找到那个 Python，让它跑 ``allegro_lyric_sync.gui``**。

**找 Python 的顺序**（前者优先）：

1. exe 旁边 ``python-path.txt`` 的第一行非注释内容 —— 换机器/换环境时改这个文件即可，
   不用重新打包 exe
2. 已知的 Everyric2 venv（本机默认）
3. ``PATH`` 里的 ``python``（要求能 ``import torch``）

找不到就用 tkinter 弹窗把「试过哪些路径、怎么修」说清楚 —— 双击场景下没有控制台，
静默失败等于用户什么都不知道。
"""
from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

HERE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent

#: exe 同级目录里这个文件的第一行可以覆盖 Python 路径（换环境不用重打包）
PATH_OVERRIDE_FILE = HERE / "python-path.txt"

# OWSM 的隔离 venv 与主环境依赖冲突，只能由 owsm_engine 当子进程调用，
# 绝不能拿来启动整个 GUI。
CANDIDATES = [Path(r"D:\Everyric2-master\.venv\Scripts\python.exe")]

REQUIRED_MODULES = (
    "torch", "torchaudio", "librosa", "soundfile", "pydantic_settings", "transformers",
    "audio_separator", "PoPE_pytorch", "yaml", "tkinter",
)


def _external_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """给独立 Python 子进程的干净环境，避免继承 PyInstaller 的 Tcl/DLL 临时路径。"""
    env = dict(base or os.environ)
    meipass = str(getattr(sys, "_MEIPASS", ""))
    for key in ("TCL_LIBRARY", "TK_LIBRARY"):
        value = env.get(key, "")
        if meipass and meipass.lower() in value.lower():
            env.pop(key, None)
    if meipass and env.get("PATH"):
        env["PATH"] = os.pathsep.join(
            part for part in env["PATH"].split(os.pathsep)
            if meipass.lower() not in part.lower()
        )
    return env


@contextmanager
def _external_dll_search():
    """PyInstaller onefile 会改 Windows DLL 搜索目录；启动外部 Python 前临时复原。"""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        yield
        return
    kernel32 = None
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetDllDirectoryW(None)
        yield
    finally:
        if kernel32 is not None:
            try:
                kernel32.SetDllDirectoryW(str(getattr(sys, "_MEIPASS", "")))
            except Exception:  # noqa: BLE001
                pass


def _project_root() -> Path | None:
    """项目根 —— 需要它来设 PYTHONPATH，让子进程找得到 ``allegro_lyric_sync`` 包。

    顺序：exe 自身目录 → 上级目录 → 上上级目录。``python-path.txt`` 只覆盖解释器，
    不再一会儿当 Python、一会儿当项目目录（那两个契约互相矛盾）。
    """
    probe = [HERE, HERE.parent, HERE.parent.parent]
    for d in probe:
        try:
            if (d / "allegro_lyric_sync" / "gui.py").is_file():
                return d
        except OSError:
            continue
    return None


def _read_override() -> str | None:
    try:
        for raw in PATH_OVERRIDE_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                return line
    except (OSError, UnicodeError):
        pass
    return None


def _usable(python: Path) -> tuple[bool, str]:
    """这个解释器能不能跑本项目？返回 (可用, 说明)。"""
    if not python.is_file():
        return False, "文件不存在"
    # 注意：必须显式 ``import importlib.util`` —— ``import importlib`` 不会自动带上
    # ``util`` 子模块；用 find_spec 只探测模块是否存在，避免启动前预加载 torch 等大包耗费数秒。
    probe = (
        "import importlib.util,sys\n"
        "assert sys.version_info >= (3,10), '需要 Python 3.10+'\n"
        f"mods={REQUIRED_MODULES!r}\n"
        "missing=[m for m in mods if importlib.util.find_spec(m) is None]\n"
        "print('MISSING:'+','.join(missing))\n"
    )
    try:
        with _external_dll_search():
            out = subprocess.run(
                [str(python), "-c", probe],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                env=_external_env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except Exception as exc:  # noqa: BLE001
        return False, f"调用失败: {exc}"
    if out.returncode != 0:
        lines = (out.stderr or "").strip().splitlines()
        return False, lines[-1] if lines else "退出码非零"
    line = [ln for ln in out.stdout.splitlines() if ln.startswith("MISSING:")]
    missing = line[0][len("MISSING:"):].split(",") if line else []
    missing = [m for m in missing if m]
    if missing:
        return False, "缺少依赖: " + ", ".join(missing)
    return True, "可用"


def _find_python() -> tuple[Path | None, list[str]]:
    tried: list[str] = []
    override = _read_override()
    order = ([Path(override)] if override else []) + CANDIDATES
    for p in order:
        ok, why = _usable(p)
        tried.append(f"{p}  → {'OK' if ok else why}")
        if ok:
            return p, tried
    # 最后试 PATH 里的 python
    import shutil

    found = shutil.which("python") or shutil.which("python3")
    if found:
        ok, why = _usable(Path(found))
        tried.append(f"{found} (PATH)  → {'OK' if ok else why}")
        if ok:
            return Path(found), tried
    return None, tried


def _trace(msg: str) -> None:
    """启动器自己的诊断日志 —— **默认不写**，只在被要求时写。

    打包成 windowed exe 后没有控制台，任何异常都不可见。实测第一次构建时 exe 起来了、
    进程活着、但界面没出现也没弹窗，完全无从下手 —— 加上这份日志后第一条就抓到了
    真因（探测脚本里 ``importlib.util`` 没导入）。所以它值得留着，但**不能每次双击都
    往用户的项目目录里写文件**。

    开启方式（任选）：
      * 在 exe 旁边放一个空文件 ``launcher-debug.txt``
      * 或设环境变量 ``ALLEGRO_SYNC_LAUNCHER_DEBUG=1``
    """
    if not _debug_enabled():
        return
    try:
        with open(HERE / "launcher-trace.log", "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except OSError:
        pass


def _debug_enabled() -> bool:
    if os.environ.get("ALLEGRO_SYNC_LAUNCHER_DEBUG"):
        return True
    try:
        return (HERE / "launcher-debug.txt").is_file()
    except OSError:
        return False


def _fail(message: str, tried: list[str]) -> int:
    """双击场景没有控制台，必须弹窗 —— 否则失败是完全静默的。"""
    detail = "\n".join("  · " + t for t in tried)
    body = (
        f"{message}\n\n试过这些 Python：\n{detail}\n\n"
        "怎么修（二选一）：\n"
        f"  1) 在 exe 旁边新建 {PATH_OVERRIDE_FILE.name}，第一行写上可用的 python.exe 完整路径\n"
        "  2) 把 D:\\Everyric2-master\\.venv\\Scripts\\python.exe 恢复回来\n\n"
        "注意：这个 exe 只是启动器。真正干活的是那个 Python 环境（torch + 模型，十几 GB），\n"
        "所以不能把依赖打进 exe。"
    )
    _trace("FAIL: " + message.replace("\n", " | "))
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("allegro-lyric-sync 启动失败", body)
        root.destroy()
    except Exception as exc:  # noqa: BLE001 - 连 tkinter 都没有时退回到写日志文件
        _trace(f"  (弹窗也失败了: {exc!r})")
        try:
            (HERE / "launcher-error.log").write_text(body, encoding="utf-8")
        except OSError:
            pass
    return 1


def main() -> int:
    _trace(f"--- 启动 {HERE} ---")
    _trace(f"frozen={getattr(sys, 'frozen', False)}  sys.executable={sys.executable}")
    root = _project_root()
    _trace(f"project_root={root}")
    if root is None:
        return _fail(
            "找不到项目目录（含 allegro_lyric_sync 包的那个文件夹）。\n"
            "请把 exe 放回项目根目录；python-path.txt 只用于指定 Python 解释器。",
            [f"检查过: {HERE}", f"检查过: {HERE.parent}"],
        )

    _trace("查找 Python …")
    python, tried = _find_python()
    for t in tried:
        _trace("  " + t)
    if python is None:
        return _fail("找不到能用的 Python 环境。", tried)
    _trace(f"选定: {python}")

    env = _external_env()
    # 让子进程 import 得到 allegro_lyric_sync —— 用户可能从任意工作目录双击
    env["PYTHONPATH"] = str(root) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    # 把 GUI 的 stdout/stderr 落到文件 —— 界面如果 import 就崩，报错否则无处可见
    crash_log = root / "gui-error.log"
    try:
        crash_fh = open(crash_log, "w", encoding="utf-8", buffering=1)
    except OSError:
        crash_fh = None

    try:
        _trace("启动 GUI 子进程 …")
        with _external_dll_search():
            proc = subprocess.Popen(
                [str(python), "-m", "allegro_lyric_sync.gui"],
                cwd=str(root),
                env=env,
                stdout=crash_fh or subprocess.DEVNULL,
                stderr=subprocess.STDOUT if crash_fh else subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except Exception as exc:  # noqa: BLE001
        return _fail(f"启动失败: {exc}", tried)

    # 启动器自身不等待 —— GUI 是独立窗口，用户关掉它就该结束。
    # 但**等一下看它有没有立刻挂掉**：立刻退出通常意味着 import 失败，
    # 那种情况必须让用户看到原因，而不是闪一下就没了。
    try:
        code = proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        _trace("GUI 存活超过 8 秒 → 界面应已出现，启动器退出")
        if crash_fh is not None:
            crash_fh.close()
        return 0  # 还活着 = 界面起来了

    _trace(f"GUI 立刻退出，退出码 {code}")
    tail = ""
    if crash_fh is not None:
        crash_fh.close()
        try:
            tail = crash_log.read_text(encoding="utf-8", errors="replace")[-1500:]
        except OSError:
            pass
    if code != 0:
        return _fail(
            f"界面启动后立刻退出（退出码 {code}）。\n"
            + (f"\n最后的报错：\n{tail}\n" if tail.strip() else "")
            + "\n也可以用 cmd 跑一次看完整输出：\n"
            f'  "{python}" -m allegro_lyric_sync.gui',
            tried,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
