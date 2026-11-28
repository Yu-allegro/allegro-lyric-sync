"""발성 구간에서 라인의 '정체'를 담은 리전을 고르는 공용 헬퍼.

원래 ``everyric2/server/worker.py``에 있던 ``_line_body_region``을 이 패키지로 옮긴 것.
``alignment/display_fixes.py``가 이 함수를 쓰는데, 그 모듈이 ``server``를 import하면
알고리즘 층이 웹 서버 층에 역방향 의존을 갖게 된다 — 이 패키지에는 server가 아예
없으므로 그대로 두면 ImportError다. 복사본을 만들면 두 구현이 갈라지므로(실제로
display_fixes의 docstring이 "재구현하지 않고 worker.py에서 그대로 가져다 쓴다"고
명시하고 있다) **원본을 옮기고 서버 쪽이 이 모듈을 보게 하는 것이 맞다.**

로직은 원본과 문자 단위로 동일하다. 위상만 바뀌었다.
"""
from __future__ import annotations

from typing import Any


def line_body_region(line: Any, regions: list[Any]) -> Any | None:
    """라인의 '정체'를 담은 발성 리전 — word_segments 질량이 가장 큰 리전.

    글자(word_segments)의 중점이 어느 리전 위에 떨어지는지로 질량을 세고(글자 수 가중),
    최대 질량 리전을 돌려준다. 중점을 쓰는 이유: CTC 잔해는 글자 스팬이 길이 0으로
    무너지는 일이 잦아 '겹침 길이'로는 질량이 전부 0이 된다 — 중점은 스팬이 무너져도
    위치를 보존한다. 어느 리전에도 안 떨어지는 글자(무음 위)는 세지 않는다.
    질량을 못 재면(word_segments 없음/전부 무음 위) 첫 리전으로 폴백한다.

    라인이 여러 리전에 걸칠 때 **첫 리전을 무조건 정체로 가정하면** 실제 내용이 뒤쪽
    리전에 있는 라인의 맞는 끝을 버리게 된다 (실측: OHcNQHbWrFY idx21 −35.69s,
    G5hScSFkib4 idx26 −13.57s — 둘 다 raw 끝이 정답에 근접했는데 클램프가 파괴).
    """
    if not regions:
        return None
    toks = [w for w in (getattr(line, "word_segments", None) or []) if w.word]
    if toks:
        mass = [0.0] * len(regions)
        for w in toks:
            mid = (w.start + w.end) / 2.0
            for k, reg in enumerate(regions):
                if reg.start <= mid <= reg.end:
                    mass[k] += len(w.word)
                    break
        best = max(range(len(regions)), key=lambda k: mass[k])  # 동률은 가장 이른 리전
        if mass[best] > 0:
            return regions[best]
    return regions[0]
