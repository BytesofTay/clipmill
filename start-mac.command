#!/bin/bash
# Double-click to start Clipmill on macOS.
# First run: finds (or installs) Python 3.10+ and ffmpeg, then installs Clipmill's packages into .venv.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

pause_exit() { echo; read -n 1 -s -r -p "Press any key to close this window."; echo; exit 1; }

pick_python() {
  local c p
  for c in python3.12 python3.11 python3.13 python3.10 python3 \
           "$HOME/miniforge3/bin/python3" "$HOME/miniconda3/bin/python3" "$HOME/anaconda3/bin/python3" \
           /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    p=$(command -v "$c" 2>/dev/null) || continue
    "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null && { echo "$p"; return 0; }
  done
  return 1
}

ensure_brew() {
  command -v brew >/dev/null && return 0
  echo "Homebrew (the Mac package manager) isn't installed. Clipmill uses it to install ffmpeg/Python."
  read -r -p "Install Homebrew now? It will ask for your Mac password. [y/N] " ans
  case "$ans" in
    [yY]*) /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" || return 1
           [ -x /opt/homebrew/bin/brew ] && eval "$(/opt/homebrew/bin/brew shellenv)"
           [ -x /usr/local/bin/brew ] && eval "$(/usr/local/bin/brew shellenv)"
           command -v brew >/dev/null ;;
    *) return 1 ;;
  esac
}

echo "== Clipmill =="

# 1. Python 3.10+
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  :
else
  PY=$(pick_python)
  if [ -z "$PY" ]; then
    echo "Clipmill needs Python 3.10 or newer."
    if ensure_brew && brew install python@3.12; then
      PY=$(pick_python)
    fi
  fi
  if [ -z "$PY" ]; then
    echo "Install Python from https://www.python.org/downloads/ and double-click this file again."
    open "https://www.python.org/downloads/" 2>/dev/null
    pause_exit
  fi
  echo "Using $PY ($("$PY" --version 2>&1))"
  rm -rf .venv 2>/dev/null
  "$PY" -m venv .venv || { echo "Could not create the Python environment."; pause_exit; }
fi

# 2. ffmpeg (with libass for burned-in captions)
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  echo "Clipmill needs ffmpeg to cut and render video."
  if ensure_brew; then
    echo "Installing ffmpeg with Homebrew (a few minutes)..."
    brew install ffmpeg || { echo "ffmpeg install failed."; pause_exit; }
  else
    echo "Install ffmpeg (for example: brew install ffmpeg) and double-click this file again."
    pause_exit
  fi
fi
if ! ffmpeg -hide_banner -filters 2>/dev/null | grep -q " ass "; then
  echo "This ffmpeg was built without libass, so Clipmill will use its bundled copy for captions."
fi

# 3. Clipmill's Python packages
source .venv/bin/activate
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "Installing Clipmill's packages (first run only, a few minutes)..."
  python -m pip install --upgrade pip -q && python -m pip install -r requirements.txt -q \
    && touch .venv/.installed || { echo "Package install failed. Scroll up for the error."; pause_exit; }
fi

# 4. Go
echo "Starting... your browser will open http://localhost:8765"
echo "Keep this window open while you use Clipmill. Close it (or press Ctrl+C) to stop."
python run.py || pause_exit
