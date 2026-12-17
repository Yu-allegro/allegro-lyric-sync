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
