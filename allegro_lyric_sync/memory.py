"""Release inference caches without importing unused ML runtimes."""
from __future__ import annotations

import gc
import logging
import sys

logger = logging.getLogger(__name__)


def cuda_exhausted(exc: BaseException) -> bool:
    """Recognize CUDA allocator failures, including wrapped worker stderr."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        message = str(exc).lower()
        if any(marker in message for marker in (
            "cuda out of memory", "cuda error: out of memory", "cuda_error_out_of_memory",
            "cudaerrormemoryallocation", "cublas_status_alloc_failed", "cudnn_status_alloc_failed",
        )):
            return True
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return False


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
