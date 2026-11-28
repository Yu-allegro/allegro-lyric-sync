"""일본어 가사 라인의 발음(모라) 분해 + 한국어 발음 표기 DP 정렬.

오디오/모델 코드와 무관한 순수 텍스트 모듈이다. 흐름은 다음과 같다.

1. ``text_to_moras``: 원문 라인을 ``ja_reading``으로 읽어 모라(가나 1음) 시퀀스로
   분해한다. 각 모라는 원문의 어느 글자 구간에서 왔는지(char_start/char_end)를 들고 있다.
2. ``align_pron_to_moras``: 위키 등에 사람이 적어 둔 한국어 발음 표기를 모라 시퀀스에
   DP(가중 편집거리)로 정렬해 음절별 모라 구간을 찾는다.
3. ``pron_segments_for_line``: 위 둘을 CTC 글자 타이밍과 합쳐 발음 음절별 타임스탬프를
   만든다. 호출부(오디오 파이프라인)는 이 함수만 쓰면 된다.

한국어 발음 표기는 가창 관습을 따르므로 사전 읽기와 어긋나는 경우(예: 조사 は를
"와"로 적는 등)가 흔하다. DP 비용 함수는 그런 불일치도 허용하되 비용을 높게 매겨
품질 점수에 반영한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from allegro_lyric_sync.text.ja_reading import tokenize_reading

# ---------------------------------------------------------------------------
# 데이터 모델
# ---------------------------------------------------------------------------


@dataclass
class Mora:
    """원문 텍스트에서 파생된 모라(발음의 최소 단위) 1개."""

    kana: str
    char_start: int
    char_end: int
    is_ascii: bool = False


@dataclass
class PronSyllable:
    """위키 발음 표기의 한글 음절 1개와, 그것이 매칭된 모라 구간."""

    text: str
    mora_start: int
    mora_end: int
    resolved: bool


# ---------------------------------------------------------------------------
# 모라 분해 (text_to_moras)
# ---------------------------------------------------------------------------

# 직전 가나와 결합해 1모라를 이루는 소문자(요음/외래어 확장 모음)
_SMALL_COMBINING = set("ゃゅょぁぃぅぇぉゎ")

# 연속 ASCII(영단어/숫자, 아포스트로피·하이픈 포함)를 1 유닛으로 묶는 패턴. &/＆도 포함한다
# — pron_style.py가 &를 라틴 낱말 "and"로 렌더하므로(품사를 名詞로 대입해 실제 and
# 토큰과 같은 경로를 태운다) 여기서도 정렬 가능한 유닛으로 인식해야 그 "앤"/"and"
# 음절이 붙을 모라가 생긴다. &가 品詞상 부호(補助記号)라 첫 갈래(_is_japanese_char)로는
# 못 가고, 여기서 놓치면 카라오케 타이밍 백매핑(pron_segments_for_line)이 그 음절을
# 통째로 빠뜨린다(실측: "君&僕"에서 「앤」 세그먼트가 사라짐). Mora.kana에 담기는 값은
# DP 정렬(align_pron_to_moras)에서 is_ascii 모라 취급에만 쓰이고 내용 자체는 채점에
# 안 쓰이므로("&" 그대로 담아도 무방) 굳이 "and"로 바꾸지 않는다 — 표면 그대로 담아야
# 다른 ASCII 낱말과 동일한 계약(Mora.kana가 원문 글자 그대로)을 지킨다.
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9&＆]+(?:['’-][A-Za-z0-9]+)*")

# 완성형 한글 음절 런 — ja 곡에 섞인 한글 구간(«좋아해 きみが» 류 혼합 줄)을 찾는다.
_HANGUL_RUN_RE = re.compile(r"[가-힣]+")

def _is_japanese_char(ch: str) -> bool:
    """히라가나/가타카나/한자 범위인지 (일본어 유닛 판별용)."""
    cp = ord(ch)
    return 0x3040 <= cp <= 0x30FF or 0x3400 <= cp <= 0x9FFF


def _hira_to_kana_moras(hira: str) -> list[str]:
    """히라가나 읽기 문자열을 모라(가나) 리스트로 분해.

    요음(ゃゅょ 등 소문자)은 직전 가나와 결합해 1모라. 촉음(っ)·발음(ん)·장음(ー)은
    각각 독립된 1모라(고전 일본어 박자 규칙과 동일).
    """
    moras: list[str] = []
    for ch in hira:
        if ch in _SMALL_COMBINING and moras:
            moras[-1] += ch
        else:
            moras.append(ch)
    return moras


def _norm_kana_char(ch: str) -> str:
    """가타카나 → 히라가나 (비교용). 장음 ー 등 대응 없는 글자는 그대로."""
    cp = ord(ch)
    if 0x30A1 <= cp <= 0x30F6:
        return chr(cp - 0x60)
    return ch


def _surface_kana_elements(surface: str, base: int):
    """토큰 표면 → [(정규화 모라 또는 None=불투명 블록, char_start, char_end)].

    가나 글자는 자기 위치의 1모라 요소(요음 소문자는 직전에 결합), 그 외(한자·기호)는
    연속 런을 하나의 불투명 블록으로 합친다. 모라→글자 정밀 귀속(_token_mora_char_spans)의
    재료다.
    """
    out: list[list] = []
    for k, ch in enumerate(surface):
        cp = ord(ch)
        if 0x3040 <= cp <= 0x30FF:
            norm = _norm_kana_char(ch)
            if norm in _SMALL_COMBINING and out and out[-1][0] is not None:
                out[-1][0] += norm
                out[-1][2] = base + k + 1
                continue
            out.append([norm, base + k, base + k + 1])
        elif out and out[-1][0] is None:
            out[-1][2] = base + k + 1
        else:
            out.append([None, base + k, base + k + 1])
    return out


def _token_mora_char_spans(
    surface: str, base: int, kana_moras: list[str]
) -> list[tuple[int, int]] | None:
    """토큰 안에서 각 읽기 모라의 글자 구간을 세분한다. 확신이 없으면 None(통짜 폴백).

    왜: 한 토큰의 모든 모라가 토큰 전체 구간을 공유하면, 역매핑에서 그 글자들이 전부
    같은 스팬을 받고 단조 클램프가 첫 글자에 몰아준 뒤 나머지를 제로폭으로 만든다 —
    フラッシュバック(외래어 한 토큰)의 ラ~ク 7글자가 한 시각에 «순간이동»으로 점등한
    실측 사고(JW3N-HvU0MA, 2026-07-28)의 뿌리다. 한자는 낱글자 세분이 원리적으로
    불가하지만 가나는 표면과 읽기가 위치 대응하므로 자명하게 세분된다.

    방식은 후리가나 분배와 같다: 표면의 가나를 앵커로 좌→우 매칭하고, 한자(불투명
    블록) 런은 다음 가나 앵커 앞까지의 읽기 모라를 통째로 갖는다(愛し合える →
    愛=あい, し, 合=あ, え, る). 앵커가 읽기와 안 맞으면(아테지·표기 어긋남) None —
    기존 통짜 동작으로 떨어지는 보수적 실패다.
    """
    elems = _surface_kana_elements(surface, base)
    spans: list[tuple[int, int]] = []
    r, n_r = 0, len(kana_moras)
    k = 0
    while k < len(elems):
        norm, cs, ce = elems[k]
        if norm is not None:
            if r >= n_r or "".join(_norm_kana_char(c) for c in kana_moras[r]) != norm:
                return None
            spans.append((cs, ce))
            r += 1
            k += 1
            continue
        # 불투명 블록 — 다음 가나 앵커 직전까지의 읽기 모라를 갖는다
        k2 = k + 1
        while k2 < len(elems) and elems[k2][0] is None:
            ce = elems[k2][2]
            k2 += 1
        if k2 >= len(elems):
            count = n_r - r
        else:
            anchor = elems[k2][0]
            rr = r
            while rr < n_r and "".join(_norm_kana_char(c) for c in kana_moras[rr]) != anchor:
                rr += 1
            if rr >= n_r:
                return None
            count = rr - r
        if count <= 0:
            return None  # 한자가 읽기 모라 0개 — 앵커 오매칭 신호, 신뢰하지 않는다
        for _ in range(count):
            spans.append((cs, ce))
            r += 1
        k = k2
    return spans if r == n_r else None


def text_to_moras(text: str, tokens: list | None = None) -> list[Mora]:
    """원문 라인을 모라 시퀀스로 분해.

    ``ja_reading``으로 토큰화 + 읽기(히라가나)를 얻은 뒤, 일본어 토큰은 읽기를 모라로
    쪼개고, 비일본어(ASCII 단어/숫자) 토큰은 공백/비ASCII 경계로 묶어 1 Mora로 만든다.
    공백·문장부호는 모라를 만들지 않고 글자 인덱스만 건너뛴다.

    토큰은 원문 글자 구간(start/end)을 직접 들고 오며, 표면을 이어 붙이면 원문이
    복원된다(ja_reading의 계약). 한 토큰에서 나온 여러 모라는 가능하면 **글자 단위로
    정밀 귀속**된다(_token_mora_char_spans — 가나는 위치 대응, 한자 런은 앵커 사이
    읽기를 공유). 귀속이 확실치 않으면 예전처럼 토큰 전체 구간을 공유한다.

    ``tokens``를 주면 재토크나이즈하지 않고 그 읽기로 모라를 만든다 — 오디오 심판이
    고른 대안 읽기(``pron_style.candidate_token_sets``)의 모라 수를 그대로 반영하려는
    호출부를 위한 것이다. 생략하면(``None``) 기존과 동일하게 ``tokenize_reading(text)``로
    새로 토큰화한다 — 기존 호출자는 무변경.

    비일본어 런 안에 완성형 한글이 섞여 있으면(«좋아해 きみが» 같은 혼합 줄) 그 구간도
    모라로 만든다(``ko_reading.hangul_line_moras``를 재료로 — 자모 분해→가타카나 근사).
    예전에는 ASCII도 일본어도 아니라 통째로 빠져(감사 2차 M1) romaji_line이 그 구간을
    삭제한 채 렌더했다. is_ascii=False로 담는다 — ASCII 유닛과 달리 DP 정렬(ja 발음)에서
    별도 취급이 필요 없고, kana_romaji가 가타카나를 히라가나로 정규화한 뒤 표에서 찾으므로
    romaji 렌더러가 별도 분기 없이 그대로 읽는다.
    """
    if tokens is None:
        tokens = tokenize_reading(text)
    moras: list[Mora] = []
    i, n = 0, len(tokens)
    while i < n:
        token = tokens[i]
        if any(_is_japanese_char(c) for c in token.surface):
            kana_moras = _hira_to_kana_moras(token.reading)
            fine = _token_mora_char_spans(token.surface, token.start, kana_moras)
            if fine is None:
                fine = [(token.start, token.end)] * len(kana_moras)
            for kana, (cs, ce) in zip(kana_moras, fine):
                moras.append(Mora(kana=kana, char_start=cs, char_end=ce))
            i += 1
            continue

        # 비일본어 토큰은 인접한 것끼리 한 덩이로 묶어서 본다 — 형태소 분석기는 Don't를
        # Don / ' / t 로 쪼개므로 토큰 단위로 ASCII 단어 경계를 잡으면 아포스트로피
        # 단어가 갈라져 유닛 수가 늘어난다. 토큰 구간이 빈틈 없이 이어진다는 계약을
        # 이용해 원문 구간을 통째로 보고 경계를 다시 잡는다.
        j = i
        while j + 1 < n and not any(_is_japanese_char(c) for c in tokens[j + 1].surface):
            j += 1
        run_start, run_end = token.start, tokens[j].end
        run_text = text[run_start:run_end]
        run_moras: list[Mora] = []
        for match in _ASCII_WORD_RE.finditer(run_text):
            run_moras.append(
                Mora(
                    kana=match.group(),
                    char_start=run_start + match.start(),
                    char_end=run_start + match.end(),
                    is_ascii=True,
                )
            )
        if _HANGUL_RUN_RE.search(run_text):
            # 한글 하위런만 골라 먹인다(런 전체를 먹이면 ASCII 문자까지 낱개 통과돼
            # 위 ASCII_WORD_RE 결과와 겹친다 — hangul_line_moras 자체는 비한글도
            # 통과시키는 범용 함수라서다).
            from allegro_lyric_sync.text.ko_reading import hangul_line_moras

            for hangul_match in _HANGUL_RUN_RE.finditer(run_text):
                base = run_start + hangul_match.start()
                for kana, cs, ce in hangul_line_moras(hangul_match.group()):
                    run_moras.append(Mora(kana=kana, char_start=base + cs, char_end=base + ce))
        run_moras.sort(key=lambda m: m.char_start)
        moras.extend(run_moras)
        i = j + 1
    return moras


# ---------------------------------------------------------------------------
# 가나 -> 기대 한글 초성/모음 표 (DP 비용 함수용)
# ---------------------------------------------------------------------------

# (행, 모음) — 행은 ROW_ONSETS의 키와 대응
_KANA_TABLE: dict[str, tuple[str, str]] = {
    "あ": ("あ", "a"), "い": ("あ", "i"), "う": ("あ", "u"), "え": ("あ", "e"), "お": ("あ", "o"),
    "か": ("か", "a"), "き": ("か", "i"), "く": ("か", "u"), "け": ("か", "e"), "こ": ("か", "o"),
    "が": ("が", "a"), "ぎ": ("が", "i"), "ぐ": ("が", "u"), "げ": ("が", "e"), "ご": ("が", "o"),
    "さ": ("さ", "a"), "し": ("さ", "i"), "す": ("さ", "u"), "せ": ("さ", "e"), "そ": ("さ", "o"),
    "ざ": ("ざ", "a"), "じ": ("ざ", "i"), "ず": ("ざ", "u"), "ぜ": ("ざ", "e"), "ぞ": ("ざ", "o"),
    "た": ("た", "a"), "ち": ("た", "i"), "つ": ("た", "u"), "て": ("た", "e"), "と": ("た", "o"),
    "だ": ("だ", "a"), "ぢ": ("だ", "i"), "づ": ("だ", "u"), "で": ("だ", "e"), "ど": ("だ", "o"),
    "な": ("な", "a"), "に": ("な", "i"), "ぬ": ("な", "u"), "ね": ("な", "e"), "の": ("な", "o"),
    "は": ("は", "a"), "ひ": ("は", "i"), "ふ": ("は", "u"), "へ": ("は", "e"), "ほ": ("は", "o"),
    "ば": ("ば", "a"), "び": ("ば", "i"), "ぶ": ("ば", "u"), "べ": ("ば", "e"), "ぼ": ("ば", "o"),
    "ぱ": ("ぱ", "a"), "ぴ": ("ぱ", "i"), "ぷ": ("ぱ", "u"), "ぺ": ("ぱ", "e"), "ぽ": ("ぱ", "o"),
    "ま": ("ま", "a"), "み": ("ま", "i"), "む": ("ま", "u"), "め": ("ま", "e"), "も": ("ま", "o"),
    "や": ("や", "a"), "ゆ": ("や", "u"), "よ": ("や", "o"),
    "ら": ("ら", "a"), "り": ("ら", "i"), "る": ("ら", "u"), "れ": ("ら", "e"), "ろ": ("ら", "o"),
    "わ": ("わ", "a"), "ゐ": ("わ", "i"), "ゑ": ("わ", "e"), "を": ("わ", "o"),
}

# 요음/외래어 확장 소문자가 부여하는 모음
_SMALL_VOWEL: dict[str, str] = {
    "ゃ": "a", "ゅ": "u", "ょ": "o", "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゎ": "a",
}

# 행 -> 허용 가능한 한글 초성 집합 (고쥬온 + 탁음/반탁음)
_ROW_ONSETS: dict[str, set[str]] = {
    "あ": {"ㅇ"},
    "か": {"ㄱ", "ㅋ", "ㄲ"},
    "が": {"ㄱ", "ㄲ"},
    "さ": {"ㅅ", "ㅆ"},
    "ざ": {"ㅈ", "ㅉ"},
    "た": {"ㄷ", "ㅌ", "ㄸ", "ㅊ", "ㅉ"},
    "だ": {"ㄷ", "ㄸ"},
    "な": {"ㄴ"},
    "は": {"ㅎ"},
    "ば": {"ㅂ", "ㅃ"},
    "ぱ": {"ㅍ", "ㅃ"},
    "ま": {"ㅁ"},
    "や": {"ㅇ"},
    "ら": {"ㄹ"},
    "わ": {"ㅇ"},
}

# 한글 중성(모음) -> 일본어 5모음 그룹으로 단순화
_VOWEL_GROUP: dict[str, str] = {
    "ㅏ": "a", "ㅑ": "a", "ㅘ": "a",
    "ㅐ": "e", "ㅒ": "e", "ㅔ": "e", "ㅖ": "e", "ㅙ": "e", "ㅞ": "e",
    "ㅓ": "eo", "ㅕ": "eo", "ㅝ": "eo",
    "ㅗ": "o", "ㅛ": "o",
    "ㅚ": "e",
    "ㅜ": "u", "ㅠ": "u",
    "ㅟ": "i",
    "ㅡ": "eu",
    "ㅢ": "i",
    "ㅣ": "i",
}

_HANGUL_BASE = 0xAC00
_HANGUL_END = 0xD7A3
_CHO = list("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ")
_JUNG = list("ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ")
_JONG = [""] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")

_LOW_COST = 0.05
_PARTIAL_COST = 0.35
_MID_COST = 0.5
_GAP_COST = 0.55
_INSERT_COST = 0.6
_HIGH_COST = 0.9
_ASCII_COST = 0.1


def _decompose_hangul(ch: str) -> tuple[str, str, str] | None:
    if len(ch) != 1 or not (_HANGUL_BASE <= ord(ch) <= _HANGUL_END):
        return None
    code = ord(ch) - _HANGUL_BASE
    cho = code // (21 * 28)
    jung = (code % (21 * 28)) // 28
    jong = code % 28
    return _CHO[cho], _JUNG[jung], _JONG[jong]


def _kana_row_vowel(kana: str) -> tuple[str, str] | None:
    """가나(1~2자)에서 (행, 모음)을 얻는다. 요음/외래어 확장 소문자는 직전 가나의
    행 + 소문자의 모음을 조합한다."""
    if len(kana) == 1:
        return _KANA_TABLE.get(kana)
    if len(kana) == 2 and kana[1] in _SMALL_VOWEL:
        base = _KANA_TABLE.get(kana[0])
        if base is None:
            return None
        return base[0], _SMALL_VOWEL[kana[1]]
    return None


def _match_cost(moras: list[Mora], i: int, syllable: str) -> float:
    """모라 moras[i]와 한글 음절 syllable의 매칭 비용 (0=완전 일치, 1에 가까울수록 불일치)."""
    mora = moras[i]
    if mora.is_ascii:
        return _ASCII_COST

    decomposed = _decompose_hangul(syllable)
    if decomposed is None:
        return _HIGH_COST
    cho, jung, _jong = decomposed
    vowel_actual = _VOWEL_GROUP.get(jung)

    if mora.kana == "ん":
        return _LOW_COST if cho in {"ㅇ", "ㄴ", "ㅁ"} else _HIGH_COST

    if mora.kana == "っ":
        # 촉음은 보통 직전 음절 받침으로 흡수되므로 직접 매칭은 드물다.
        return _MID_COST

    if mora.kana == "ー":
        expected_vowel = None
        if i > 0 and not moras[i - 1].is_ascii and moras[i - 1].kana not in ("ん", "っ", "ー"):
            prev_info = _kana_row_vowel(moras[i - 1].kana)
            if prev_info:
                expected_vowel = prev_info[1]
        if expected_vowel is not None and vowel_actual == expected_vowel:
            return _LOW_COST
        if cho == "ㅇ":
            return _PARTIAL_COST
        return _HIGH_COST

    info = _kana_row_vowel(mora.kana)
    if info is None:
        return _MID_COST
    row, vowel_expected = info
    onset_ok = cho in _ROW_ONSETS.get(row, set())
    vowel_ok = vowel_actual == vowel_expected
    if onset_ok and vowel_ok:
        return 0.0
    if onset_ok or vowel_ok:
        return _PARTIAL_COST
    return _HIGH_COST


def _mora_skip_cost(mora: Mora) -> float:
    if mora.kana in ("っ", "ん"):
        return _LOW_COST
    return _GAP_COST


def _syll_extra(moras: list[Mora], i: int) -> tuple[float, bool]:
    """대기 중인(아직 소비되지 않은) 모라 i에 음절 하나를 추가 배정.

    반환: (비용, 실제로 모라 i에 배정됐는지). ASCII 유닛에만 허용되며, 그 외에는
    매칭될 모라가 없는 순수 삽입(미해결)으로 처리한다."""
    if i < len(moras) and moras[i].is_ascii:
        return _ASCII_COST, True
    return _INSERT_COST, False


# ---------------------------------------------------------------------------
# DP 정렬 (align_pron_to_moras)
# ---------------------------------------------------------------------------


def align_pron_to_moras(moras: list[Mora], pron: str) -> tuple[list[PronSyllable], float]:
    """위키 발음 문자열(공백 포함 한글)을 모라 시퀀스에 DP 정렬.

    허용 연산: 모라:음절 1:1 매칭(대체 비용 포함), 모라 단독 소실(촉음/발음은 저비용
    = 직전 음절 받침 흡수, 그 외는 중간비용), ASCII 유닛에 여러 음절을 몰아 배정
    (저비용), 매칭될 모라가 없는 음절 순수 삽입(미해결, 중간비용).

    반환: (음절 리스트, 품질 점수 0~1). 품질 = 매칭된 음절 비율 x 평균 유사도.
    """
    syllables = [c for c in pron if not c.isspace()]
    m, s = len(moras), len(syllables)
    if m == 0 or s == 0:
        return [], 0.0

    cost = [[0.0] * (s + 1) for _ in range(m + 1)]
    back: list[list[tuple]] = [[() for _ in range(s + 1)] for _ in range(m + 1)]

    for i in range(1, m + 1):
        cost[i][0] = cost[i - 1][0] + _mora_skip_cost(moras[i - 1])
        back[i][0] = ("skip",)
    for j in range(1, s + 1):
        extra_cost, claims = _syll_extra(moras, 0)
        cost[0][j] = cost[0][j - 1] + extra_cost
        back[0][j] = ("extra", 0, claims)

    for i in range(1, m + 1):
        for j in range(1, s + 1):
            best_cost = cost[i - 1][j - 1] + _match_cost(moras, i - 1, syllables[j - 1])
            best_back: tuple = ("match",)

            skip_cost = cost[i - 1][j] + _mora_skip_cost(moras[i - 1])
            if skip_cost < best_cost:
                best_cost, best_back = skip_cost, ("skip",)

            extra_cost, claims = _syll_extra(moras, i)
            ex_cost = cost[i][j - 1] + extra_cost
            if ex_cost < best_cost:
                best_cost, best_back = ex_cost, ("extra", i, claims)

            cost[i][j] = best_cost
            back[i][j] = best_back

    # 역추적 (역순으로 모은 뒤 뒤집어서 시간순으로 정리)
    events: list[tuple] = []
    i, j = m, s
    while i > 0 or j > 0:
        op = back[i][j]
        if op[0] == "match":
            events.append(("match", i - 1, j - 1))
            i, j = i - 1, j - 1
        elif op[0] == "skip":
            events.append(("skip", i - 1))
            i -= 1
        else:
            _, mora_idx, claims = op
            events.append(("extra", mora_idx, j - 1, claims))
            j -= 1
    events.reverse()

    result: list[PronSyllable] = []
    costs: list[float] = []
    last_end: int | None = None
    for ev in events:
        if ev[0] == "match":
            _, mora_idx, syl_idx = ev
            c = _match_cost(moras, mora_idx, syllables[syl_idx])
            result.append(
                PronSyllable(
                    text=syllables[syl_idx], mora_start=mora_idx, mora_end=mora_idx + 1, resolved=True
                )
            )
            costs.append(c)
            last_end = mora_idx + 1
        elif ev[0] == "extra":
            _, mora_idx, syl_idx, claims = ev
            if claims:
                result.append(
                    PronSyllable(
                        text=syllables[syl_idx],
                        mora_start=mora_idx,
                        mora_end=mora_idx + 1,
                        resolved=True,
                    )
                )
                costs.append(_ASCII_COST)
                last_end = mora_idx + 1
            else:
                result.append(
                    PronSyllable(text=syllables[syl_idx], mora_start=-1, mora_end=-1, resolved=False)
                )
                costs.append(_INSERT_COST)
        else:  # skip
            _, mora_idx = ev
            kana = moras[mora_idx].kana
            if (
                kana in ("っ", "ん")
                and result
                and result[-1].resolved
                and last_end == mora_idx
            ):
                prev = result[-1]
                result[-1] = PronSyllable(
                    text=prev.text, mora_start=prev.mora_start, mora_end=mora_idx + 1, resolved=True
                )
                last_end = mora_idx + 1
            # else: 매칭되는 음절이 없는 모라는 조용히 버려진다 (커버리지에 영향 없음)

    resolved_costs = [c for syl, c in zip(result, costs) if syl.resolved]
    if not result:
        quality = 0.0
    else:
        matched_ratio = len(resolved_costs) / len(result)
        avg_similarity = (
            sum(1.0 - c for c in resolved_costs) / len(resolved_costs) if resolved_costs else 0.0
        )
        quality = matched_ratio * avg_similarity

    return result, quality


# ---------------------------------------------------------------------------
# CTC 글자 타이밍과의 통합 (pron_segments_for_line)
# ---------------------------------------------------------------------------

_QUALITY_THRESHOLD = 0.6


def _build_char_time(
    text: str, char_spans: list[tuple[str, float, float]]
) -> list[tuple[float, float] | None]:
    """원문 글자별 (start, end) 시간. char_spans는 원문 순서의 부분열이며 일부 글자가
    누락될 수 있다. 누락된 글자는 이웃 글자 시간으로 선형 보간한다.
    스팬은 (글자, start, end) 또는 뒤에 confidence가 붙은 (글자, start, end, conf)도 허용한다."""
    times: list[tuple[float, float] | None] = [None] * len(text)
    p = 0
    for span in char_spans:
        ch, start, end = span[0], span[1], span[2]
        q = p
        while q < len(text) and text[q] != ch:
            q += 1
        if q >= len(text):
            continue
        times[q] = (start, end)
        p = q + 1

    known = [idx for idx, v in enumerate(times) if v is not None]
    if not known:
        return times

    for idx in range(known[0]):
        times[idx] = times[known[0]]
    for idx in range(known[-1] + 1, len(text)):
        times[idx] = times[known[-1]]

    for a, b in zip(known, known[1:]):
        gap = b - a
        if gap <= 1:
            continue
        gap_start = times[a][1]
        gap_end = times[b][0]
        step = (gap_end - gap_start) / gap
        for k in range(1, gap):
            times[a + k] = (gap_start + step * (k - 1), gap_start + step * k)

    return times


def _build_mora_time(
    moras: list[Mora], char_time: list[tuple[float, float] | None]
) -> list[tuple[float, float]]:
    """모라별 (start, end). 같은 글자 구간을 공유하는 모라들은 그 구간의 시간을
    모라 개수만큼 균등 분할한다."""
    result: list[tuple[float, float]] = [(0.0, 0.0)] * len(moras)
    i, n = 0, len(moras)
    while i < n:
        j = i
        span = (moras[i].char_start, moras[i].char_end)
        while j + 1 < n and (moras[j + 1].char_start, moras[j + 1].char_end) == span:
            j += 1

        cs, ce = span
        sub_times = [t for t in char_time[cs:ce] if t is not None]
        if sub_times:
            token_start, token_end = sub_times[0][0], sub_times[-1][1]
        else:
            token_start = token_end = 0.0

        count = j - i + 1
        total = max(token_end - token_start, 0.0)
        for k in range(count):
            result[i + k] = (
                token_start + total * k / count,
                token_start + total * (k + 1) / count,
            )
        i = j + 1
    return result


def pron_segments_for_line(
    char_spans: list[tuple[str, float, float]],
    text: str,
    pron: str,
) -> list[dict] | None:
    """CTC 글자 타이밍 + 위키 발음을 합쳐 발음 음절별 타임스탬프를 만든다.

    글자 타이밍 -> 모라 수로 비례 분할해 모라별 시간을 만들고, DP 정렬 결과로
    음절별 시간을 배정한다. 인접 음절 시간은 단조 증가하도록 클램프한다.
    품질 점수가 낮으면(정렬을 신뢰할 수 없으면) None을 반환해 호출부가 그라데이션
    폴백을 쓰도록 한다.
    """
    if not char_spans or not text.strip():
        return None

    moras = text_to_moras(text)
    if not moras:
        return None

    pron_syllables, quality = align_pron_to_moras(moras, pron)
    if quality < _QUALITY_THRESHOLD or not pron_syllables:
        return None

    char_time = _build_char_time(text, char_spans)
    mora_time = _build_mora_time(moras, char_time)

    segments: list[dict] = []
    i, n = 0, len(pron_syllables)
    while i < n:
        syl = pron_syllables[i]
        if not syl.resolved or syl.mora_start < 0:
            i += 1
            continue

        j = i
        while (
            j + 1 < n
            and pron_syllables[j + 1].resolved
            and pron_syllables[j + 1].mora_start == syl.mora_start
            and pron_syllables[j + 1].mora_end == syl.mora_end
        ):
            j += 1
        group = pron_syllables[i : j + 1]

        start, _ = mora_time[syl.mora_start]
        if syl.mora_end - syl.mora_start > 1:
            _, end = mora_time[syl.mora_end - 1]
        else:
            _, end = mora_time[syl.mora_start]
        total = max(end - start, 0.0)

        count = len(group)
        for idx, g in enumerate(group):
            segments.append(
                {
                    "text": g.text,
                    "start": start + total * idx / count,
                    "end": start + total * (idx + 1) / count,
                    "resolved": True,
                }
            )
        i = j + 1

    for idx in range(1, len(segments)):
        if segments[idx]["start"] < segments[idx - 1]["end"]:
            segments[idx]["start"] = segments[idx - 1]["end"]
        if segments[idx]["end"] < segments[idx]["start"]:
            segments[idx]["end"] = segments[idx]["start"]

    return segments if segments else None


def mora_segments_for_line(
    char_spans: list[tuple[str, float, float]],
    text: str,
    tokens: list | None = None,
) -> list[tuple[int, float, float]] | None:
    """CTC 글자 타이밍을 모라별 (모라 인덱스, start, end)로 환산한다. 실패 시 None.

    ``pron_segments_for_line``이 «글자 타이밍 → 모라 → 한글 발음 음절»의 마지막 단계까지
    가는 것과 달리, 여기서는 **모라에서 멈춘다** — 한글이 아닌 다른 표기(romaji 등)는
    모라와 1:1로 대응하므로 DP 정렬 없이 이 시각을 그대로 쓰면 된다. 반환 길이는 항상
    ``text_to_moras(text, tokens=tokens)``의 모라 수와 같으므로, 호출부는 자기 표기의
    토큰 수와 비교해 어긋나면 시각 부여를 포기할 수 있다.

    ``tokens``를 주면 그 읽기로 모라를 만든다(오디오 심판이 이긴 후보 —
    ``pron_style.candidate_token_sets``). 시각은 단조 증가하도록 클램프한다.
    """
    if not char_spans or not text.strip():
        return None

    moras = text_to_moras(text, tokens=tokens)
    if not moras:
        return None

    char_time = _build_char_time(text, char_spans)
    if all(t is None for t in char_time):
        return None

    spans = [{"start": s, "end": e} for s, e in _build_mora_time(moras, char_time)]
    _clamp_monotonic(spans)
    return [(i, span["start"], span["end"]) for i, span in enumerate(spans)]


# ---------------------------------------------------------------------------
# 독음(ko) 정렬 결과의 역매핑 (map_pron_alignment_to_line)
# ---------------------------------------------------------------------------


def _clamp_monotonic(spans: list[dict]) -> None:
    """인접 span 시간을 단조 증가하도록 제자리 클램프."""
    for idx in range(1, len(spans)):
        if spans[idx]["start"] < spans[idx - 1]["end"]:
            spans[idx]["start"] = spans[idx - 1]["end"]
        if spans[idx]["end"] < spans[idx]["start"]:
            spans[idx]["end"] = spans[idx]["start"]


def _geomean(values: list[float]) -> float | None:
    """양수 값들의 기하평균 (0/None 제외). 없으면 None. CTC conf는 확률/지수라 기하평균이 자연스럽다."""
    import math

    xs = [v for v in values if v is not None and v > 0]
    if not xs:
        return None
    return math.exp(sum(math.log(v) for v in xs) / len(xs))


def _syllable_confidences(
    syllables: list[str], pron_char_spans: list
) -> list[float | None]:
    """ko CTC 정렬 스팬의 음절별 confidence를 ``syllables`` 위치에 매핑.

    ``pron_char_spans``는 (음절, start, end[, confidence])의 부분열이며 일부 음절(OOV)이
    누락될 수 있다 — ``_build_char_time``의 글자 매칭과 동일 로직으로 순서대로 맞춘다.
    conf가 없는(3-튜플) 스팬이나 매칭 안 된 음절은 None(호출부가 라인 기하평균으로 폴백)."""
    confs: list[float | None] = [None] * len(syllables)
    p = 0
    for span in pron_char_spans:
        ch = span[0]
        conf = span[3] if len(span) > 3 else None
        q = p
        while q < len(syllables) and syllables[q] != ch:
            q += 1
        if q >= len(syllables):
            continue
        confs[q] = conf
        p = q + 1
    return confs


def map_pron_alignment_to_line(
    text: str,
    pron: str,
    pron_char_spans: list[tuple[str, float, float]],
) -> tuple[list[dict] | None, list[dict] | None]:
    """독음(한국어 발음)으로 정렬한 CTC 결과를 원문 라인에 역매핑한다.

    ``pron_segments_for_line``의 역방향이다. 저기서는 원문 글자 타이밍 → 모라 →
    발음 음절 순으로 시간을 만들었다면, 여기서는 발음 음절이 이미 오디오에 정렬돼
    있고(ko CTC), 그 음절 시간을 모라를 거쳐 원문 글자에 되돌린다.

    체인: 발음 음절 k ─(DP 정렬)→ 모라 구간 ─(모라의 char_start/end)→ 원문 글자.

    Args:
        text: 원문 라인 (표시용, 한자 포함).
        pron: 위키 발음 표기(공백 포함 한글).
        pron_char_spans: ko CTC 정렬의 한글 음절별 (음절, start, end). 공백은 없고
            일부 음절(OOV)이 누락될 수 있다 — 누락 음절은 이웃으로 보간한다.

    Returns:
        (word_segments, pron_segments)
        - pron_segments: [{text, start, end, resolved}] 발음 음절별 스팬 — 노트 앵커·
          발음 표시용. 음절 정렬이 하나라도 있으면 항상 만든다.
        - word_segments: [{word, start, end}] 원문 글자별 스팬 — 모라 역매핑이
          성공하고 품질이 임계값 이상일 때만. 매핑 불가 라인은 None(라인 타이밍만).
        음절 정렬 자체가 비었으면 (None, None).
    """
    syllables = [c for c in pron if not c.isspace()]
    if not syllables or not pron_char_spans:
        return None, None

    # 누락 음절을 이웃으로 보간해 음절별 (start, end)를 만든다 (원문 글자 보간과 동일 로직)
    syl_time = _build_char_time("".join(syllables), pron_char_spans)
    if all(t is None for t in syl_time):
        return None, None
    # 음절별 confidence(ko CTC) — pron_segments 표시·글자 conf 역매핑용
    syl_conf = _syllable_confidences(syllables, pron_char_spans)

    pron_segments: list[dict] = []
    for k, syl in enumerate(syllables):
        t = syl_time[k]
        if t is None:
            continue
        seg = {"text": syl, "start": t[0], "end": t[1], "resolved": True}
        if syl_conf[k] is not None:
            seg["confidence"] = round(syl_conf[k], 6)
        pron_segments.append(seg)
    _clamp_monotonic(pron_segments)

    words = _map_syllable_times_to_chars(text, pron, syllables, syl_time, syl_conf)
    return words, (pron_segments or None)


def _map_syllable_times_to_chars(
    text: str,
    pron: str,
    syllables: list[str],
    syl_time: list[tuple[float, float] | None],
    syl_conf: list[float | None] | None = None,
) -> list[dict] | None:
    """발음 음절 시간을 모라 역매핑으로 원문 글자에 분배. 실패 시 None.

    ``syl_conf``를 주면 각 글자에 매핑된 음절(들)의 conf 기하평균을 글자 conf로 실어
    반환한다 (한 라인 안에서 글자별 conf가 달라지도록). 매핑 불가/보간 글자는 conf 없음
    → 호출부(worker)가 라인 기하평균으로 폴백한다."""
    try:
        moras = text_to_moras(text)
        if not moras:
            return None
        result_syls, quality = align_pron_to_moras(moras, pron)
        # DP 결과는 음절 1개당 1 엔트리 → syl_time과 인덱스가 1:1이어야 한다
        if quality < _QUALITY_THRESHOLD or len(result_syls) != len(syllables):
            return None

        char_s: list[float | None] = [None] * len(text)
        char_e: list[float | None] = [None] * len(text)
        # 글자별로 그 글자를 덮은 음절들의 conf를 모아 둔다 (뒤에서 기하평균)
        char_confs: list[list[float]] = [[] for _ in range(len(text))]
        for k, ps in enumerate(result_syls):
            if not ps.resolved or ps.mora_start < 0:
                continue
            t = syl_time[k]
            if t is None:
                continue
            c_conf = syl_conf[k] if syl_conf is not None and k < len(syl_conf) else None
            for mi in range(ps.mora_start, ps.mora_end):
                if not 0 <= mi < len(moras):
                    continue
                for c in range(moras[mi].char_start, moras[mi].char_end):
                    if not 0 <= c < len(text):
                        continue
                    if char_s[c] is None or t[0] < char_s[c]:
                        char_s[c] = t[0]
                    if char_e[c] is None or t[1] > char_e[c]:
                        char_e[c] = t[1]
                    if c_conf is not None:
                        char_confs[c].append(c_conf)

        known = [i for i in range(len(text)) if char_s[i] is not None]
        if not known:
            return None
        for i in range(known[0]):
            char_s[i], char_e[i] = char_s[known[0]], char_e[known[0]]
        for i in range(known[-1] + 1, len(text)):
            char_s[i], char_e[i] = char_s[known[-1]], char_e[known[-1]]
        for a, b in zip(known, known[1:]):
            if b - a <= 1:
                continue
            gs, ge = char_e[a], char_s[b]
            step = (ge - gs) / (b - a)
            for kk in range(1, b - a):
                char_s[a + kk] = gs + step * (kk - 1)
                char_e[a + kk] = gs + step * kk

        words: list[dict] = []
        for c, ch in enumerate(text):
            if ch.isspace() or char_s[c] is None:
                continue
            w = {"word": ch, "start": char_s[c], "end": char_e[c]}
            conf = _geomean(char_confs[c])
            if conf is not None:
                w["confidence"] = round(conf, 6)
            words.append(w)
        _clamp_monotonic(words)
        return words or None
    except Exception:
        return None
