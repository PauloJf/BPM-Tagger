"""A scan that needs both loudness and a waveform decodes the file once for them."""

import json

import numpy as np
import pytest
import soundfile as sf

from bpm_tagger.bpm import audio, loudness, waveform

pytestmark = pytest.mark.core


@pytest.fixture
def song(tmp_path):
    sr = 44100
    t = np.arange(sr * 6) / sr
    tone = 0.5 * np.sin(2 * np.pi * 220 * t) * np.linspace(0.1, 1, len(t))
    path = tmp_path / "song.wav"
    sf.write(str(path), np.stack([tone, tone * 0.5], axis=1), sr)
    return str(path)


def test_waveform_from_the_shared_audio_matches_its_own_decode(song, monkeypatch):
    own = json.loads(waveform.compute_waveform_peaks(song))
    shared = loudness.shared_decode(song)
    assert not shared.loaded
    lufs, source = loudness.analyze_loudness(song, audio=shared)
    assert source == "measured" and lufs == loudness.measure_loudness(song) and shared.loaded

    monkeypatch.setattr(audio, "load_audio", lambda *a, **k: pytest.fail("decoded again"))
    monkeypatch.setattr(waveform, "load_audio", lambda *a, **k: pytest.fail("decoded again"))
    got = json.loads(waveform.compute_waveform_peaks(song, audio=shared))
    assert got["duration"] == pytest.approx(own["duration"], abs=0.01)
    assert len(got["peaks"]) == 300 and np.allclose(got["peaks"], own["peaks"], atol=0.02)


def test_very_short_and_silent_files_still_give_300_bars(tmp_path):
    for name, y in (("short.wav", np.full(400, 0.5)), ("silent.wav", np.zeros(44100))):
        path = tmp_path / name
        sf.write(str(path), y, 44100)
        assert len(json.loads(waveform.compute_waveform_peaks(str(path)))["peaks"]) == 300
