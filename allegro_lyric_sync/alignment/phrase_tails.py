"""소절 끝 라인의 꼬리를 실제 발성 끝까지 연장한다.

**왜 이 모듈이 별도로 존재하는가**

원본 ``everyric2/server/worker.py``의 ``_extend_phrase_final_tails``를 이 프로젝트로
옮긴 것이다. 원래 위치는 세 가지 이유로 여기다:

1. 이 프로젝트에는 ``server/`` 계층이 아예 없다(웹 API·잡 큐를 버렸다).
2. 로직이 **알고리즘**이지 서버 배선이 아니다 — VAD 리전과 라인 경계만 보면 판정이 끝나고
   DB·설정·HTTP 어디에도 닿지 않는다. ``_line_body_region``을 ``alignment/line_body.py``로
   옮긴 것과 같은 판단이다.
3. ``refine_window``(2패스)는 **앵커가 확정한 라인 경계 위에서만** 음절을 배치한다는
   불변식을 갖는다. 그래서 이 연장은 반드시 ``refine_lines`` **이전**에 끝나야 하고,
   호출 순서가 곧 계약이다 — 파이프라인 쪽에 인라인으로 두면 그 순서가 우연처럼 보인다.

**실측 근거(원본 주석 그대로)**: CTC는 마지막 음절을 온셋에서 끊어 늘임음(held note)의
감쇠를 따라가지 않는다 — SRT/VAD 이중 실측으로 phrase-final 라인의 86~100%가 median
0.4~0.66초 일찍 끝남이 확인됐다. 이 프로젝트에서도 같은 크기(median 0.438초)로 재현됐고,
이 단계를 빠뜨리면 정렬 결과가 통째로 그만큼 짧아진다(실측: 이 함수 없이 돌린 첫
end-to-end 결과가 |손수정 대비| 0.438s, 이 함수가 있는 원본은 0.060s).
"""
from __future__ import annotations

from typing import Any


def extend_phrase_final_tails(
    results: list[Any], vad_result: Any, clamped: set[int]
) -> None:
    """소절 끝(뒤에 0.3초 이상 갭) 라인의 끝을 실제 발성 끝까지 연장한다.

    라인 끝이 속한 VAD 리전의 끝까지(단 다음 라인 시작 -0.05초, 캡 이내) 라인과 마지막
    글자의 end를 함께 연장한다. 캡은 적응형: 리전 꼬리가 3초 이내이고 다음 라인이 8초
    안에 이어지면 진짜 늘임음으로 보고 +2.5초까지, 그 밖(꼬리>3초 병합 리전 의심, 또는
    간주 직전 라인)은 +1.5초로 보수적으로 자른다. 간주 직전은 리전 끝이 잔향·악기 유입으로
    실제 발성보다 늦게 잡히는 데다 재실행 간 ±1초 가까이 흔들려서 꼬리 길이만으로는 진짜
    늘임음과 구분할 수 없다 — 잔존 3건(사비 중간, 다음 줄 갭 ~3초)과 과연장 1건(간주 앞,
    갭 22초)을 가르는 신호는 다음 라인까지의 갭이었다. 소절 중간(butted) 라인과 이미
    클램프로 잘라낸 라인은 건드리지 않는다.

    ``results``를 **제자리에서 수정**한다(반환값 없음) — 원본과 같은 계약이다.
    """
    for i, r in enumerate(results):
        if i in clamped:
            continue
        next_start = results[i + 1].start_time if i + 1 < len(results) else float("inf")
        if next_start - r.end_time <= 0.3:
            continue  # butted — 다음 음절이 바로 이어지는 라인은 그대로
        region = next(
            (reg for reg in vad_result.regions if reg.start <= r.end_time < reg.end), None
        )
        if region is None:
            continue  # 라인 끝이 발성 리전 밖 — 따라갈 꼬리가 없다
        real_tail = region.end - r.end_time <= 3.0 and next_start - r.end_time < 8.0
        cap = 2.5 if real_tail else 1.5
        new_end = min(region.end, next_start - 0.05, r.end_time + cap)
        if new_end <= r.end_time + 0.05:
            continue
        r.end_time = new_end
        if r.word_segments:
            r.word_segments[-1].end = new_end
