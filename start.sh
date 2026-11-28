#!/usr/bin/env bash
# macOS / Linux launcher
set -e
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
$PY -c "import yt_dlp" 2>/dev/null || $PY -m pip install --upgrade --quiet yt-dlp gallery-dl
command -v ffmpeg >/dev/null || echo "[!] ffmpeg missing: no merging and no mp3. Install it with your package manager."
exec $PY app.py "$@"
