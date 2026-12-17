"""Project 2-pass kana syllable timings back onto original Japanese text.

2-pass refinement (``omniASR``) produces smooth, continuous syllable spans in
``seg["pron_segs"]["kana"]``, while ``seg["words"]`` still holds the sparse
40-80ms anchor spikes from 1-pass OWSM. This module projects the continuous
2-pass ``kana`` spans onto the original Japanese morphemes/characters (splitting
pure kana per mora/character, keeping multi-kanji words intact, and preserving
punctuation/spaces losslessly) without touching ``alignment/``.
"""
from __future__ import annotations

import logging
import math
import re
import unicodedata
from typing import Any

from allegro_lyric_sync.text.ja_reading import tokenize_reading

logger = logging.getLogger(__name__)

_KANJI_RE = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF々〆ヶ]")
_KANA_CHAR_RE = re.compile(r"[\u3041-\u3096\u30A1-\u30FA\u30FC]")
_SMALL_YOON = frozenset("ゃゅょぁぃぅぇぉャュョァィゥェォ")

_EQUIV_KANA_PAIRS = frozenset(
    {
        ("は", "わ"),
        ("わ", "は"),
        ("へ", "え"),
        ("え", "へ"),
        ("を", "お"),
        ("お", "を"),
        ("う", "お"),
        ("お", "う"),
        ("う", "ー"),
        ("ー", "う"),
        ("お", "ー"),
        ("ー", "お"),
        ("い", "ー"),
        ("ー", "い"),
        ("え", "い"),
        ("い", "え"),
    }
)


def _to_hiragana(text: str) -> str:
    """Normalize katakana characters to hiragana while preserving length."""
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        elif ch == "ヴ":
            out.append("ゔ")
        else:
            out.append(ch)
    return "".join(out)


def _norm_kana_only(text: str) -> str:
    """Return normalized hiragana/alphanumeric characters used for kana matching."""
    hira = _to_hiragana(unicodedata.normalize("NFKC", text)).lower()
    out: list[str] = []
    for ch in hira:
        if _KANA_CHAR_RE.match(ch) or ch.isalnum():
            out.append(ch)
    return "".join(out)


def _is_kana_char(ch: str) -> bool:
    return bool(_KANA_CHAR_RE.match(ch))


def _has_pronounceable(text: str) -> bool:
    return any(_is_kana_char(ch) or _KANJI_RE.match(ch) or ch.isalnum() for ch in text)


def _split_kana_mora(surface: str) -> list[str]:
    """Split pure kana surface into per-mora chunks (grouping small yoon with preceding)."""
    units: list[str] = []
    for ch in surface:
        if ch in _SMALL_YOON and units and _is_kana_char(units[-1][-1]):
            units[-1] += ch
        else:
            units.append(ch)
    return units


def _kana_char_matches(a: str, b: str) -> bool:
    return a == b or (a, b) in _EQUIV_KANA_PAIRS


def _split_token_to_units(surface: str, reading: str) -> list[tuple[str, str]]:
    """Split one ``ReadingToken`` into ``(surface_unit, reading_unit)`` pairs.

    Invariant: ``"".join(u[0] for u in units) == surface``.
    """
    if not surface:
        return []
    norm_read = _norm_kana_only(reading)
    if not norm_read or not _has_pronounceable(surface):
        return [(surface, "")]

    if all(_is_kana_char(ch) for ch in surface):
        mora = _split_kana_mora(surface)
        mora_readings = [_norm_kana_only(m) for m in mora]
        if "".join(mora_readings) == norm_read or len(mora) == 1:
            return list(zip(mora, mora_readings, strict=True))
        # Pronunciation override (e.g. particle は→わ): attach reading proportionally
        if len(mora) == len(norm_read):
            return list(zip(mora, list(norm_read), strict=True))
        return [(surface, norm_read)]

    if not any(_KANJI_RE.match(ch) for ch in surface):
        return [(surface, norm_read)]

    # Mixed kanji + kana (e.g. 見つめ / みつめ, 諦め / あきらめ, 真っ直ぐ / まっすぐ)
    lead_chars: list[str] = []
    r_start = 0
    s_start = 0
    while s_start < len(surface) and _is_kana_char(surface[s_start]):
        ch = surface[s_start]
        ch_read = _norm_kana_only(ch)
        if r_start < len(norm_read) and _kana_char_matches(norm_read[r_start], ch_read):
            lead_chars.append(ch)
            r_start += 1
            s_start += 1
        else:
            break

    trail_chars: list[str] = []
    r_end = len(norm_read)
    s_end = len(surface)
    while s_end > s_start and _is_kana_char(surface[s_end - 1]):
        ch = surface[s_end - 1]
        ch_read = _norm_kana_only(ch)
        if r_end > r_start and _kana_char_matches(norm_read[r_end - 1], ch_read):
            trail_chars.append(ch)
            r_end -= 1
            s_end -= 1
        else:
            break
    trail_chars.reverse()

    # Do not leave empty stem reading if peeling consumed everything
    if s_end > s_start and r_end <= r_start:
        return [(surface, norm_read)]

    units: list[tuple[str, str]] = []
    for m in _split_kana_mora("".join(lead_chars)):
        units.append((m, _norm_kana_only(m)))
    if s_end > s_start:
        units.append((surface[s_start:s_end], norm_read[r_start:r_end]))
    for m in _split_kana_mora("".join(trail_chars)):
        units.append((m, _norm_kana_only(m)))
    return units


def _flatten_kana_segs(
    kana_segs: list[dict[str, Any]],
    line_start: float,
    line_end: float,
) -> list[tuple[str, float, float]]:
    """Expand ``pron_segs["kana"]`` into per-character ``(char, start, end)`` spans."""
    chars: list[tuple[str, float, float]] = []
    for seg in kana_segs:
        if not isinstance(seg, dict):
            continue
        raw = str(seg.get("text") if seg.get("text") is not None else seg.get("word") or "")
        norm = _norm_kana_only(raw)
        if not norm:
            continue
        s = float(seg.get("start", line_start))
        e = float(seg.get("end", s))
        if not (math.isfinite(s) and math.isfinite(e)):
            continue
        s = max(line_start, min(line_end, s))
        e = max(s, min(line_end, e))
        n = len(norm)
        if n == 1:
            chars.append((norm, s, e))
        else:
            step = (e - s) / float(n)
            for idx, ch in enumerate(norm):
                cs = s + idx * step
                ce = e if idx == n - 1 else s + (idx + 1) * step
                chars.append((ch, cs, ce))
    return chars


def _match_at(kana_chars: list[tuple[str, float, float]], pos: int, target: str) -> bool:
    if pos + len(target) > len(kana_chars):
        return False
    return all(_kana_char_matches(kana_chars[pos + i][0], target[i]) for i in range(len(target)))


def project_kana_segs_to_words(
    text: str,
    kana_segs: list[dict[str, Any]],
    line_start: float,
    line_end: float,
) -> list[dict[str, Any]] | None:
    """Project 2-pass ``kana`` spans onto original Japanese ``text``.

    Returns ``None`` if the kana spans cannot be matched cleanly.
    """
    if not text or not kana_segs or not (math.isfinite(line_start) and math.isfinite(line_end)):
        return None
    if line_end <= line_start:
        return None

    kana_chars = _flatten_kana_segs(kana_segs, line_start, line_end)
    if not kana_chars:
        return None

    tokens = tokenize_reading(text)
    if not tokens:
        return None

    units: list[tuple[str, str]] = []
    for tok in tokens:
        units.extend(_split_token_to_units(tok.surface, tok.reading))
    if not units:
        return None

    # Verify lossless text reconstruction invariant
    if "".join(u[0] for u in units) != text:
        return None

    pos = 0
    n_kana = len(kana_chars)
    cursor = line_start
    out_words: list[dict[str, Any]] = []

    for surface_unit, read_unit in units:
        if not read_unit:
            out_words.append(
                {
                    "word": surface_unit,
                    "start": round(cursor, 4),
                    "end": round(cursor, 4),
                    "confidence": None,
                }
            )
            continue

        matched_pos: int | None = None
        for offset in range(0, min(3, n_kana - pos + 1)):
            if _match_at(kana_chars, pos + offset, read_unit):
                matched_pos = pos + offset
                break

        if (
            matched_pos is None
            and pos < n_kana
            and _is_kana_char(kana_chars[pos][0])
            and re.fullmatch("[A-Za-z][A-Za-z']*", surface_unit)
        ):
            # Mixed Japanese lines use English display kana, not the Latin spelling.
            from allegro_lyric_sync.text.align_target import derive_en_display_units

            kana = _norm_kana_only("".join(derive_en_display_units(surface_unit).owners["kana"]))
            if kana and _match_at(kana_chars, pos, kana):
                matched_pos, read_unit = pos, kana

        if matched_pos is None:
            # Handle minor reading differences where a trailing/middle vowel differs in length
            if pos < n_kana and len(read_unit) >= 2 and _kana_char_matches(kana_chars[pos][0], read_unit[0]):
                matched_pos = pos
                consume = min(len(read_unit), n_kana - pos)
            else:
                return None
        else:
            consume = len(read_unit)

        span_start = max(cursor, kana_chars[matched_pos][1])
        span_end = max(span_start, kana_chars[matched_pos + consume - 1][2])
        span_start = max(line_start, min(line_end, span_start))
        span_end = max(span_start, min(line_end, span_end))

        out_words.append(
            {
                "word": surface_unit,
                "start": round(span_start, 4),
                "end": round(span_end, 4),
                "confidence": None,
            }
        )
        pos = matched_pos + consume
        cursor = span_end

    # Ensure last pronounced word reaches trailing unconsumed kana if any tiny suffix remains
    if pos < n_kana:
        for w in reversed(out_words):
            if _has_pronounceable(w["word"]):
                w["end"] = round(max(w["end"], min(line_end, kana_chars[-1][2])), 4)
                break

    # Final strict monotonicity pass (so zero-duration punctuation sits cleanly between neighbors)
    prev_end = line_start
    for w in out_words:
        s = max(prev_end, min(line_end, float(w["start"])))
        e = max(s, min(line_end, float(w["end"])))
        w["start"] = round(s, 4)
        w["end"] = round(e, 4)
        prev_end = e

    return out_words


def project_segments_words(
    segments: list[dict[str, Any]],
    *,
    language: str = "ja",
) -> int:
    """Upgrade ``seg["words"]`` in-place from ``seg["pron_segs"]["kana"]``."""
    if not segments or not (language or "").strip().lower().startswith("ja"):
        return 0

    upgraded = 0
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        if seg.get("rescued_by") == "qwen3-forced-aligner":
            continue
        pron_segs = seg.get("pron_segs")
        if not isinstance(pron_segs, dict):
            continue
        kana_segs = pron_segs.get("kana")
        if not isinstance(kana_segs, list) or not kana_segs:
            continue

        text = str(seg.get("text") or "")
        start = float(seg.get("start", 0.0))
        end = float(seg.get("end", 0.0))
        projected = project_kana_segs_to_words(text, kana_segs, start, end)
        if projected is not None:
            seg["words"] = projected
            upgraded += 1

    return upgraded
