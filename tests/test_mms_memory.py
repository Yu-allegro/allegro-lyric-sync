from types import SimpleNamespace

import pytest
import torch

from allegro_lyric_sync.mms_karaoke import _limit_feature_memory


def _model(norm="layer"):
    encoder = torch.nn.Sequential(
        torch.nn.Unflatten(1, (1, -1)),
        torch.nn.Conv1d(1, 2, 5, stride=2),
        torch.nn.Conv1d(2, 3, 3, stride=2),
    )
    return SimpleNamespace(
        config=SimpleNamespace(feat_extract_norm=norm, conv_kernel=[5, 3], conv_stride=[2, 2]),
        wav2vec2=SimpleNamespace(feature_extractor=encoder),
    )


@pytest.mark.parametrize("frames", [999, 1000, 1001, 2000, 2017])
def test_feature_blocks_preserve_every_frame(frames):
    model = _model()
    encoder = model.wav2vec2.feature_extractor
    samples = torch.randn(1, (frames - 1) * 4 + 9 + 3)
    expected = encoder(samples)
    sizes = []
    encoder.register_forward_hook(lambda _, args, out: sizes.append(out.shape[-1]))
    _limit_feature_memory(model, lambda: None)
    actual = model.wav2vec2.feature_extractor(samples)
    torch.testing.assert_close(actual, expected)
    assert max(sizes) <= 1000
    assert sum(sizes) == frames


def test_feature_blocks_allow_cancellation():
    model = _model()

    def cancel():
        raise InterruptedError

    _limit_feature_memory(model, cancel)
    with pytest.raises(InterruptedError):
        model.wav2vec2.feature_extractor(torch.zeros(1, 5000))


def test_time_dependent_normalization_keeps_original_encoder():
    model = _model("group")
    encoder = model.wav2vec2.feature_extractor
    _limit_feature_memory(model, lambda: None)
    assert model.wav2vec2.feature_extractor is encoder
