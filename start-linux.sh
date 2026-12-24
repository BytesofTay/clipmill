#!/bin/bash
# Start Clipmill on Linux: ./start-linux.sh
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 is missing. Install it with: sudo apt install python3 python3-venv"; read -n 1; exit 1; }
command -v ffmpeg >/dev/null || { echo "ffmpeg is missing. Install it with: sudo apt install ffmpeg"; read -n 1; exit 1; }
[ -f .venv/bin/activate ] || python3 -m venv --clear .venv || { echo "Could not create a Python environment. On Debian or Ubuntu: sudo apt install python3-venv"; read -n 1; exit 1; }
source .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "Installing Clipmill (first run takes a few minutes)..."
  python -m pip install --upgrade pip -q && python -m pip install -r requirements.txt -q && touch .venv/.installed || { echo "Install failed."; read -n 1; exit 1; }
fi
python run.py
