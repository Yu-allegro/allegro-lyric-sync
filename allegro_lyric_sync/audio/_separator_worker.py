"""One-shot separator process. Its model and CUDA context die before OWSM starts."""
from __future__ import annotations

import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path


def run(request: Path, response: Path) -> int:
    from allegro_lyric_sync.audio.polarformer_separator import PolarFormerUnavailableError, separate

    try:
        args = json.loads(request.read_text(encoding='utf-8'))
        for name in ('input_path', 'work_dir', 'models_dir'):
            args[name] = Path(args[name])
        result = asdict(separate(**args))
        code = 0
    except Exception as exc:
        logging.exception('人声分离失败')
        result = dict(error=str(exc), unavailable=isinstance(exc, PolarFormerUnavailableError))
        code = 1
    response.write_text(json.dumps(result, default=str), encoding='utf-8')
    return code


if __name__ == '__main__':
    import faulthandler

    faulthandler.enable()
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run(Path(sys.argv[1]), Path(sys.argv[2])))
