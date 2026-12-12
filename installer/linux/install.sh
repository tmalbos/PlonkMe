#!/usr/bin/env bash
# PlonkMe installer for Linux. Run it from the unpacked folder:
#   ./install.sh [--clues default|none|FILE.cluepack|https://LINK]
# Run it again from a newer download to update: your games, settings and clues are kept.
# Other folders: PLONKME_HOME (the app) and PLONKME_DATA (games, clues, maps and settings).
set -euo pipefail

APP="${PLONKME_HOME:-$HOME/.local/opt/PlonkMe}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLUES=""

while [ $# -gt 0 ]; do
  case "$1" in
    --clues) CLUES="${2:?--clues needs a value}"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null 2>&1 || { echo "Please install '$1' first." >&2; exit 1; }; }
need curl
need tar

# Data folder: PLONKME_DATA, else the one used by the previous install, else the default.
DATA="${PLONKME_DATA:-}"
if [ -z "$DATA" ] && [ -f "$APP/data_dir.txt" ]; then DATA="$(cat "$APP/data_dir.txt")"; fi
DATA="${DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/PlonkMe}"
mkdir -p "$APP" "$DATA"
APP="$(cd "$APP" && pwd)"
DATA="$(cd "$DATA" && pwd)"
case "$DATA/" in "$APP/"*) echo "The data folder can't be inside the app folder." >&2; exit 1 ;; esac
case "$APP/" in "$DATA/"*) echo "The app folder can't be inside the data folder." >&2; exit 1 ;; esac

echo "==> Installing the app to $APP"
echo "==> Your data goes in $DATA"
mkdir -p "$APP/tools" "$HOME/.local/bin" "$HOME/.local/share/applications"
pkill -f "$APP/.venv/bin/python" 2>/dev/null || true
rm -rf "$APP/src" "$APP/frontend"
tar -C "$HERE" --exclude=./install.sh --exclude=./data -cf - . | tar -C "$APP" -xf -
printf '%s\n' "$DATA" > "$APP/data_dir.txt"

if [ ! -x "$APP/tools/uv" ]; then
  echo "==> Downloading uv (it sets up Python)"
  case "$(uname -m)" in
    x86_64|amd64) ARCH=x86_64 ;;
    aarch64|arm64) ARCH=aarch64 ;;
    *) echo "Unsupported CPU: $(uname -m)" >&2; exit 1 ;;
  esac
  curl -fsSL "https://github.com/astral-sh/uv/releases/latest/download/uv-$ARCH-unknown-linux-gnu.tar.gz" \
    | tar -xz -C "$APP/tools" --strip-components=1
fi

cd "$APP"
echo "==> Installing Python and its libraries (this takes a few minutes)"
tools/uv sync --no-install-project --python 3.12 --frozen
echo "==> Downloading the map data"
.venv/bin/python -m src.setup_data maps

if [ -z "$CLUES" ]; then
  CLUES=default
  if [ -t 0 ]; then
    echo "Which clues do you want to start with?"
    echo "  1) The default clue pack (recommended)"
    echo "  2) A .cluepack file on this computer"
    echo "  3) A link to a .cluepack file (https://...)"
    echo "  4) None"
    read -r -p "Choose 1-4 [1]: " choice
    case "${choice:-1}" in
      2) read -r -p "Path to the .cluepack file: " CLUES ;;
      3) read -r -p "Link (https://...): " CLUES ;;
      4) CLUES=none ;;
    esac
  fi
fi
if ! .venv/bin/python -m src.setup_data clues "$CLUES"; then
  echo "PlonkMe is installed without those clues: run this again, or use Import on the world map."
fi

cat > "$APP/plonkme" <<LAUNCH
#!/usr/bin/env bash
cd "$APP" && exec "$APP/.venv/bin/python" -m src.launcher
LAUNCH
chmod +x "$APP/plonkme"
ln -sf "$APP/plonkme" "$HOME/.local/bin/plonkme"
cat > "$HOME/.local/share/applications/plonkme.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=PlonkMe
Comment=GeoGuessr trainer
Exec=$APP/plonkme
Terminal=false
Categories=Game;Education;
DESKTOP

echo
echo "Done. Start PlonkMe from your applications menu, or run: plonkme"
echo "To uninstall: rm -rf \"$APP\" ~/.local/bin/plonkme ~/.local/share/applications/plonkme.desktop"
echo "Your games and clues stay in $DATA. Delete that folder too if you don't want them."
