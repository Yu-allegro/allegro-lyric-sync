"""Opt-in local Japanese karaoke onset refinement. No weight downloads."""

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
        1.5 * np.percentile(lengths[:-1] * 1000 / np.diff(starts), 95)
        if len(starts) > 1
        else np.inf
    )
    selected = []
    for i, (m, a, r, t) in enumerate(zip(starts, anchors, constrained, tokens, strict=True)):
        end = starts[i + 1] if i + 1 < len(starts) else len(x) * 20
        prev = starts[i - 1] if i else -1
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
                len(t) * 1000 / (end - combined) > speed_limit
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


def retime(segments, starts, duration):
    """Rescale all child tracks together, committing only a complete timeline."""
    if len(segments) != len(starts) or not starts or starts[0] < 0:
        raise ValueError("Invalid MMS line count or start")
    result = copy.deepcopy(segments)
    for i, seg in enumerate(result):
        left = starts[i] / 1000
        limit = starts[i + 1] / 1000 if i + 1 < len(starts) else duration
        a, b = seg["start"], seg["end"]
        if not (b > a and left < limit <= duration):
            raise ValueError("Non-monotonic timeline")
        right = min(limit, b if b > left + 0.1 else left + (b - a))
        seg["start"], seg["end"] = left, right
        tracks = [
            seg.get("words"),
            seg.get("pron_segments"),
            *(seg.get("pron_segs") or {}).values(),
        ]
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
    return result


def refine(segments, vocals, anchors, directory, ffmpeg, check):
    import torch
    import torchaudio.functional as af
    from transformers import Wav2Vec2ForCTC

    vocab = json.loads((directory / "vocab.json").read_text("utf8"))
    tokens = [
        [vocab[c] for c in re.findall("[a-z]", s["pron"]["romaji"].lower())] for s in segments
    ]
    if not all(tokens) or vocab["[PAD]"] != 29:
        raise ValueError("Missing romaji or incompatible vocabulary")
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
    model = (
        Wav2Vec2ForCTC.from_pretrained(directory, local_files_only=True, use_safetensors=True)
        .eval()
        .cuda()
    )
    with torch.inference_mode():
        x = torch.tensor((audio - audio.mean()) / np.sqrt(audio.var() + 1e-7), device="cuda")
        logits = model(x[None]).logits.log_softmax(-1).cpu()
    del model, x
    check()
    ids = sum(tokens, [])
    path, scores = af.forced_align(logits, torch.tensor([ids], dtype=torch.int32), blank=29)
    spans = af.merge_tokens(path[0], scores[0], blank=29)
    if [s.token for s in spans] != ids:
        raise ValueError("Incomplete MMS alignment")
    starts = [spans[i].start * 20 for i in np.cumsum([0] + list(map(len, tokens[:-1])))]
    constrained = bounded(logits, tokens, np.asarray(anchors), 800)
    check()
    chosen = select_starts(logits[0].numpy(), tokens, starts, anchors, constrained)
    return retime(segments, chosen, len(audio) / 16000)
