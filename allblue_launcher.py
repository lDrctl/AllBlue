"""Start the local Ollama service when available, then launch AllBlue."""

import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import ProxyHandler, build_opener
import webbrowser

from streamlit import config

from ollama_client import BASE_URL, server_available


LOCAL_HOST = "127.0.0.1"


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


def available_port(preferred):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((LOCAL_HOST, preferred))
        except OSError:
            probe.bind((LOCAL_HOST, 0))
        return probe.getsockname()[1]


def wait_for_server(process, url, timeout=25):
    http = build_opener(ProxyHandler({}))
    deadline = monotonic() + timeout
    while process.poll() is None and monotonic() < deadline:
        try:
            with http.open(f"{url}/_stcore/health", timeout=0.5) as response:
                if response.status == 200 and response.read(16).strip() == b"ok":
                    return process.poll() is None
        except OSError:
            pass
        sleep(0.15)
    return False


def open_browser(url):
    if os.name == "nt":
        try:
            os.startfile(url)
            return
        except OSError:
            pass
    try:
        if webbrowser.open_new_tab(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print(f"Open AllBlue in your browser: {url}", flush=True)


def main():
    start_ollama()
    folder = Path(__file__).resolve().parent
    port_env = os.environ.get("STREAMLIT_SERVER_PORT")
    preferred = int(port_env) if port_env else config.get_option("server.port")
    port = available_port(preferred)
    url = f"http://{LOCAL_HOST}:{port}"
    command = [
        sys.executable, "-m", "streamlit", "run", "app.py",
        f"--server.address={LOCAL_HOST}", f"--server.port={port}", "--server.headless=true",
    ]
    with subprocess.Popen(command, cwd=folder) as process:
        try:
            if wait_for_server(process, url):
                open_browser(url)
            elif process.poll() is None:
                print(f"AllBlue is starting. Open it in your browser: {url}", flush=True)
            return process.wait()
        except KeyboardInterrupt:
            if process.poll() is None:
                process.terminate()
            return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
