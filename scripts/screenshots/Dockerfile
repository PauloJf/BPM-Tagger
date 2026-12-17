# Throwaway image for the README screenshots: the app's dependencies plus a
# browser. The repository itself is mounted by capture.ps1, not copied.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsndfile1 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt pillow playwright \
    && playwright install --with-deps chromium
