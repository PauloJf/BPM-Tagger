"""Chromaprint fingerprints (docs/plans/users-and-libraries.md, step 4, D3).

``fpcalc`` (the ``libchromaprint-tools`` package, in both Docker images) is
called by subprocess; there is no Python dependency. Without it, fingerprinting
is simply unavailable and linking falls back to ISRC + duration.

The raw fingerprint (one uint32 per ~0.12 s) is stored base64-encoded. The same
recording encoded differently gives *similar* fingerprints, so two are compared
by their bit-error rate over the overlapping part, at the best small offset.

Core: stdlib + numpy (already a core dependency through librosa).
"""

import base64
import json
import logging
import shutil
import subprocess
from typing import Optional

import numpy as np

log = logging.getLogger(__name__)

LENGTH_S = 120            # fingerprint the first two minutes
MATCH_BER = 0.15          # bit-error rate under which two prints are the same recording
_MAX_SHIFT = 8            # offsets tried when aligning two prints (~1 s)
_MIN_OVERLAP = 40         # frames (~5 s) needed for a meaningful comparison
_BLOCK = 8                # frames hashed into the "first block" candidate key

_warned = False


def fpcalc_path() -> Optional[str]:
    return shutil.which("fpcalc")


def available() -> bool:
    return fpcalc_path() is not None


def enabled(config: dict) -> bool:
    """FINGERPRINT_ENABLED (default on) and fpcalc present."""
    global _warned
    if not config.get("fingerprint_enabled", True):
        return False
    if available():
        return True
    if not _warned:
        _warned = True
        log.info("Fingerprinting off: fpcalc (Chromaprint) is not installed. "
                 "Copies are linked by ISRC + duration only.")
    return False


def _run_fpcalc(path: str) -> Optional[dict]:
    """{'duration': float, 'fingerprint': [int, ...]} or None. Split out so
    tests can stand in for the binary."""
    exe = fpcalc_path()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-raw", "-json", "-length", str(LENGTH_S), path],
                             capture_output=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("fpcalc failed on %s: %s", path, type(exc).__name__)
        return None
    if out.returncode != 0 or not out.stdout:
        return None
    try:
        return json.loads(out.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None


def encode(raw: list) -> str:
    return base64.b64encode(np.asarray(raw, dtype=np.uint32).astype("<u4").tobytes()).decode("ascii")


def decode(blob: Optional[str]) -> np.ndarray:
    if not blob:
        return np.zeros(0, dtype=np.uint32)
    return np.frombuffer(base64.b64decode(blob), dtype="<u4").astype(np.uint32)


def fingerprint_file(path: str) -> Optional[tuple[str, float]]:
    """(encoded raw fingerprint, duration in seconds) or None."""
    res = _run_fpcalc(path)
    if not res or not res.get("fingerprint"):
        return None
    raw = res["fingerprint"]
    if isinstance(raw, str):          # a compressed print: -raw was ignored
        return None
    return encode(raw), float(res.get("duration") or 0.0)


def first_block(blob: Optional[str]) -> Optional[tuple]:
    """A coarse key from the first frames (top 16 bits of each), so pairs can be
    found without comparing every print with every other."""
    fp = decode(blob)
    if len(fp) < _BLOCK:
        return None
    return tuple(int(v) >> 16 for v in fp[:_BLOCK])


def bit_error_rate(a: Optional[str], b: Optional[str]) -> Optional[float]:
    """Lowest bit-error rate over small offsets, or None when the prints are too
    short to compare. 0.0 = identical; ~0.5 = unrelated audio."""
    x, y = decode(a), decode(b)
    best = None
    for shift in range(-_MAX_SHIFT, _MAX_SHIFT + 1):
        xs, ys = (x[shift:], y) if shift >= 0 else (x, y[-shift:])
        n = min(len(xs), len(ys))
        if n < _MIN_OVERLAP:
            continue
        diff = np.bitwise_xor(xs[:n], ys[:n])
        bits = int(np.unpackbits(diff.view(np.uint8)).sum())
        ber = bits / (32.0 * n)
        if best is None or ber < best:
            best = ber
    return best


def same_recording(a: Optional[str], b: Optional[str]) -> bool:
    ber = bit_error_rate(a, b)
    return ber is not None and ber < MATCH_BER
