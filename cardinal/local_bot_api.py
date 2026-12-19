import os
import re
import shutil
import socket
import subprocess
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit


DEFAULT_ENDPOINT = "http://127.0.0.1:8081"


def listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def run_local_api(stopped):
    endpoint = urlsplit(os.environ.get("CARDINAL_TELEGRAM_API", DEFAULT_ENDPOINT))
    bind = os.environ.get("CARDINAL_TELEGRAM_BIND", "127.0.0.1")
    if (endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1"
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path not in {"", "/"} or endpoint.port in {None, 0}
            or bind not in {"127.0.0.1", "0.0.0.0"}):
        raise ValueError("Managed Bot API requires an endpoint like http://127.0.0.1:8081.")
    api_id = os.environ.get("TELEGRAM_API_ID", "")
    api_hash = os.environ.get("TELEGRAM_API_HASH", "")
    if (not re.fullmatch(r"[0-9]{1,10}", api_id) or not 0 < int(api_id) <= 2**31 - 1
            or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash)):
        raise ValueError("Set valid TELEGRAM_API_ID and TELEGRAM_API_HASH in the environment.")
    executable = shutil.which(os.environ.get("CARDINAL_TELEGRAM_BINARY", "telegram-bot-api"))
    if not executable:
        raise ValueError("Install the official telegram-bot-api binary or set CARDINAL_TELEGRAM_BINARY.")
    if listening(endpoint.hostname, endpoint.port):
        raise RuntimeError(f"Port {endpoint.port} is already in use; no process was started.")
    directory = Path(os.environ.get("CARDINAL_TELEGRAM_DATA_DIR", "var/telegram-api")).resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_mode & 0o077:
        raise ValueError("The Bot API data directory must be accessible only to its owner (mode 700).")
    logs = directory / "server.log"
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("CARDINAL_")}
    with subprocess.Popen(
        [str(Path(executable).resolve()), "--local", f"--http-ip-address={bind}",
         f"--http-port={endpoint.port}", f"--dir={directory}", f"--log={logs}", "--verbosity=1"],
        env=environment, stdin=subprocess.DEVNULL, start_new_session=True,
    ) as process:
        try:
            deadline = monotonic() + 15
            ready = False
            while not stopped.is_set():
                exit_code = process.poll()
                if exit_code is not None:
                    raise RuntimeError(f"Local Bot API exited ({exit_code}); see {logs}.")
                if not ready:
                    if listening(endpoint.hostname, endpoint.port):
                        print(f"Local Bot API listening on {endpoint.geturl()}", flush=True)
                        ready = True
                    elif monotonic() >= deadline:
                        raise RuntimeError(f"Local Bot API did not open its port; see {logs}.")
                stopped.wait(0.2)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
