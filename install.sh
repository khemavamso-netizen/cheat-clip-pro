#!/usr/bin/env bash
# ===================================================
#   First-time setup of Cheat Clip PRO (Linux / macOS)
#   Checks the tools, creates venv/, installs Python and Node packages.
#   System tools (Python, Node, ffmpeg, yt-dlp) are only checked, never installed.
# ===================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "==================================================="
echo "  Installing Cheat Clip PRO"
echo "==================================================="

MISSING=0
need() {
    if ! command -v "$1" &> /dev/null; then
        echo "[MISSING] $1 - $2"
        MISSING=1
    else
        echo "[OK] $1"
    fi
}

# 1. Python 3.10-3.12 (PyTorch / OpenCV / Whisper do not support 3.13+ yet)
PY=""
for cand in python3.11 python3.12 python3.10 python3; do
    if command -v "$cand" &> /dev/null; then
        ver="$("$cand" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
        case "$ver" in
            3.10|3.11|3.12) PY="$cand"; break ;;
        esac
    fi
done
if [ -z "$PY" ] && [ ! -x "$SCRIPT_DIR/venv/bin/python" ]; then
    echo "[MISSING] Python 3.10, 3.11 or 3.12 - macOS: brew install python@3.11 | Linux: sudo apt install python3.11 python3.11-venv"
    MISSING=1
elif [ -n "$PY" ]; then
    echo "[OK] $PY ($("$PY" --version 2>&1))"
fi

need node   "Node.js 18+ from https://nodejs.org/"
need npm    "comes with Node.js"
need ffmpeg "macOS: brew install ffmpeg-full | Linux: sudo apt install ffmpeg"

if [ "$MISSING" = "1" ]; then
    echo ""
    echo "Install the missing tools above, then run ./install.sh again."
    exit 1
fi

# 2. Python virtual environment
if [ ! -x "$SCRIPT_DIR/venv/bin/python" ]; then
    echo ""
    echo "[1/3] Creating venv/ with $PY..."
    "$PY" -m venv "$SCRIPT_DIR/venv"
else
    echo ""
    echo "[1/3] venv/ already exists, reusing it."
fi

REQ="$SCRIPT_DIR/backend/requirements.txt"
[ -f "$REQ" ] || REQ="$SCRIPT_DIR/requirements.txt"
echo ""
echo "[2/3] Installing Python packages (this can take a while the first time)..."
"$SCRIPT_DIR/venv/bin/python" -m pip install --upgrade pip
"$SCRIPT_DIR/venv/bin/python" -m pip install -r "$REQ"

# yt-dlp is installed into venv/ by requirements; warn only if neither exists
if ! command -v yt-dlp &> /dev/null && [ ! -x "$SCRIPT_DIR/venv/bin/yt-dlp" ]; then
    echo "[WARN] yt-dlp not found. Install it with: venv/bin/pip install yt-dlp"
fi

# 3. Node packages
echo ""
echo "[3/3] Installing Node packages..."
npm install

echo ""
echo "==================================================="
echo "  Done. Start the app with ./start.sh"
echo "  (frontend http://localhost:27888, backend :27889)"
echo "==================================================="
