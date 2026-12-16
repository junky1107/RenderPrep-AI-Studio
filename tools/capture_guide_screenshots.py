"""Capture real 1440x900 product screenshots of all 6 RenderPrep AI Studio tabs for the User Guide."""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from PIL import Image
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.desktop_launcher import find_app_browser_executable  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402

STATIC_GUIDE_IMG = REPO_ROOT / "app" / "static" / "guide" / "images"
DOCS_GUIDE_IMG = REPO_ROOT / "docs" / "assets" / "guide"

SHOTS = [
    ("tab-upscale.jpg", "/?lang=en&tab=single"),
    ("tab-crop.jpg", "/?lang=en&tab=crop-downsize"),
    ("tab-eraser.jpg", "/?lang=en&tab=inpaint"),
    ("tab-convert-rename.jpg", "/?lang=en&tab=convert-rename"),
    ("tab-material3d.jpg", "/?lang=en&tab=material-3d"),
    ("tab-gallery.jpg", "/?lang=en&tab=gallery"),
]


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main():
    browser = find_app_browser_executable()
    if browser is None:
        raise RuntimeError("Edge/Chrome executable not found for headless screenshot capture.")

    STATIC_GUIDE_IMG.mkdir(parents=True, exist_ok=True)
    DOCS_GUIDE_IMG.mkdir(parents=True, exist_ok=True)

    port = _find_free_port()
    config = uvicorn.Config(
        fastapi_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
        use_colors=False,
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()

    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                with urllib.request.urlopen(f"{base}/api/ping", timeout=0.5) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.2)
        # Allow background startup ready flag to settle
        time.sleep(1.5)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            for out_name, route in SHOTS:
                raw_png = tmp_dir / out_name.replace(".jpg", ".png")
                prof_dir = tmp_dir / f"prof_{out_name}"
                url = f"{base}{route}"
                cmd = [
                    str(browser),
                    "--headless=new",
                    "--disable-gpu-sandbox",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=1",
                    "--window-size=1440,900",
                    "--virtual-time-budget=5000",
                    f"--user-data-dir={prof_dir}",
                    f"--screenshot={raw_png}",
                    url,
                ]
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
                if not raw_png.is_file():
                    raise RuntimeError(f"Screenshot missing for {route}")
                # Save crisp high-quality JPEG (~120-200 KB each) for fast loading in both offline guide & GitHub Pages
                im = Image.open(raw_png).convert("RGB")
                static_out = STATIC_GUIDE_IMG / out_name
                docs_out = DOCS_GUIDE_IMG / out_name
                im.save(static_out, format="JPEG", quality=92, optimize=True)
                shutil.copy2(static_out, docs_out)
                print(f"CAPTURED: {out_name} ({im.size}, {static_out.stat().st_size // 1024} KB)", flush=True)
    finally:
        server.should_exit = True
        th.join(timeout=5)


if __name__ == "__main__":
    main()
