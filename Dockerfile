# ── Frontend build stage ────────────────────────────────────────────────────
# Builds the React SPA (frontend/dist) that Flask serves at runtime.
# The bundle is plain JS/CSS, the same for every target, so it always builds on
# the runner's own platform: a multi-arch build then runs it once, natively,
# instead of a second time under arm64 emulation.
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Application image ─────────────────────────────────────────────────────────
FROM python:3.12-slim

# slim (default): essentia + librosa only, no PyTorch  ~400 MB
# full:           adds PyTorch CPU + deeprhythm CNN    ~1.8 GB
# Built for linux/amd64 and linux/arm64; arm64 has no essentia (see below).
#   docker build --build-arg WITH_DEEPRHYTHM=true -t gatoserio/bpm-tagger:full .
ARG WITH_DEEPRHYTHM=false
# Bake the build-time flag into the image so the app can read it at runtime
ENV WITH_DEEPRHYTHM=${WITH_DEEPRHYTHM}

# System deps for librosa / soundfile / essentia; fpcalc (Chromaprint) for fingerprints
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libchromaprint-tools \
        libsndfile1 \
        libgomp1 \
        libsamplerate0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# PyTorch + deeprhythm — only in the full build
RUN if [ "$WITH_DEEPRHYTHM" = "true" ]; then \
        pip install --no-cache-dir \
            torch torchaudio \
            --index-url https://download.pytorch.org/whl/cpu \
        && pip install --no-cache-dir deeprhythm \
        && python -c "from deeprhythm import DeepRhythmPredictor; DeepRhythmPredictor(quiet=True)"; \
    fi

COPY requirements.txt requirements-core.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Install essentia (pre-release); non-fatal — code falls back gracefully if unavailable.
# Wheels only: essentia publishes Linux wheels for x86_64 but not for arm64, and
# building its sdists there fails anyway after minutes of trying (seen in an
# arm64 build in a fork), so arm64 images skip straight to librosa (+ deeprhythm).
RUN pip install --no-cache-dir --pre --only-binary=essentia essentia \
    || echo "WARNING: essentia not available on this platform, falling back to the other detectors"

# Application code, ordered least- to most-frequently changed so a release
# invalidates as few layers as possible. VERSION and CHANGELOG.md change on
# every single release, so they go last — copied earlier they would invalidate
# the SPA bundle and package layers behind them for nothing.
COPY web_ui.py ./
COPY static/ static/
COPY bpm_tagger/ bpm_tagger/
# React SPA bundle from the frontend build stage (served by Flask)
COPY --from=frontend /fe/dist ./frontend/dist
COPY VERSION CHANGELOG.md ./

RUN mkdir -p /data

# Healthy = the web UI answers /healthz. With the UI off (the default) there is nothing to ask,
# so the check passes as long as the process is up. ProxyHandler({}): never through HTTP_PROXY.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os,sys,urllib.request as u; os.environ.get('ENABLE_UI','false').lower()=='true' or sys.exit(0); u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:%s/healthz' % os.environ.get('UI_PORT','5000'), timeout=4)" || exit 1

CMD ["python", "-m", "bpm_tagger"]
