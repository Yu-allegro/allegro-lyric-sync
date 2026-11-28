"""Windows 原生文件拖放的薄封装。

项目随附 tkinterdnd2/tkdnd 的 Windows x64 运行文件（MIT），不往 Everyric 的算法环境
安装额外包。加载失败时返回 False，GUI 自动退回“选择…”按钮，不阻断主功能。
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

MEDIA_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".wav", ".m4a", ".flac", ".mp3", ".ogg", ".opus", ".aac"})
TRANSLATION_EXTENSIONS = frozenset({".txt", ".csv", ".tsv"})


def select_drop_path(kind: str, raw_paths: Iterable[str]) -> tuple[Path | None, str]:
    """从一次拖放中选择第一个符合字段契约的路径，并返回可操作的错误说明。"""
    paths = [Path(str(raw).strip()).expanduser() for raw in raw_paths if str(raw).strip()]
    if not paths:
        return None, "没有识别到可用路径"

    for path in paths:
        if kind == "outdir":
            if path.is_dir():
                return path, ""
            continue
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if kind == "media" and suffix in MEDIA_EXTENSIONS:
            return path, ""
        if kind == "lyrics" and suffix == ".txt":
            return path, ""
        if kind == "translation" and suffix in TRANSLATION_EXTENSIONS:
            return path, ""

    messages = {
        "media": "请拖入视频或音频文件（mp4 / mkv / wav…）",
        "lyrics": "请拖入纯文本歌词（.txt）",
        "translation": "请拖入译文文件（.txt / .csv / .tsv）",
        "outdir": "请拖入一个文件夹",
    }
    return None, messages.get(kind, "文件类型不适用于这个字段")


def enable(root: Any) -> bool:
    """向现有 Tk root 加载 tkdnd。失败只表示没有拖放，普通文件选择仍可用。"""
    try:
        from allegro_lyric_sync._vendor.tkinterdnd2 import TkinterDnD

        TkinterDnD.require(root)
        return True
    except (ImportError, OSError, RuntimeError):
        return False


def bind_files(
    root: Any,
    widget: Any,
    on_drop: Callable[[tuple[str, ...]], bool],
    *,
    on_enter: Callable[[], None] | None = None,
    on_leave: Callable[[], None] | None = None,
) -> None:
    """把一个控件注册成文件拖放目标。路径用 Tcl splitlist 解析，兼容空格与多文件。"""
    from allegro_lyric_sync._vendor.tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP

    widget.drop_target_register(DND_FILES)

    def enter(_event: Any) -> str:
        if on_enter:
            on_enter()
        return COPY

    def leave(_event: Any) -> str:
        if on_leave:
            on_leave()
        return COPY

    def drop(event: Any) -> str:
        try:
            paths = tuple(str(item) for item in root.tk.splitlist(event.data))
            accepted = on_drop(paths)
            return COPY if accepted else REFUSE_DROP
        finally:
            if on_leave:
                on_leave()

    widget.dnd_bind("<<DropEnter>>", enter)
    widget.dnd_bind("<<DropLeave>>", leave)
    widget.dnd_bind("<<Drop>>", drop)
