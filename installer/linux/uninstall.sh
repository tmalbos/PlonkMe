#!/usr/bin/env bash
# PlonkMe uninstaller for Linux. Run: plonkme-uninstall [--app] [--data] [--yes]
#   --app   remove the app (the program, its menu entry and the plonkme command)
#   --data  delete your data (games, clues, maps and settings)
#   --yes   don't ask for confirmation (needs --app and/or --data)
# With no options it asks what to remove.
set -euo pipefail

main() {
  local APP DATA WANT_APP=0 WANT_DATA=0 YES=0 choice answer link
  APP="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
  DATA="${PLONKME_DATA:-}"
  if [ -z "$DATA" ] && [ -f "$APP/data_dir.txt" ]; then DATA="$(cat "$APP/data_dir.txt")"; fi
  DATA="${DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/PlonkMe}"

  while [ $# -gt 0 ]; do
    case "$1" in
      --app) WANT_APP=1 ;;
      --data) WANT_DATA=1 ;;
      --yes|-y) YES=1 ;;
      *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
  done

  if [ $WANT_APP -eq 0 ] && [ $WANT_DATA -eq 0 ]; then
    [ -t 0 ] || { echo "Say what to remove: --app, --data or both." >&2; exit 2; }
    echo "What do you want to remove?"
    echo "  1) The app only (your data stays in $DATA)"
    echo "  2) My data only: games, clues, maps and settings (the app stays)"
    echo "  3) Both"
    read -r -p "Choose 1-3, or press Enter to cancel: " choice
    case "$choice" in
      1) WANT_APP=1 ;;
      2) WANT_DATA=1 ;;
      3) WANT_APP=1; WANT_DATA=1 ;;
      *) echo "Nothing was removed."; exit 0 ;;
    esac
  fi

  if [ $WANT_DATA -eq 1 ]; then
    case "$DATA" in /|"$HOME"|"$HOME"/) echo "Refusing to delete $DATA." >&2; exit 1 ;; esac
    if [ ! -f "$DATA/geoguessr.db" ] && [ ! -f "$DATA/reference.db" ]; then
      echo "$DATA doesn't look like PlonkMe's data folder, so it won't be deleted." >&2
      exit 1
    fi
  fi

  echo
  [ $WANT_APP -eq 1 ] && echo "Will remove the app: $APP"
  [ $WANT_DATA -eq 1 ] && echo "Will DELETE your data: $DATA"
  if [ $YES -eq 0 ]; then
    read -r -p "Type yes to continue: " answer
    [ "$answer" = yes ] || { echo "Nothing was removed."; exit 0; }
  fi

  pkill -f "$APP/.venv/bin/python" 2>/dev/null || true

  if [ $WANT_DATA -eq 1 ]; then
    rm -rf -- "$DATA"
    echo "Deleted your data."
  fi
  if [ $WANT_APP -eq 1 ]; then
    for link in "$HOME/.local/bin/plonkme" "$HOME/.local/bin/plonkme-uninstall"; do
      if [ -L "$link" ] && [[ "$(readlink "$link")" == "$APP/"* ]]; then rm -f -- "$link"; fi
    done
    if grep -qF "Exec=$APP/plonkme" "$HOME/.local/share/applications/plonkme.desktop" 2>/dev/null; then
      rm -f -- "$HOME/.local/share/applications/plonkme.desktop"
    fi
    rm -rf -- "$APP"
    echo "Removed the app."
    [ $WANT_DATA -eq 0 ] && echo "Your data is still in $DATA"
  fi
  return 0
}

main "$@"
exit 0
