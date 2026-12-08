"""plonkme_stub.py — Source of PlonkMe.exe, the file the shortcuts open.

Built with PyInstaller (see .github/workflows/release.yml). It only starts the app from the Python
environment the installer created next to it, and shows a message if that environment is missing.
"""

import ctypes
import subprocess
import sys
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def main() -> None:
    root = Path(sys.executable).resolve().parent
    python = root / ".venv" / "Scripts" / "pythonw.exe"
    if not python.is_file():
        ctypes.windll.user32.MessageBoxW(
            None,
            "PlonkMe is not installed correctly. Run PlonkMe-Setup.exe again.",
            "PlonkMe",
            0x10,
        )
        return
    subprocess.Popen(
        [str(python), "-m", "src.launcher"],
        cwd=root,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


if __name__ == "__main__":
    main()
