"""launcher.py — Start the app and open it in the browser. Run: python -m src.launcher.

Used by the desktop shortcut. It runs without a console window (pythonw), so when there is no console
the output goes to app.log in the data folder.
"""

import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from src.shared.paths import DATA_DIR

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = int(os.environ.get("PLONKME_PORT", "8000"))
URL = f"http://{HOST}:{PORT}"
WAIT_S = 180


def _log_to_file() -> None:
    """Pythonw has no stdout / stderr: give the loggers a file to write to."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = DATA_DIR / "app.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    stream = log.open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def _running() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((HOST, PORT)) == 0


def _wait_for(path: str) -> bool:
    """True once the app answers 200 on that path (/api/health: up, /api/ready: everything loaded)."""
    deadline = time.time() + WAIT_S
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{URL}{path}", timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def _open_when_up() -> None:
    if _wait_for("/api/health"):
        webbrowser.open(URL)


def main() -> None:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    _log_to_file()
    if _running():  # already open: just show it
        webbrowser.open(URL)
        return
    threading.Thread(target=_open_when_up, daemon=True).start()
    import uvicorn

    uvicorn.run("src.api.app:app", host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
