"""allegro-lyric-sync —— 日文歌词强制对齐，输出中日双语时间轴字幕。

从 Everyric2 提取。``alignment`` / ``audio`` / ``melody`` / ``text`` 等算法核心是
原样搬运、只改了包名（算法逻辑未改）；编排层 ``pipeline.py`` 是重写的轻量版 ——
原 ``server/worker.py`` 里的 DB·任务队列·HTTP·下载器那一整套没有搬进来。详见 README。
"""

__version__ = "0.2.0"
