"""OWSM-CTC v4 1B 체크포인트(3.9GB, fp32)를 bf16 사본으로 한 번 변환한다.

**왜 필요한가**: ``_owsm_worker.py``의 예전 적재 경로는 (a) fp32 모델 4GB,
(b) fp32 state dict 3.9GB, (c) bf16 캐스팅 2GB를 겹쳐 잡아 워커 피크 커밋이 ~10GB였다.
16GB RAM 기기에서 부모 프로세스(분리기·omniASR 상주 ~9GB)와 동시에 살면 Windows 커밋
한도를 넘어 워커가 조용히 네이티브 크래시한다(2026-11-08 실사고). bf16 사본을 옆에 두면
워커가 처음부터 bf16으로 모델을 세우고 그 파일을 직접 적재해 피크가 절반 이하로 준다.
워커는 ``<모델 파일>.bf16.pth``가 존재할 때만 이 경로를 쓰므로, 이 스크립트를 돌리지
않은 배포에서는 예전 동작 그대로다.

사용법 (변환은 한 번만 하면 된다 — 결과는 1.9GB):

    .venv\\Scripts\\python.exe tools\\convert_owsm_bf16.py
    .venv\\Scripts\\python.exe tools\\convert_owsm_bf16.py --snapshot D:\\...\\snapshots\\<hash>

HF 캐시 경로는 ``.env``의 ``HF_HOME``을 따른다. 변환 중 피크 RAM은 ~5GB다(원본 fp32
state dict를 절반씩 bf16으로 바꿔치기하며 진행하므로 fp32+bf16 사본이 동시에 8GB로
커지지 않는다).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from allegro_lyric_sync.env import load_env  # noqa: E402

load_env()

from allegro_lyric_sync.alignment.owsm_engine import (  # noqa: E402
    EXP_DIR_NAME,
    MODEL_FILE_NAME,
    _find_snapshot,
)

BF16_SUFFIX = ".bf16.pth"


def _progress(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def convert(snapshot: Path) -> Path:
    import torch

    model_file = snapshot / "exp" / EXP_DIR_NAME / MODEL_FILE_NAME
    if not model_file.is_file():
        raise SystemExit(f"모델 파일이 없다: {model_file}")
    target = model_file.with_name(model_file.name + BF16_SUFFIX)
    if target.is_file():
        _progress(f"이미 변환돼 있다: {target} ({target.stat().st_size / 2**30:.2f} GiB)")
        return target

    _progress(f"fp32 체크포인트 적재: {model_file}")
    state = torch.load(model_file, map_location="cpu", weights_only=True)
    _progress(f"적재 완료: 텐서 {len(state)}개")

    # 큰 텐서부터 bf16으로 바꿔치기한다 — fp32 사본이 진행하면서 줄어들어 피크가 낮다.
    for key in sorted(state, key=lambda k: state[k].numel(), reverse=True):
        state[key] = state[key].to(torch.bfloat16)
    _progress("bf16 변환 완료, 저장 중")
    torch.save(state, target)
    _progress(f"저장 완료: {target} ({target.stat().st_size / 2**30:.2f} GiB)")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", help="OWSM 스냅샷 루트(기본: HF 캐시 자동 탐색)")
    args = parser.parse_args()

    snapshot = Path(args.snapshot) if args.snapshot else _find_snapshot()
    if snapshot is None:
        print(
            "OWSM 스냅샷을 찾지 못했다. HF_HOME(.env)을 확인하거나 --snapshot으로 "
            "snapshots/<hash> 경로를 넘겨라.",
            file=sys.stderr,
        )
        return 1
    _progress(f"스냅샷: {snapshot}")
    target = convert(snapshot)
    _progress(f"완료 — 워커가 다음 실행부터 이 파일을 쓴다: {target.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
