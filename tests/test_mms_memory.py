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


def test_infer_releases_cuda_on_error(monkeypatch, tmp_path):
    import sys
    from unittest.mock import Mock

    from allegro_lyric_sync import mms_karaoke as mms

    model = Mock(side_effect=torch.cuda.OutOfMemoryError("oom"))
    loader = Mock()
    loader.from_pretrained.return_value.eval.return_value.cuda.return_value = model
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(Wav2Vec2ForCTC=loader))
    monkeypatch.setattr(mms.subprocess, "check_output", lambda *a, **kw: bytes(16))
    monkeypatch.setattr(mms, "_limit_feature_memory", lambda *_: None)
    monkeypatch.setattr(torch, "tensor", lambda x, device: x)
    monkeypatch.setattr(torch.cuda, "is_initialized", lambda: True)
    cleanup = Mock()
    monkeypatch.setattr(torch.cuda, "empty_cache", cleanup)
    with pytest.raises(torch.cuda.OutOfMemoryError):
        mms._infer(Mock(), tmp_path, "ffmpeg", lambda: None)
    cleanup.assert_called_once_with()
