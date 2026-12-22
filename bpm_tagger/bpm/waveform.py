"""On-demand waveform peak computation for the UI."""

import json
import logging
from pathlib import Path
from typing import Optional

import librosa
import numpy as np

from .audio import SharedDecode, load_audio

log = logging.getLogger(__name__)


# Plenty for a few hundred bars, and what every stored waveform was made at.
WAVEFORM_SR = 2000


def compute_waveform_peaks(file_path: str, n_bars: int = 300,
                           audio: Optional[SharedDecode] = None) -> Optional[str]:
    """Return JSON-encoded peak data (RMS per bar) for waveform display.

    With ``audio`` (already decoded for the loudness measurement) the file isn't
    decoded a second time, only brought down to the waveform's rate.

    Returns None if loading fails. Intended to be called right after BPM analysis
    while the file is still warm in the OS page cache.
    """
    try:
        if audio is None:
            y, sr = load_audio(file_path, sr=WAVEFORM_SR, mono=True)
        else:
            y, native_sr = audio.get()
            sr = WAVEFORM_SR
            y = librosa.resample(y.mean(axis=0) if y.ndim > 1 else y,
                                 orig_sr=native_sr, target_sr=sr)
        chunk = max(1, len(y) // n_bars)
        bars = y[:chunk * n_bars]
        if len(bars) < n_bars:          # shorter than one sample per bar
            bars = np.pad(bars, (0, n_bars - len(bars)))
        rms = np.sqrt(np.mean(bars.reshape(n_bars, chunk) ** 2, axis=1))
        peaks = [round(float(p), 4) for p in rms / (rms.max() or 1.0)]
        return json.dumps({"peaks": peaks, "duration": round(float(len(y) / sr), 3)})
    except Exception as exc:
        log.warning("Waveform computation failed for %s: %s", Path(file_path).name, exc)
        return None
