import numpy as np
import pytest

from allegro_lyric_sync.mms_karaoke import retime, select_starts


def test_retime_preserves_original_and_bounds_all_tracks():
    span = {"start": 0.8, "end": 2.1}
    original = [
        {
            "start": 1,
            "end": 2,
            "words": [span],
            "pron_segments": [span],
            "pron_segs": {"romaji": [span.copy()]},
        },
        {"start": 2, "end": 3},
    ]
    result = retime(original, [2200, 2600], 4)
    assert result[0]["end"] == result[1]["start"] == 2.6
    for track in (result[0]["words"], result[0]["pron_segments"], result[0]["pron_segs"]["romaji"]):
        assert 2.2 <= track[0]["start"] < track[0]["end"] <= 2.6
    assert original[0]["start"] == 1 and span["start"] == 0.8
    with pytest.raises(ValueError):
        retime(original, [2300, 2200], 4)


def test_keep_mms_when_anchor_points_to_silence():
    x = np.full((200, 32), -12.0)
    x[:, 29] = 0
    x[100:105, 1] = 1
    assert select_starts(x, [[1]], [2000], [0], [200]) == [2000]


def test_mms_local_discovery_and_route(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from allegro_lyric_sync import pipeline

    monkeypatch.setattr(pipeline, "__file__", str(tmp_path / "pkg" / "pipeline.py"))
    monkeypatch.delenv("ALLEGRO_MMS_MODEL_DIR", raising=False)
    monkeypatch.delenv("ALLEGRO_SYNC_ENV", raising=False)
    folder = tmp_path / ".models" / "mms-karaoke"
    folder.mkdir(parents=True)
    (folder / "config.json").touch()
    assert pipeline._mms_directory() is None
    (folder / "vocab.json").touch()
    (folder / "model.safetensors").touch()
    ja = [SimpleNamespace(text="空を見て")]
    assert pipeline._use_mms("ja", ja, None)
    assert pipeline._use_mms("ja", ja, "heavy")
    assert not pipeline._use_mms("ja", ja, "fast")
    assert not pipeline._use_mms("en", ja, None)
    assert not pipeline._use_mms("ja", [SimpleNamespace(text="Hello")], None)
    monkeypatch.setenv("ALLEGRO_MMS_MODEL_DIR", "off")
    assert not pipeline._use_mms("ja", ja, None)
    monkeypatch.setenv("ALLEGRO_MMS_MODEL_DIR", str(folder))
    assert pipeline._mms_directory() == folder


def test_hangul_lyrics_use_romanization():
    from allegro_lyric_sync.mms_karaoke import alignment_letters

    assert alignment_letters("(떡 떡 떡)") == list("tteok" * 3)


def test_alternate_reading_requires_acoustic_suffix(monkeypatch):
    from types import SimpleNamespace

    from allegro_lyric_sync.mms_karaoke import reading_onsets
    from allegro_lyric_sync.text import ja_reading

    monkeypatch.setattr(ja_reading, "tokenize_reading", lambda _: [SimpleNamespace(reading="へき")])
    monkeypatch.setattr(
        ja_reading, "tokenize_reading_nbest", lambda _: [[SimpleNamespace(reading="みどり")]]
    )
    vocab = {chr(97 + i): i + 1 for i in range(26)}
    frames = np.zeros((150, 32))
    frames[:, 29] = 1
    seg = {"text": "碧が", "pron": {"romaji": "hekiga"}}
    for i, letter in enumerate("midoriga"):
        frames[50 + i, vocab[letter]] = 2
    assert reading_onsets([seg], [2000], [1100], frames, vocab) == [1000]
    frames[57, :] = 0
    assert reading_onsets([seg], [2000], [1100], frames, vocab) == [2000]


def test_mms_repairs_collapsed_words_and_tail():
    from types import SimpleNamespace

    orig = [
        {
            "start": 0,
            "end": 0.2,
            "text": "空へ",
            "pron": {"romaji": "sorae"},
            "words": [
                {"word": "空", "start": 0, "end": 0.2},
                {"word": "へ", "start": 0.2, "end": 0.2},
            ],
        }
    ]
    result = retime(orig, [1000], 3, [[SimpleNamespace(end=110)]])[0]
    assert result["start"] == 1
    assert result["end"] == pytest.approx(2.28)
    assert all(1 <= w["start"] < w["end"] <= 2.28 + 1e-6 for w in result["words"])
    assert orig[0]["end"] == 0.2


def test_retime_repairs_romanized_highlights():
    track = [{"text": "ka", "start": 0, "end": 0}, {"text": "na", "start": 0, "end": 1}]
    original = [{"start": 0, "end": 1, "pron_segs": {"romaji": track}}]
    fixed = retime(original, [0], 1)[0]["pron_segs"]["romaji"]
    assert 0 < fixed[0]["end"] == fixed[1]["start"] < 1
    assert track[0]["end"] == 0


def test_backing_vocal_requires_nearby_speech_and_agreement():
    from allegro_lyric_sync.mms_karaoke import reading_onsets

    frames = np.zeros((160, 32))
    frames[:, 29] = 1
    seg = {"text": "(コーラス)", "start": 1.05}
    assert reading_onsets([seg], [2000], [1000], frames, {"i": 9}) == [2000]
    frames[55, 9] = 2
    assert reading_onsets([seg], [2000], [1000], frames, {"i": 9}) == [1000]
    seg["start"] = 1.5
    assert reading_onsets([seg], [2000], [1000], frames, {"i": 9}) == [2000]
