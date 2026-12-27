"""BPM reconciliation, plausibility normalization, and the public detect_bpm entry point."""

import logging
import threading
from pathlib import Path
from typing import Optional

from .audio import AudioLoadError
from .detectors import (
    _detect_bpm_deeprhythm,
    _detect_bpm_essentia,
    _detect_bpm_librosa_multiseg,
    _librosa_window,
)

log = logging.getLogger(__name__)


class ScanProgress:
    STEPS = ("deeprhythm", "essentia", "librosa")

    def __init__(self):
        self._lock = threading.Lock()
        self.cumulative_completed = 0
        # Watch mode analyses new files without a scan: a read-only "batch" the UI can
        # show. Separate from the scan fields so a scan's reset never clears it, and so
        # the card never offers Pause/Stop for it (Stop would end the watcher).
        self.batch_total = 0
        self.batch_done = 0
        self.batch_file = ""
        self._reset()

    def _reset(self):
        self.is_scanning  = False
        self.is_paused    = False
        self.is_stopping  = False
        self.current_file = ""
        self.current_step = ""
        self.completed    = 0
        self.total        = 0
        self.last_file    = ""
        self.last_bpm     = None

    def set_paused(self, paused: bool):
        with self._lock:
            self.is_paused = paused

    def set_stopping(self, stopping: bool):
        with self._lock:
            self.is_stopping = stopping

    def start(self, total: int):
        with self._lock:
            self._reset(); self.is_scanning = True; self.total = total

    def set_file(self, path: str):
        with self._lock:
            self.current_file = Path(path).name; self.current_step = ""

    def set_step(self, step: str):
        with self._lock:
            self.current_step = step

    def finish_file(self, path: str, bpm: Optional[float]):
        with self._lock:
            self.completed += 1
            self.cumulative_completed += 1
            self.last_file = Path(path).name; self.last_bpm = bpm
            self.current_file = ""; self.current_step = ""

    def finish(self):
        with self._lock:
            self.is_scanning = False; self.is_stopping = False
            self.current_file = ""; self.current_step = ""

    def begin_batch(self, total: int):
        with self._lock:
            self.batch_total = total; self.batch_done = 0; self.batch_file = ""

    def batch_start_file(self, path: str):
        with self._lock:
            self.batch_file = Path(path).name

    def batch_finish_file(self):
        with self._lock:
            self.batch_done += 1; self.batch_file = ""

    def end_batch(self):
        with self._lock:
            self.batch_total = 0; self.batch_done = 0; self.batch_file = ""

    def snapshot(self) -> dict:
        with self._lock:
            si = (self.STEPS.index(self.current_step) + 1
                  if self.current_step in self.STEPS else 0)
            return dict(is_scanning=self.is_scanning, is_paused=self.is_paused,
                        is_stopping=self.is_stopping,
                        current_file=self.current_file,
                        current_step=self.current_step, step_index=si,
                        step_total=len(self.STEPS), completed=self.completed,
                        total=self.total, cumulative_completed=self.cumulative_completed,
                        last_file=self.last_file, last_bpm=self.last_bpm,
                        watching=self.batch_total > 0, batch_total=self.batch_total,
                        batch_done=self.batch_done, batch_file=self.batch_file)


# ---------------------------------------------------------------------------
# Reconciliation + plausibility
# ---------------------------------------------------------------------------

def _reconcile(bpm_dr: Optional[float], bpm_es: Optional[float],
               bpm_lb: float, config: dict) -> tuple[float, bool]:
    """Return (final_bpm, needs_review) from deeprhythm, essentia, and librosa values."""
    threshold = config["review_disagree_threshold"]
    bpm_min, bpm_max = config["bpm_min"], config["bpm_max"]
    center = (bpm_min + bpm_max) / 2

    def _close(a: float, b: float) -> bool:
        return abs(a - b) <= threshold

    def _is_octave(a: float, b: float) -> bool:
        if a <= 0 or b <= 0:
            return False
        return 1.9 < max(a, b) / min(a, b) < 2.1

    def _fix_octave(a: float, b: float) -> float:
        for v in (a, b):
            if bpm_min <= v <= bpm_max:
                return v
        return min(a, b, key=lambda x: abs(x - center))

    # Both neural detectors available — primary path
    if bpm_dr is not None and bpm_es is not None:
        if config["octave_correction"] and _is_octave(bpm_dr, bpm_es):
            # Both plausible: the range can't tell which one is half or double
            # time, so librosa decides if it backs one of them.
            if bpm_lb > 0 and all(bpm_min <= v <= bpm_max for v in (bpm_dr, bpm_es)):
                nearest = min(bpm_dr, bpm_es, key=lambda v: abs(v - bpm_lb))
                if _close(nearest, bpm_lb):
                    return nearest, False
            return _fix_octave(bpm_dr, bpm_es), False
        if _close(bpm_dr, bpm_es):
            return round((bpm_dr + bpm_es) / 2, 1), False
        # Detectors disagree — use librosa as tiebreaker, flag for review
        if bpm_lb > 0:
            chosen = bpm_dr if abs(bpm_dr - bpm_lb) <= abs(bpm_es - bpm_lb) else bpm_es
        else:
            chosen = bpm_dr
        return chosen, True

    # Only deeprhythm
    if bpm_dr is not None:
        if bpm_lb <= 0:
            return bpm_dr, True
        if config["octave_correction"] and _is_octave(bpm_dr, bpm_lb):
            return _fix_octave(bpm_dr, bpm_lb), False
        return bpm_dr, not _close(bpm_dr, bpm_lb)

    # Only essentia
    if bpm_es is not None:
        if bpm_lb <= 0:
            return bpm_es, True
        if config["octave_correction"] and _is_octave(bpm_es, bpm_lb):
            return _fix_octave(bpm_es, bpm_lb), False
        return bpm_es, not _close(bpm_es, bpm_lb)

    # Librosa only — both neural detectors failed
    return bpm_lb, True


def _normalize_bpm(bpm: float, bpm_min: float, bpm_max: float) -> float:
    """Halve/double until BPM is inside [bpm_min, bpm_max]."""
    if bpm <= 0 or bpm_min <= 0 or bpm_max <= 0 or bpm_min >= bpm_max:
        return round(bpm, 1)
    for _ in range(64):
        if bpm >= bpm_min:
            break
        bpm *= 2
    for _ in range(64):
        if bpm <= bpm_max:
            break
        bpm /= 2
    return round(bpm, 1)


# ---------------------------------------------------------------------------
# Public BPM detection entry point
# ---------------------------------------------------------------------------

def detect_bpm(file_path: str, config: dict, progress: Optional[ScanProgress] = None) -> dict:
    """
    Return dict with keys: bpm, bpm_dr, bpm_es, bpm_lb, confidence, detector, needs_review,
    decode_warnings (list[dict], empty when clean).
    Runs deeprhythm + essentia as primary detectors; librosa as confidence/tiebreaker.
    """
    n_seg = int(config.get("multi_segment_count", 3))
    seg_dur = float(config.get("segment_duration", 45))

    # Decode problems found along the way — surfaced to the UI so a track that
    # scored fine can still be flagged as a degraded analysis (see the
    # Anyma - Neverland (From Japan).m4a incident: 128.1 BPM from 2 bad windows,
    # nothing in the UI hinted at it).
    decode_warnings: list[dict] = []

    bpm_dr: Optional[float] = None
    if config.get("use_deeprhythm", True):
        if progress: progress.set_step("deeprhythm")
        try:
            bpm_dr = _detect_bpm_deeprhythm(file_path)
        except AudioLoadError as exc:
            log.warning("deeprhythm failed for %s: %s", Path(file_path).name, exc)
            decode_warnings.append({
                "code": "decode_failed",
                "detail": f"deeprhythm could not decode the file: {exc}",
            })
        except Exception as exc:
            log.warning("deeprhythm failed for %s: %s", Path(file_path).name, exc)

    bpm_es: Optional[float] = None
    if config.get("use_essentia", True):
        if progress: progress.set_step("essentia")
        # Swallows its own exceptions and returns None on any failure, so a
        # decode failure can't be told apart from any other — no warning here.
        bpm_es = _detect_bpm_essentia(file_path)

    if progress: progress.set_step("librosa")
    if config.get("multi_segment", True):
        bpm_lb, conf_lb, total_windows, empty_windows = _detect_bpm_librosa_multiseg(
            file_path, n_seg, seg_dur)
    else:
        bpm_lb, conf_lb = _librosa_window(file_path, 0.0, 180.0)
        total_windows, empty_windows = 1, (1 if bpm_lb <= 0 else 0)

    if empty_windows >= total_windows:
        decode_warnings.append({
            "code": "no_decodable_audio",
            "detail": "no analysis window produced audio",
        })
    elif empty_windows:
        decode_warnings.append({
            "code": "empty_windows",
            "detail": f"{empty_windows} of {total_windows} analysis windows decoded to nothing",
        })

    bpm_final, needs_review = _reconcile(bpm_dr, bpm_es, bpm_lb, config)

    if bpm_dr is not None and bpm_es is not None:
        detector = "deeprhythm+essentia"
    elif bpm_dr is not None:
        detector = "deeprhythm+librosa"
    elif bpm_es is not None:
        detector = "essentia+librosa"
    else:
        detector = "librosa"

    bpm_final = _normalize_bpm(bpm_final, config["bpm_min"], config["bpm_max"])

    return {
        "bpm":          bpm_final,
        "bpm_dr":       bpm_dr,
        "bpm_es":       bpm_es,
        "bpm_lb":       bpm_lb,
        "confidence":   conf_lb,
        "detector":     detector,
        "needs_review": needs_review,
        "decode_warnings": decode_warnings,
    }
