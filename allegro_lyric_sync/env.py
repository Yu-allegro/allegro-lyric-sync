"""在读取任何配置之前把 ``.env`` 灌进环境变量。

**为什么需要这一步（不是一个可选的便利）**

配置分两层：顶层 ``Settings`` 声明了 ``env_file=".env"``，于是它能读到 ``.env``；
但 ``AudioSettings`` / ``AlignmentSettings`` / ``MelodySettings`` 这些**嵌套模型是独立
构建的**，它们的 ``model_config`` 里 ``env_file`` 是 ``None`` —— 于是**完全看不到
``.env`` 文件**，只认真实环境变量。

后果实测过两次，都是同一个坑的不同表现：
* CLI 里 ``EVERYRIC_AUDIO_SEPARATOR_MODEL_DIR`` 写在 .env 里不生效，路径静默回落默认值；
* 后来给 GUI 加了入口却忘了这一步，``HF_HOME`` 没进去 → 找不到模型 → 界面点「开始」
  直接报「omniasr 앵커를 쓸 수 없다」。

两次都是**静默**的：不报「我没读到配置」，只表现为「模型/路径不对」。所以加载放在库
里、由每个入口调用，而不是散在 CLI 的 ``__main__`` 里 —— 新增入口时不会再漏。
"""
from __future__ import annotations

import os
from pathlib import Path

_loaded = False


def load_env(force: bool = False) -> list[Path]:
    """加载 ``.env``（项目根优先，其次当前工作目录）。返回实际加载的文件列表。

    幂等：重复调用只生效一次，除非 ``force=True``。用 ``override=False``，所以
    **真实环境变量永远优先于 ``.env``** —— 临时覆盖用命令行设环境变量即可。
    """
    global _loaded
    if _loaded and not force:
        return []

    loaded: list[Path] = []
    try:
        from dotenv import load_dotenv
    except ImportError:
        # 没装 python-dotenv 时退化为「只认环境变量」，不阻断运行
        _loaded = True
        return loaded

    seen: set[Path] = set()
    candidates = [Path(__file__).resolve().parent.parent / ".env", Path.cwd() / ".env"]
    # ``ALLEGRO_SYNC_ENV`` 可以显式指定配置文件（多套配置切换用）
    override = os.environ.get("ALLEGRO_SYNC_ENV")
    if override:
        candidates.insert(0, Path(override))

    for candidate in candidates:
        try:
            if candidate.is_file() and candidate not in seen:
                load_dotenv(candidate, override=False)
                loaded.append(candidate)
                seen.add(candidate)
        except OSError:
            continue

    _loaded = True
    return loaded
