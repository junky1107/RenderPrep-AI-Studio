"""Standalone desktop window launcher for RenderPrep AI Studio v1.0.

Starts the local FastAPI backend on an automatically allocated loopback port
and opens the Studio inside an isolated Chromium App Mode window (Microsoft
Edge or Chrome) with no browser tabs, address bar, or console window.
Compatible with both MSIX (read-only WindowsApps) and Portable installations.
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import APP_NAME, APP_VERSION, TEMP_DIR  # noqa: E402

HOST = "127.0.0.1"
PORT = 0  # Dynamically assigned at startup
APP_URL = ""
PING_URL = ""
PROFILE_DIR_NAME = "studio_app_window"
ACTIVE_PORT_FILE = TEMP_DIR / "active_port.txt"
MUTEX_NAME = "Local\\RenderPrepAIStudio_SingleInstance_v1"


def _find_free_port(preferred: int = 7860) -> int:
    """Try preferred port first for convenience, otherwise pick any free OS port."""
    for candidate in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((HOST, candidate))
                return int(s.getsockname()[1])
        except OSError:
            continue
    return preferred


def _read_active_port() -> Optional[int]:
    try:
        raw = ACTIVE_PORT_FILE.read_text(encoding="utf-8").strip()
        port = int(raw)
        if 1024 <= port <= 65535:
            return port
    except Exception:
        pass
    return None


def _setup_logging() -> Path:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    log_file = TEMP_DIR / "studio_desktop.log"
    # Under pythonw.exe on Windows, sys.stdout and sys.stderr are None.
    if sys.stdout is None or sys.stderr is None:
        stream = open(log_file, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8")],
        force=True,
    )
    return log_file


def _show_error_dialog(title: str, message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    except Exception:
        pass


def _is_server_alive(ping_url: Optional[str] = None, timeout: float = 0.5) -> bool:
    url = ping_url or PING_URL
    if not url:
        return False
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_app_browser_executable() -> Optional[Path]:
    """Locate Microsoft Edge (built into Windows 10/11) or Chrome / Brave."""
    env = os.environ
    candidates: List[str] = []
    for root_var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        root = env.get(root_var)
        if not root:
            continue
        candidates.extend([
            os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(root, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ])

    for path_str in candidates:
        p = Path(path_str)
        if p.is_file():
            return p

    for exe_name in ("msedge", "chrome", "brave"):
        found = shutil.which(exe_name)
        if found:
            return Path(found)
    return None


def _has_running_profile_window(profile_marker: str) -> bool:
    try:
        ps_cmd = (
            "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe' OR Name='brave.exe'\" "
            "| Where-Object { $_.CommandLine -like '*" + profile_marker.replace("'", "''") + "*' } "
            "| Select-Object -First 1 ProcessId"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            text=True,
            timeout=5,
        )
        return any(ch.isdigit() for ch in out)
    except Exception:
        return False


def _launch_app_window(browser_exe: Path, profile_dir: Path, app_url: str) -> subprocess.Popen:
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        str(browser_exe),
        f"--app={app_url}",
        f"--user-data-dir={profile_dir}",
        "--window-size=1480,920",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-background-mode",
        "--disable-features=msEdgeSidebarV2,msHubApps,TranslateUI",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(args, creationflags=creationflags)


def _start_embedded_server(port: Optional[int] = None):
    import uvicorn
    from app.main import app as fastapi_app

    target_port = port if port else (PORT or _find_free_port())
    config = uvicorn.Config(
        fastapi_app,
        host=HOST,
        port=target_port,
        log_level="warning",
        log_config=None,
        use_colors=False,
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, name="RenderPrepServer", daemon=True)
    thread.start()
    return server, thread


def main() -> int:
    global PORT, APP_URL, PING_URL
    log_file = _setup_logging()
    logger = logging.getLogger("RenderPrep.Desktop")
    logger.info("Launching %s v%s (Standalone Desktop Window)...", APP_NAME, APP_VERSION)

    server = None
    server_thread = None
    started_server = False
    mutex_handle = None

    try:
        # Check if another instance is already serving on a recorded active port
        existing_port = _read_active_port()
        if existing_port and _is_server_alive(f"http://{HOST}:{existing_port}/api/ping", timeout=0.4):
            PORT = existing_port
            APP_URL = f"http://{HOST}:{PORT}/"
            PING_URL = f"http://{HOST}:{PORT}/api/ping"
            logger.info("Detected running instance on port %d — opening window.", PORT)
        else:
            if os.name == "nt":
                try:
                    mutex_handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
                except Exception:
                    mutex_handle = None

            PORT = _find_free_port(preferred=7860)
            APP_URL = f"http://{HOST}:{PORT}/"
            PING_URL = f"http://{HOST}:{PORT}/api/ping"
            server, server_thread = _start_embedded_server(PORT)
            started_server = True

            ready = False
            for _ in range(180):
                if _is_server_alive(PING_URL, timeout=0.4):
                    ready = True
                    break
                if server_thread is not None and not server_thread.is_alive():
                    break
                time.sleep(0.2)

            if not ready:
                raise RuntimeError(
                    f"Local backend did not respond on port {PORT}. Log file: {log_file}"
                )
            ACTIVE_PORT_FILE.write_text(str(PORT), encoding="utf-8")
            logger.info("Local server ready at %s", APP_URL)

        browser_exe = find_app_browser_executable()
        if browser_exe is None:
            import webbrowser
            webbrowser.open(APP_URL)
            if started_server and server_thread is not None:
                server_thread.join()
            return 0

        profile_dir = TEMP_DIR / PROFILE_DIR_NAME
        logger.info("Opening standalone app window via: %s", browser_exe)
        launch_time = time.time()
        proc = _launch_app_window(browser_exe, profile_dir, APP_URL)
        proc.wait()

        if started_server and (time.time() - launch_time) < 3.0:
            time.sleep(1.0)
            while _has_running_profile_window(PROFILE_DIR_NAME):
                time.sleep(1.5)

        logger.info("App window closed — shutting down local server...")
    except Exception as exc:
        logger.exception("Desktop launch error: %s", exc)
        _show_error_dialog(
            f"{APP_NAME} — Launch Error",
            f"Unable to start {APP_NAME}:\n{exc}\n\nLog file: {log_file}",
        )
        return 1
    finally:
        if started_server and server is not None:
            server.should_exit = True
            if server_thread is not None:
                server_thread.join(timeout=5.0)
            try:
                ACTIVE_PORT_FILE.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                from app.upscaler import release_upscaler_model
                from app.inpainter import release_inpainter_model
                release_upscaler_model()
                release_inpainter_model()
            except Exception:
                pass
            logger.info("Local server stopped and GPU memory released.")
        if mutex_handle and os.name == "nt":
            try:
                ctypes.windll.kernel32.CloseHandle(mutex_handle)
            except Exception:
                pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
