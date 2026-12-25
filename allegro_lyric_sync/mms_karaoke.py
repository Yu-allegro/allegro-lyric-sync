"""Local Japanese karaoke onset refinement. No weight downloads."""

import copy
import json
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def bounded(logits, tokens, anchors, radius):
    # CTC Viterbi. Only entry into the first letter is time-constrained.
    ids = sum(tokens, [])
    labels = np.full(2 * len(ids) + 1, 29)
    labels[1::2] = ids
    first = 2 * np.cumsum([0] + list(map(len, tokens[:-1]))) + 1
    skip = np.zeros(len(labels), bool)
    skip[2:] = (labels[2:] != 29) & (labels[2:] != labels[:-2])
    frames = logits[0].numpy()
    back = np.empty((len(frames), len(labels)), np.int8)
    dp = np.full(len(labels), -np.inf)
    dp[0] = 0
    for t, frame in enumerate(frames):
        one = np.roll(dp, 1)
        one[0] = -np.inf
        two = np.where(skip, np.roll(dp, 2), -np.inf)
        forbidden = first[np.abs(t * 20 - anchors) > radius]
        one[forbidden] = two[forbidden] = -np.inf
        best = np.maximum(one, two)
        back[t] = np.where(best > dp, 1 + (two > one).astype(np.int8), 0)
        dp = np.maximum(dp, best) + frame[labels]
    state = len(dp) - 1 - int(dp[-2] > dp[-1])
    if not np.isfinite(dp[state]):
        raise ValueError("No feasible constrained CTC path")
    enter = np.full(len(dp), -1)
    for t in reversed(range(len(frames))):
        enter[state] = t
        state -= int(back[t, state])
    if state != 0 or (enter[first] < 0).any():
        raise ValueError("Incomplete CTC path")
    return enter[first] * 20


def score(x, ids, t):
    # Start within 120 ms, then match up to 12 initial letters over two seconds.
    ids = ids[:12]
    labels = np.full(2 * len(ids) + 1, 29)
    labels[1::2] = ids
    skip = np.zeros(len(labels), bool)
    skip[2:] = (labels[2:] != 29) & (labels[2:] != labels[:-2])
    d = np.full(len(labels), -np.inf)
    best = -np.inf
    for j in range(max(0, round(t / 20) - 6), min(len(x), round(t / 20) + 100)):
        d[0] = 0 if j * 20 <= t + 120 else -np.inf
        move = np.maximum(np.r_[-np.inf, d[:-1]], np.where(skip, np.roll(d, 2), -np.inf))
        frame = np.maximum(x[j, labels] - x[j].max(), -10)
        d = np.maximum(d, move) + frame
        best = max(best, d[-2])
    return best / len(ids)


def select_starts(x, tokens, starts, anchors, constrained):
    lengths = np.array(list(map(len, tokens)))
    speed_limit = (
        1.5 * np.percentile(lengths[:-1] * 1000 / np.maximum(np.diff(starts), 1), 95)
        if len(starts) > 1
        else np.inf
    )
    selected = []
    for i, (m, a, r, t) in enumerate(zip(starts, anchors, constrained, tokens, strict=True)):
        end = starts[i + 1] if i + 1 < len(starts) else len(x) * 20
        prev = selected[-1] if i else -1
        acoustic = combined = m
        reason = "agree"
        scores = [None] * 3
        if abs(m - a) > 800:
            scores = [score(x, t, v) for v in (m, a, r)]
            # Require clear evidence over MMS. Prefer forced alignment over a near-tie.
            best = 1 if scores[1] > scores[2] + 0.5 else 2
            proposal = [m, a, r][best]
            if scores[best] > scores[0] + 1 and prev < proposal < end:
                acoustic = proposal
            combined = acoustic
            reason = "match" if combined != m else "keep"
            if (
                end > combined
                and end > a
                and len(t) * 1000 / (end - combined) > speed_limit
                and prev < a < combined
                and len(t) * 1000 / (end - a) <= speed_limit
            ):
                combined = a
                reason = "compressed"
        guarded = combined
        if reason == "match" and scores[2] <= scores[0] + 1:
            guarded = m
            reason = "unsupported"
        selected.append(int(guarded))
    return selected


def _tracks(seg):
    return [seg.get("words"), seg.get("pron_segments"), *(seg.get("pron_segs") or {}).values()]


def reading_onsets(segments, starts, anchors, frames, vocab):
    """Accept an alternate initial reading only with a unique CTC match near OWSM."""
    from allegro_lyric_sync.text.ja_reading import tokenize_reading, tokenize_reading_nbest
    from allegro_lyric_sync.text.kana_romaji import kana_to_romaji

    labels = frames.argmax(axis=1)
    first = np.flatnonzero(np.r_[True, labels[1:] != labels[:-1]] & (labels != 29))
    times = first * 20
    alphabet = {v: k for k, v in vocab.items()}
    decoded = "".join(
        alphabet.get(labels[i], "?") if labels[i] in range(1, 27) else "|" for i in first
    )
    result = starts.copy()
    for i, (seg, start, anchor) in enumerate(zip(segments, starts, anchors, strict=True)):
        if not 350 <= start - anchor <= 2500:
            continue
        floor = -1
        if i:
            prev = segments[i - 1]
            tail = max((w["end"] for track in _tracks(prev) for w in track or []), default=0)
            floor = max(result[i - 1], 1000 * max(prev["end"], tail))
        # Parenthesized backing vocals can be masked by a sustained lead.
        text = seg["text"].strip()
        if (
            text.startswith(("(", "（"))
            and text.endswith((")", "）"))
            and start - anchor > 800
            and abs(seg["start"] * 1000 - anchor) <= 100
            and floor < anchor
            and any(decoded[j].isalpha() for j in np.flatnonzero(abs(times - anchor) <= 160))
        ):
            result[i] = int(anchor)
            continue
        match = re.match(r"[一-鿿]{1,4}(?![一-鿿])", seg["text"])
        if not match:
            continue
        surface = match.group()
        readings = {
            kana_to_romaji(nodes[0].reading)
            for nodes in [tokenize_reading(surface), *tokenize_reading_nbest(surface)]
            if len(nodes) == 1 and nodes[0].reading
        }
        romaji = re.sub("[^a-z]", "", seg["pron"]["romaji"].lower())
        original = next(
            (r for r in sorted(readings, key=len, reverse=True) if romaji.startswith(r)), ""
        )
        if not original or len(romaji) < len(original) + 2:
            continue
        suffix = romaji[len(original) :][:2]
        candidates = set()
        for j in np.flatnonzero(abs(times - anchor) <= 400):
            if not floor < times[j] < start:
                continue
            for alt in readings - {original}:
                if (
                    alt.isascii()
                    and len(alt) >= 4
                    and decoded[j : j + len(alt) + 3].replace("|", "").startswith(alt + suffix)
                ):
                    candidates.add(int(times[j]))
        if len(candidates) == 1:
            result[i] = candidates.pop()
    return result


def project_damaged_line(seg, spans):
    """Use acoustic mora boundaries only for damaged lines with matching readings."""
    from allegro_lyric_sync.text.kana_hangul import _to_hiragana
    from allegro_lyric_sync.text.kana_romaji import _split_moras, moras_to_romaji
    from allegro_lyric_sync.word_projection import project_kana_segs_to_words

    left, right = seg["start"], seg["end"]
    moras = _split_moras(_to_hiragana(seg["pron"].get("kana", "")))
    letters = moras_to_romaji(moras)
    if alignment_letters("".join(letters)) != alignment_letters(seg["pron"]["romaji"]):
        return
    kana = []
    offset = 0
    for mora, roman in zip(moras, letters, strict=True):
        size = len(alignment_letters(roman))
        if not size:
            continue
        if offset >= len(spans):
            return
        start = spans[offset].start * 0.02
        if not kana:
            if abs(start - left) > 0.2:
                return
            start = left
        elif start <= kana[-1]["start"] or start >= right:
            return
        else:
            kana[-1]["end"] = start
        kana.append({"text": mora, "start": start, "end": right, "resolved": True})
        offset += size
    if offset != len(spans):
        return
    projected = project_kana_segs_to_words(seg["text"], kana, left, right)
    if projected:
        seg["words"] = projected


def repair_words(words, left, right, key="word"):
    """Interpolate collapsed runs between their nearest usable neighbours."""
    if not words:
        return
    sung = [w for w in words if re.search(r"\w", w.get(key, ""))]
    i = 0
    while i < len(sung):
        if sung[i]["end"] - sung[i]["start"] >= 0.01:
            i += 1
            continue
        j = i + 1
        while j < len(sung) and sung[j]["end"] - sung[j]["start"] < 0.01:
            j += 1
        lo = sung[i - 1]["end"] if i else left
        hi = sung[j]["start"] if j < len(sung) else right
        if hi - lo < 0.02 * (j - i):
            if j < len(sung):
                hi = sung[j]["start"] = (hi + sung[j]["end"]) / 2
            if i:
                lo = sung[i - 1]["end"] = (lo + sung[i - 1]["start"]) / 2
        if hi > lo:
            step = (hi - lo) / (j - i)
            for n, w in enumerate(sung[i:j]):
                w["start"], w["end"] = lo + step * n, min(hi, lo + step * (n + 1))
        i = j
    # A cluster of collapsed words may have no room even after borrowing.
    # In that case mark the whole line for review and interpolate by text length.
    interpolated = any(w["end"] - w["start"] < 0.01 for w in sung)
    if interpolated:
        units = sum(len(w[key]) for w in sung)
        pos = 0
        for w in sung:
            w["start"] = left + (right - left) * pos / units
            pos += len(w[key])
            w["end"] = min(right, left + (right - left) * pos / units)
    # Keep punctuation in the gap even when borrowing moved either neighbour.
    i = 0
    cursor = left
    for w in words:
        if i < len(sung) and w is sung[i]:
            i += 1
        else:
            limit = sung[i]["start"] if i < len(sung) else right
            w["start"] = max(cursor, min(limit, w["start"]))
            w["end"] = max(w["start"], min(limit, w["end"]))
        cursor = w["end"]
    return interpolated


def alignment_letters(romaji):
    if re.search("[가-힣]", romaji):
        from allegro_lyric_sync.text.ko_reading import hangul_to_romaja

        romaji = hangul_to_romaja(romaji)
    return re.findall("[a-z]", romaji.lower())


def retime(segments, starts, duration, line_spans=None):
    """Rescale all child tracks together, committing only a complete timeline."""
    if len(segments) != len(starts) or not starts or starts[0] < 0:
        raise ValueError("Invalid MMS line count or start")
    result = copy.deepcopy(segments)
    for i, seg in enumerate(result):
        # A missing span list marks an unaligned line with fixed Heavy timings.
        if line_spans is not None and line_spans[i] is None:
            continue
        left = starts[i] / 1000
        limit = starts[i + 1] / 1000 if i + 1 < len(starts) else duration
        a, b = seg["start"], seg["end"]
        if not (b > a and left < limit <= duration):
            raise ValueError("Non-monotonic timeline")
        right = min(limit, b if b > left + 0.1 else left + (b - a))
        if line_spans is not None:
            # A previously misplaced Heavy line can have a near-zero duration.
            last = line_spans[i][-1].end * 0.02
            if left < last <= limit:
                right = min(limit, max(right, last + 0.08))
        seg["start"], seg["end"] = left, right
        tracks = _tracks(seg)
        seen = set()
        for track in tracks:
            if not track:
                continue
            lo = min(a, min(item["start"] for item in track))
            hi = max(b, max(item["end"] for item in track))
            for item in track:
                if id(item) in seen:
                    continue
                seen.add(id(item))
                for field in ("start", "end"):
                    fraction = (item[field] - lo) / (hi - lo)
                    item[field] = max(left, min(right, left + fraction * (right - left)))
                if item["end"] < item["start"]:
                    raise ValueError("Collapsed child timing")
        if line_spans is not None and (
            abs(a - left) > 0.8
            or right - left > 2 * (b - a)
            or any(
                w["end"] - w["start"] < 0.01 and re.search(r"\w", w["word"])
                for w in seg.get("words") or []
            )
        ):
            project_damaged_line(seg, line_spans[i])
        interpolated = repair_words(seg.get("words"), left, right)
        for track in tracks[1:]:
            interpolated = repair_words(track, left, right, "text") or interpolated
        if interpolated:
            seg["confidence"] = 0.0
            seg["mms_interpolated"] = True
    return result


def _limit_feature_memory(model, check):
    """Tile only the local convolutions. Attention still sees the whole song."""
    import torch

    config = model.config
    # Group normalization would depend on the entire time axis.
    if config.feat_extract_norm != "layer":
        return
    width = stride = 1
    for kernel, step in zip(config.conv_kernel, config.conv_stride, strict=True):
        width += (kernel - 1) * stride
        stride *= step
    block = 1000  # 20 seconds at the MMS feature rate of 50 Hz
    encoder = model.wav2vec2.feature_extractor

    class BlockEncoder(torch.nn.Module):
        def forward(self, samples):
            frames = (samples.shape[-1] - width) // stride + 1
            if frames <= block:
                return encoder(samples)
            pieces = []
            for start in range(0, frames, block):
                check()
                # Include the full receptive field of the last frame in each block.
                end = (min(start + block, frames) - 1) * stride + width
                pieces.append(encoder(samples[..., start * stride:end].contiguous()))
            return torch.cat(pieces, dim=-1)

    model.wav2vec2.feature_extractor = BlockEncoder().eval()


def _infer(vocals, directory, ffmpeg, check):
    import torch
    from transformers import Wav2Vec2ForCTC

    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "voc.wav"
        vocals.to_file(wav)
        raw = subprocess.check_output(
            [
                ffmpeg,
                "-loglevel",
                "error",
                "-i",
                str(wav),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "f32le",
                "-",
            ],
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    audio = np.frombuffer(raw, np.float32)
    check()
    model = x = None
    try:
        model = (
            Wav2Vec2ForCTC.from_pretrained(directory, local_files_only=True, use_safetensors=True)
            .eval()
            .cuda()
        )
        _limit_feature_memory(model, check)
        with torch.inference_mode():
            x = torch.tensor((audio - audio.mean()) / np.sqrt(audio.var() + 1e-7), device="cuda")
            logits = model(x[None]).logits.log_softmax(-1).cpu()
    finally:
        del model, x
        if torch.cuda.is_initialized():
            torch.cuda.empty_cache()
    check()
    return logits, len(audio) / 16000


def refine(segments, vocals, anchors, directory, ffmpeg, check):
    import torch
    import torchaudio.functional as af

    vocab = json.loads((directory / "vocab.json").read_text("utf8"))
    indices, tokens, targets = [], [], []
    for i, (seg, anchor) in enumerate(zip(segments, anchors, strict=True)):
        letters = alignment_letters((seg.get("pron") or {}).get("romaji") or "")
        if letters:
            indices.append(i)
            tokens.append([vocab[c] for c in letters])
            targets.append(anchor)
    if not tokens or vocab["[PAD]"] != 29:
        raise ValueError("Missing romaji or incompatible vocabulary")
    logits, duration = _infer(vocals, directory, ffmpeg, check)
    ids = sum(tokens, [])
    path, scores = af.forced_align(logits, torch.tensor([ids], dtype=torch.int32), blank=29)
    spans = af.merge_tokens(path[0], scores[0], blank=29)
    if [s.token for s in spans] != ids:
        raise ValueError("Incomplete MMS alignment")
    starts = [spans[i].start * 20 for i in np.cumsum([0] + list(map(len, tokens[:-1])))]
    constrained = bounded(logits, tokens, np.asarray(targets), 800)
    check()
    chosen = select_starts(logits[0].numpy(), tokens, starts, targets, constrained)
    chosen = reading_onsets([segments[i] for i in indices], chosen, targets, logits[0].numpy(), vocab)
    timeline = [s["start"] * 1000 for s in segments]
    line_spans = [None] * len(segments)
    aligned = set(indices)
    offset = 0
    for i, start, row in zip(indices, chosen, tokens, strict=True):
        row_spans = spans[offset : offset + len(row)]
        offset += len(row)
        if i and line_spans[i - 1] is None:
            start = max(start, segments[i - 1]["end"] * 1000)
        if start >= duration * 1000 or (
            i + 1 < len(segments) and i + 1 not in aligned and start >= timeline[i + 1]
        ):
            continue
        timeline[i] = start
        line_spans[i] = row_spans
    return retime(segments, timeline, duration, line_spans)
