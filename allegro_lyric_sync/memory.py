"""Release inference caches without importing unused ML runtimes."""
from __future__ import annotations

import gc
import logging
import sys

logger = logging.getLogger(__name__)


def release_models() -> None:
    # The desktop pipeline runs one job at a time. Do not use this while another
    # thread is doing inference in the same process.
    for name, clear in (
        ('allegro_lyric_sync.alignment.omniasr_engine', 'clear_shared_omniasr_engine'),
        ('allegro_lyric_sync.alignment.owsm_engine', 'clear_shared_owsm_engine'),
        ('allegro_lyric_sync.audio.separator', 'clear_shared_separator'),
        ('allegro_lyric_sync.melody.extractor', 'clear_shared_extractor'),
    ):
        module = sys.modules.get(name)
        if module is not None:
            getattr(module, clear)()
    gc.collect()
    torch = sys.modules.get('torch')
    if torch is not None and torch.cuda.is_initialized():
        try:
            torch.cuda.empty_cache()
        except RuntimeError:
            logger.warning('释放 CUDA 缓存失败', exc_info=True)
