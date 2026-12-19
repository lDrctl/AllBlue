"""Start the local Ollama service when available, then launch AllBlue."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic, sleep

from ollama_client import BASE_URL, server_available


def ollama_executable():
    if os.name == "nt":
        install_folders = (("LOCALAPPDATA", Path("Programs") / "Ollama"),
                           ("ProgramFiles", Path("Ollama")))
        for variable, subfolder in install_folders:
            directory = os.environ.get(variable)
            if directory:
                executable = Path(directory) / subfolder / "ollama.exe"
                if executable.is_file():
                    return str(executable)
        return shutil.which("ollama.exe")
    return shutil.which("ollama")


def start_ollama():
    if server_available():
        return
    executable = ollama_executable()
    if executable is None:
        return
    env = os.environ.copy()
    env["OLLAMA_HOST"] = BASE_URL.removeprefix("http://")
    try:
        process = subprocess.Popen(
            [executable, "serve"], env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError:
        return

    deadline = monotonic() + 5
    while process.poll() is None and monotonic() < deadline:
        if server_available():
            return
        sleep(0.25)


def main():
    start_ollama()
    folder = Path(__file__).resolve().parent
    command = [sys.executable, "-m", "streamlit", "run", "app.py", "--server.address=127.0.0.1"]
    return subprocess.call(command, cwd=folder)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
