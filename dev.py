import os
import subprocess
import sys

backend = subprocess.Popen(
    [
        sys.executable,
        "-m",
        "uvicorn",
        "src.api.app:app",
        "--port",
        os.environ.get("PLONKME_DEV_API_PORT", "8000"),
    ]
)

frontend = subprocess.Popen(
    ["npm", "run", "dev", *sys.argv[1:]],
    cwd="frontend",
    shell=sys.platform == "win32",
)

try:
    backend.wait()
    frontend.wait()
except KeyboardInterrupt:
    backend.terminate()
    frontend.terminate()
