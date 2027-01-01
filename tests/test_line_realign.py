import json
import subprocess
import sys
import wave
from copy import deepcopy

import numpy as np
import pytest

from allegro_lyric_sync import line_realign as lr

AUDIO = (np.zeros(4000, dtype=np.float32), 1000)


@pytest.fixture
def segment():
    spans = [{"text": "あ", "start": 1, "end": 1.5}, {"text": "い", "start": 1.5, "end": 2}]
    return {
        "text": "Ａい",
        "start": 1,
        "end": 2,
        "confidence": 0.2,
        "words": [{"word": "Ａ", "start": 1, "end": 1.5}, {"word": "い", "start": 1.5, "end": 2}],
        "pron": {"kana": "あい"},
        "pron_segments": spans,
        "pron_segs": {"kana": deepcopy(spans), "romaji": [{"text": "a", "start": 1, "end": 1.25}]},
    }


def test_preview_piecewise_and_neighbors(segment):
    original = deepcopy(segment)

    def align(samples, rate, text, language):
        assert (len(samples), rate, text, language) == (1200, 1000, "Ａい", "Japanese")
        return [("a", -1, 0.3), ("い", 0.4, 8)]

    result = lr.realign_single_segment(
        segment, AUDIO, floor_sec=0.9, ceil_sec=2.1, aligner_fn=align
    )
    assert result["status"] == "ok" and result["pronPreserved"]
    assert (result["windowStart"], result["windowEnd"], result["wordCount"]) == (0.9, 2.1, 2)
    candidate = result["candidate"]
    assert candidate["start"] == candidate["words"][0]["start"] == 0.9
    assert candidate["end"] == candidate["words"][-1]["end"] == 2.1
    assert candidate["rescued_by"] == "qwen3-forced-aligner"
    assert candidate["confidence"] == 0.2
    assert candidate["pron"] == segment["pron"] and candidate["pron"] is not segment["pron"]
    for track in (candidate["pron_segments"], candidate["pron_segs"]["kana"]):
        assert [(s["start"], s["end"]) for s in track] == [(0.9, 1.2), (1.3, 2.1)]
    assert candidate["pron_segs"]["romaji"][0]["end"] == 1.05
    assert segment == original


def test_affine_preserves_tracks_and_clamps(segment):
    segment["pron_segments"][0]["start"] = -1
    segment["pron_segments"][1]["end"] = 5
    fields, preserved = lr.remap_pronunciation_tracks(segment, 2, 4, [{"word": "Ａい"}])
    assert preserved
    for track in (fields["pron_segments"], fields["pron_segs"]["kana"]):
        assert [(s["start"], s["end"]) for s in track] == [(2, 3), (3, 4)]
    assert fields["pron_segs"]["romaji"][0]["end"] == 2.5
    assert lr.remap_pronunciation_tracks({"pron": {"kana": "あ"}}, 1, 2, []) == ({}, False)


@pytest.mark.parametrize("degenerate", [True, False])
def test_unsafe_reading_rejects_entire_candidate(segment, degenerate):
    if degenerate:
        segment["end"] = segment["start"]
    else:
        segment["pron_segs"]["romaji"][0]["end"] = float("inf")
    with pytest.raises(lr.PronunciationPreservationError):
        lr.remap_pronunciation_tracks(segment, 1, 2, [])
    result = lr.realign_single_segment(segment, AUDIO, aligner_fn=lambda *_: [("aい", 0, 0.5)])
    assert result["status"] == "failed" and "读音时间轨" in result["message"]
    assert "candidate" not in result


@pytest.mark.parametrize("items", [[], [("x", 0, 1)], [("aい", 9, 10)], [("aい", 0, np.nan)]])
def test_invalid_mapping(segment, items):
    original = deepcopy(segment)
    result = lr.realign_single_segment(segment, AUDIO, aligner_fn=lambda *_: items)
    assert result["status"] == "failed" and "candidate" not in result
    assert segment == original


def test_short_windows():
    seg = {"text": "光", "start": 0, "end": 0.01}
    result = lr.realign_single_segment(seg, AUDIO, ceil_sec=0.1)
    assert result["status"] == "failed"
    result = lr.realign_single_segment(seg, AUDIO, pad_sec=0, aligner_fn=lambda *_: [("光", 0, 1)])
    assert result["windowEnd"] == 0.4 and not result["pronPreserved"]


def test_unavailable(segment, monkeypatch):
    monkeypatch.setattr(lr, "is_qwen_rescue_available", lambda: False)
    assert lr.realign_single_segment(segment, AUDIO)["status"] == "unavailable"


def test_partial_stereo_wav_and_cli(tmp_path, monkeypatch, segment):
    path = tmp_path / "试听.wav"
    frames = np.zeros((4000, 2), dtype="<i2")
    frames[1000:1500] = [-32768, 0]
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, 1000, 0, "NONE", ""))
        stream.writeframes(frames.tobytes())
    read = wave.Wave_read.readframes
    calls = []

    def observe(stream, count):
        calls.append((stream.tell(), count))
        return read(stream, count)

    monkeypatch.setattr(wave.Wave_read, "readframes", observe)
    samples, rate, duration = lr.load_pcm16_wav_window(path, 1, 1.5)
    assert calls == [(1000, 500)]
    assert (rate, duration, samples.dtype) == (1000, 4, np.float32)
    np.testing.assert_array_equal(samples, np.full(500, -0.5))
    request = {"segment": segment, "audioPath": str(path), "audioSource": "mix", "ceilSec": 0.1}
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "allegro_lyric_sync.line_realign"],
        input=json.dumps(request, ensure_ascii=False),
        encoding="utf8",
        capture_output=True,
        check=True,
    )
    assert proc.stdout.startswith("@@REALIGN@@")
    result = json.loads(proc.stdout.removeprefix("@@REALIGN@@"))
    assert result["status"] == "failed" and result["audioSource"] == "mix"
