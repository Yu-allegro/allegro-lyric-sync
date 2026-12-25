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
    monkeypatch.setenv("ALLEGRO_MMS_MODEL_DIR", str(tmp_path / "missing"))
    assert pipeline._mms_directory() is None
    monkeypatch.delenv("ALLEGRO_MMS_MODEL_DIR")
    desktop = tmp_path / "desktop"
    monkeypatch.setenv("ALLEGRO_SYNC_ENV", str(desktop / "settings.env"))
    local = desktop / ".models" / folder.name
    local.mkdir(parents=True)
    for asset in folder.iterdir():
        (local / asset.name).touch()
    assert pipeline._mms_directory() == local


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
    prev = dict(seg, start=0, end=1.5)
    assert reading_onsets([prev, seg], [0, 2000], [0, 1100], frames, vocab) == [0, 2000]
    prev["end"] = 0.9
    assert reading_onsets([prev, seg], [0, 2000], [0, 1100], frames, vocab) == [0, 1000]
    prev["pron_segs"] = {"kana": [{"start": 0, "end": 1.1}]}
    assert reading_onsets([prev, seg], [0, 2000], [0, 1100], frames, vocab) == [0, 2000]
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
    orig[0]["pron"]["kana"] = "そらえ"
    spans = [SimpleNamespace(start=t, end=t + 1) for t in (50, 55, 60, 65, 95)]
    projected = retime(orig, [1000], 3, [spans])[0]
    assert projected["words"][1]["start"] == pytest.approx(1.9)
    assert not projected.get("mms_interpolated")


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
    prev = {"start": 0, "end": 1.4}
    starts = reading_onsets([prev, seg], [0, 2000], [0, 1000], frames, {"i": 9})
    assert starts == [0, 2000]
    assert retime([prev, dict(seg, end=2.6)], starts, 3)[0]["end"] == 1.4
    seg["start"] = 1.5
    assert reading_onsets([seg], [2000], [1000], frames, {"i": 9}) == [2000]


@pytest.mark.parametrize("frame, expected", [
    (10, [0.2, 1, 2, 3, 4.2]),
    (55, [0, 1, 2, 3, 4.2]),
    (None, [0, 1, 2, 3, 4]),
])
def test_auto_mms_mixed_lines(monkeypatch, tmp_path, frame, expected):
    from types import SimpleNamespace

    import torch

    from allegro_lyric_sync import mms_karaoke, pipeline

    for name in ("config.json", "model.safetensors"):
        (tmp_path / name).touch()
    (tmp_path / "vocab.json").write_text('{"[PAD]":29,"a":1,"i":9}')
    monkeypatch.setenv("ALLEGRO_MMS_MODEL_DIR", str(tmp_path))
    settings = SimpleNamespace(alignment=SimpleNamespace(language="ja"), audio=object())
    runner = pipeline.LyricSyncPipeline(settings)
    rows = [
        SimpleNamespace(text=text, start_time=i, end_time=i + 0.7, confidence=1, word_segments=[])
        for i, text in enumerate(["あ", "♪", "1234", "ー", "い"])
    ]
    separator = SimpleNamespace(separate=lambda *a, **k: SimpleNamespace(vocals=object()))
    monkeypatch.setattr("allegro_lyric_sync.audio.separator.get_shared_separator", lambda _: separator)
    monkeypatch.setattr("allegro_lyric_sync.memory.release_models", lambda: None)
    monkeypatch.setattr("allegro_lyric_sync.alignment.factory.EngineFactory.get_engine",
                        lambda *a: pytest.fail("unexpected preview"))
    monkeypatch.setattr(pipeline, "_ffmpeg_executable", lambda: "ffmpeg")
    monkeypatch.setattr(runner, "_run_deep_stage", lambda *a, **k: dict(
        results=rows, pron_data={}, engine=object(), mms_anchors=[400, 1000, 2000, 3000, 4000]
    ))

    calls = []

    def infer(*args):
        calls.append(True)
        if frame is None:
            raise RuntimeError("model unavailable")
        logits = torch.full((1, 250, 30), -10.0)
        logits[:, :, 29] = 0
        logits[0, frame, 1] = logits[0, 210, 9] = 10
        return logits, 5

    monkeypatch.setattr(mms_karaoke, "_infer", infer)
    outcome = runner.sync_audio(object(), rows, with_melody=False, qwen_rescue=False)
    assert calls == [True]
    assert outcome.routing["route"] == "heavy"
    assert outcome.routing["mms_karaoke"] == ("fallback" if frame is None else "applied")
    assert [s["start"] for s in outcome.segments] == expected
    assert [s["end"] for s in outcome.segments] == [r.end_time for r in rows]


@pytest.mark.parametrize("text", ["Party", "Partyへ"])
def test_party_acoustic_projection(text):
    from types import SimpleNamespace

    from allegro_lyric_sync.text.align_target import derive_ja_display_units

    units = derive_ja_display_units(text)
    pron = {key: "".join(parts) for key, parts in units.owners.items()}
    seg = dict(text=text, start=0, end=0.2, pron=pron,
               words=[dict(word=text, start=0, end=0, confidence=0.1)])
    spans = [SimpleNamespace(start=50 + i * 5, end=52 + i * 5)
             for i in range(len(pron["romaji"]))]
    result = retime([seg], [1000], 3, [spans])[0]
    words = result["words"]
    assert words[0]["word"] == "Party"
    assert words[0]["confidence"] is None
    assert words[0]["start"] == 1
    assert not result.get("mms_interpolated")
    if text == "Partyへ":
        assert words[1]["word"] == "へ"
        assert words[0]["end"] == words[1]["start"] == 1.8
    else:
        assert words[0]["end"] == pytest.approx(result["end"])
    pron["romaji"] = "wrong"
    assert retime([seg], [1000], 3, [spans])[0]["words"] == [
        dict(word=text, start=1, end=result["end"], confidence=0.1)
    ]


@pytest.mark.parametrize("fallback", [False, True])
def test_repair_punctuation_between_words(fallback):
    from allegro_lyric_sync.mms_karaoke import repair_words

    words = [dict(word=c, start=a, end=b) for c, a, b in zip(
        "空へ、行", [1, 1.2, 1.2, 1.3], [1.2, 1.2, 1.2, 1.6], strict=True
    )]
    if fallback:
        for w in words:
            w["start"] = w["end"] = 1
    right = 1.02 if fallback else 1.6
    assert repair_words(words, 1, right) is fallback
    assert words[1]["end"] == words[2]["start"] == words[2]["end"] == words[3]["start"]
    assert all(1 <= w["start"] <= w["end"] <= right for w in words)


def test_punctuation_before_collapsed_pronunciation():
    from allegro_lyric_sync.mms_karaoke import repair_words

    track = [
        dict(text="、", start=0.4, end=0.4),
        dict(text="ka", start=0.4, end=0.4),
        dict(text="na", start=0.6, end=1),
    ]
    assert not repair_words(track, 0, 1, "text")
    assert track[0]["start"] == track[0]["end"] == track[1]["start"] == 0
    assert track[1]["end"] == track[2]["start"] == 0.6


def test_party_rejects_unrelated_kana():
    from allegro_lyric_sync.word_projection import project_kana_segs_to_words

    assert project_kana_segs_to_words("Party", [dict(text="パンダ", start=0, end=1)], 0, 1) is None


@pytest.mark.parametrize("depth, expected", [(None, "fast"), ("heavy", "heavy")])
def test_mms_opt_out_from_file(monkeypatch, tmp_path, depth, expected):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from allegro_lyric_sync import pipeline

    media = tmp_path / "song.wav"
    media.touch()
    settings = SimpleNamespace(audio=SimpleNamespace(temp_dir=tmp_path),
                               alignment=SimpleNamespace(language="ja"))
    runner = pipeline.LyricSyncPipeline(settings)
    monkeypatch.setattr(pipeline, "_mms_directory", lambda: tmp_path)
    monkeypatch.setattr(pipeline, "_ensure_readable_audio", lambda *a: (media, None))
    monkeypatch.setattr("allegro_lyric_sync.audio.loader.AudioLoader.load", lambda *a: object())
    monkeypatch.setattr("allegro_lyric_sync.memory.release_models", lambda: None)
    preview = Mock()
    preview.align.return_value = [SimpleNamespace(confidence=0.99)]
    monkeypatch.setattr("allegro_lyric_sync.alignment.factory.EngineFactory.get_engine",
                        lambda *a: preview)
    monkeypatch.setattr("allegro_lyric_sync.audio.separator.get_shared_separator", Mock())
    deep = Mock(return_value=dict(results=[], pron_data={}, engine=object(), mms_anchors=[0]))
    monkeypatch.setattr(runner, "_run_deep_stage", deep)
    finish = Mock()
    monkeypatch.setattr(runner, "_finish", finish)
    runner.sync_file(media, ["あ"], min_depth=depth, mms_enabled=False)
    assert finish.call_args.args[2] == expected
    assert finish.call_args.kwargs.get("mms_anchors") is None
    if depth == "heavy":
        assert deep.call_args.kwargs["use_mms"] is False
        preview.align.assert_not_called()
    else:
        deep.assert_not_called()
        preview.align.assert_called_once()


def test_select_starts_respects_previous_selection(monkeypatch):
    monkeypatch.setattr("allegro_lyric_sync.mms_karaoke.score",
                        lambda x, t, v: 5 if v in (1200, 1000) else 0)
    x = np.zeros((200, 1))
    assert select_starts(x, [[1], [2]], [0, 2000], [1200, 1000], [1200, 1000]) == [1200, 2000]
    with np.errstate(divide="raise"):
        select_starts(x, [[1], [2]], [0, 0], [900, 0], [900, 0])
