import hashlib
import io
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image
import requests
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
PORTABLE_ROOT = REPO_ROOT / "Upgrade4K_Portable"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import config as app_config  # noqa: E402
from app import main as app_main  # noqa: E402
from app.inpainter import (  # noqa: E402
    _compute_roi_boxes,
    build_corner_mask,
    build_rect_mask,
    get_inpainter,
    normalize_mask_array,
)


def _make_scene_with_corner_watermark(width: int = 800, height: int = 600) -> Image.Image:
    """Create a synthetic image with a clean geometric corner + bright watermark in bottom-right."""
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    y_grad = np.linspace(190, 225, height, dtype=np.float32)[:, None]
    x_grad = np.linspace(170, 210, width, dtype=np.float32)[None, :]
    arr[:, :, 0] = np.clip(y_grad * 0.9, 0, 255).astype(np.uint8)
    arr[:, :, 1] = np.clip((y_grad + x_grad) * 0.5, 0, 255).astype(np.uint8)
    arr[:, :, 2] = np.clip(x_grad, 0, 255).astype(np.uint8)
    arr[480:height, :] = [145, 110, 82]
    arr[height - 55 : height - 15, width - 80 : width - 15] = [255, 20, 220]
    return Image.fromarray(arr, mode="RGB")


def _pil_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class InpaintStudioTests(unittest.TestCase):
    def test_build_corner_mask_positions_and_shapes(self):
        for corner in ("top-left", "top-right", "bottom-left", "bottom-right"):
            mask = build_corner_mask(400, 300, corner=corner, width_pct=15, height_pct=20, shape="rect")
            self.assertEqual(mask.shape, (300, 400))
            self.assertGreater(np.count_nonzero(mask), 0)
            if corner == "top-left":
                self.assertEqual(mask[5, 5], 255)
                self.assertEqual(mask[295, 395], 0)
            elif corner == "top-right":
                self.assertEqual(mask[5, 395], 255)
                self.assertEqual(mask[295, 5], 0)
            elif corner == "bottom-left":
                self.assertEqual(mask[295, 5], 255)
                self.assertEqual(mask[5, 395], 0)
            else:
                self.assertEqual(mask[295, 395], 255)
                self.assertEqual(mask[5, 5], 0)

        ellipse_mask = build_corner_mask(400, 300, corner="bottom-right", width_pct=20, height_pct=20, shape="ellipse")
        self.assertGreater(np.count_nonzero(ellipse_mask), 0)
        self.assertEqual(ellipse_mask[299, 399], 0)

        rect_mask = build_rect_mask(400, 300, x_pct=25, y_pct=20, w_pct=30, h_pct=25, shape="rect")
        self.assertEqual(rect_mask[90, 150], 255)
        self.assertEqual(rect_mask[10, 10], 0)

    def test_compute_roi_boxes_splits_distant_masks_and_merges_close_ones(self):
        distant = np.zeros((2000, 3000), dtype=np.uint8)
        distant[10:60, 10:60] = 255
        distant[1930:1990, 2920:2990] = 255
        boxes = _compute_roi_boxes(distant, crop_margin=128, min_roi_size=512)
        self.assertEqual(len(boxes), 2)

        close = np.zeros((800, 800), dtype=np.uint8)
        close[300:340, 300:340] = 255
        close[360:400, 360:400] = 255
        merged_boxes = _compute_roi_boxes(close, crop_margin=128, min_roi_size=512)
        self.assertEqual(len(merged_boxes), 1)

    def test_normalize_mask_array_accepts_rgba_strokes(self):
        rgba = np.zeros((120, 160, 4), dtype=np.uint8)
        rgba[20:50, 30:70] = [244, 63, 94, 255]
        mask = normalize_mask_array(Image.fromarray(rgba, mode="RGBA"), (160, 120))
        self.assertEqual(mask.shape, (120, 160))
        self.assertEqual(mask[35, 50], 255)
        self.assertEqual(mask[5, 5], 0)

    def test_big_lama_and_opencv_inpaint_erase_watermark_and_preserve_outside(self):
        scene = _make_scene_with_corner_watermark(800, 600)
        scene_np = np.array(scene)
        mask = build_corner_mask(800, 600, corner="bottom-right", width_pct=12, height_pct=12)

        eng = get_inpainter()

        lama_res = eng.inpaint(scene, mask, engine="lama", mask_dilate=6, feather_px=4, allow_fallback=False)
        self.assertEqual(lama_res["engine_used"], "lama")
        self.assertEqual(lama_res["output_size"], [800, 600])
        lama_np = np.array(lama_res["image"])
        self.assertEqual(int(np.abs(lama_np[:350, :450].astype(int) - scene_np[:350, :450].astype(int)).max()), 0)
        reconstructed_patch = lama_np[550:580, 725:780].mean(axis=(0, 1))
        self.assertLess(abs(float(reconstructed_patch[0]) - 145.0), 30.0)
        self.assertLess(abs(float(reconstructed_patch[1]) - 110.0), 30.0)
        self.assertLess(abs(float(reconstructed_patch[2]) - 82.0), 30.0)

        cv_res = eng.inpaint(scene, mask, engine="opencv", mask_dilate=6, feather_px=4)
        self.assertEqual(cv_res["engine_used"], "opencv")
        cv_np = np.array(cv_res["image"])
        self.assertEqual(int(np.abs(cv_np[:350, :450].astype(int) - scene_np[:350, :450].astype(int)).max()), 0)

    def test_inpaint_http_endpoints_single_and_batch(self):
        prev_out_dir = app_config.get_output_dir()
        prev_inputs_dir = app_main.INPUTS_DIR
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_root = Path(tmpdir)
            tmp_out = tmp_root / "outputs"
            tmp_in = tmp_root / "inputs"
            tmp_out.mkdir()
            tmp_in.mkdir()
            app_config.set_output_dir(str(tmp_out))
            app_main.INPUTS_DIR = tmp_in

            port = _find_free_port()
            server = uvicorn.Server(
                uvicorn.Config(app_main.app, host="127.0.0.1", port=port, log_level="warning")
            )
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()

            base_url = f"http://127.0.0.1:{port}"
            try:
                ready = False
                for _ in range(50):
                    try:
                        if requests.get(f"{base_url}/api/ping", timeout=1).status_code == 200:
                            ready = True
                            break
                    except Exception:
                        time.sleep(0.1)
                self.assertTrue(ready, "Test FastAPI server did not start in time")

                status_res = requests.get(f"{base_url}/api/inpaint/status", timeout=10)
                self.assertEqual(status_res.status_code, 200)
                self.assertTrue(status_res.json()["model"]["installed"])

                scene = _make_scene_with_corner_watermark(640, 480)
                img_bytes = _pil_to_png_bytes(scene)

                # Empty mask in brush mode returns 400
                bad_res = requests.post(
                    f"{base_url}/api/inpaint",
                    files={"file": ("sample.png", img_bytes, "image/png")},
                    data={"engine": "opencv", "mask_mode": "brush"},
                    timeout=30,
                )
                self.assertEqual(bad_res.status_code, 400)

                # Corner preset mode with Big-LaMa
                ok_res = requests.post(
                    f"{base_url}/api/inpaint",
                    files={"file": ("sample_ai.png", img_bytes, "image/png")},
                    data={
                        "engine": "lama",
                        "mask_mode": "corner",
                        "corner": "bottom-right",
                        "corner_width_pct": "14",
                        "corner_height_pct": "14",
                        "mask_dilate": "6",
                        "feather_px": "4",
                        "output_format": "png",
                    },
                    timeout=60,
                )
                self.assertEqual(ok_res.status_code, 200, ok_res.text)
                payload = ok_res.json()
                self.assertTrue(payload["success"])
                self.assertEqual(payload["engine_used"], "lama")
                self.assertEqual(payload["output_size"], [640, 480])

                dl_res = requests.get(f"{base_url}{payload['download_url']}", timeout=10)
                self.assertEqual(dl_res.status_code, 200)
                self.assertGreater(len(dl_res.content), 1000)

                # Brush mask upload mode
                brush_mask = np.zeros((480, 640, 4), dtype=np.uint8)
                brush_mask[410:475, 540:635] = [244, 63, 94, 255]
                mask_bytes = _pil_to_png_bytes(Image.fromarray(brush_mask, mode="RGBA"))
                brush_res = requests.post(
                    f"{base_url}/api/inpaint",
                    files={
                        "file": ("sample_brush.png", img_bytes, "image/png"),
                        "mask_file": ("mask.png", mask_bytes, "image/png"),
                    },
                    data={"engine": "lama", "mask_mode": "brush", "output_format": "png"},
                    timeout=60,
                )
                self.assertEqual(brush_res.status_code, 200, brush_res.text)
                self.assertEqual(brush_res.json()["engine_used"], "lama")

                # Batch with arbitrary dragged rect box + 2 images
                batch_res = requests.post(
                    f"{base_url}/api/inpaint/batch",
                    files=[
                        ("files", ("batch_a.png", img_bytes, "image/png")),
                        ("files", ("batch_b.png", img_bytes, "image/png")),
                    ],
                    data={
                        "engine": "lama",
                        "use_box": "true",
                        "box_x_pct": "84.5",
                        "box_y_pct": "85.0",
                        "box_w_pct": "15.0",
                        "box_h_pct": "14.5",
                        "output_format": "png",
                    },
                    timeout=60,
                )
                self.assertEqual(batch_res.status_code, 200, batch_res.text)
                batch_json = batch_res.json()
                self.assertEqual(batch_json["processed_count"], 2)
                self.assertEqual(batch_json["error_count"], 0)

                # Batch with pure brush mask_file (use_box=false)
                batch_brush_res = requests.post(
                    f"{base_url}/api/inpaint/batch",
                    files=[
                        ("files", ("batch_brush_a.png", img_bytes, "image/png")),
                        ("files", ("batch_brush_b.png", img_bytes, "image/png")),
                        ("mask_file", ("batch_mask.png", mask_bytes, "image/png")),
                    ],
                    data={
                        "engine": "lama",
                        "use_box": "false",
                        "output_format": "png",
                    },
                    timeout=60,
                )
                self.assertEqual(batch_brush_res.status_code, 200, batch_brush_res.text)
                batch_brush_json = batch_brush_res.json()
                self.assertEqual(batch_brush_json["processed_count"], 2)
                self.assertEqual(batch_brush_json["error_count"], 0)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                app_config.set_output_dir(str(prev_out_dir))
                app_main.INPUTS_DIR = prev_inputs_dir

    def test_portable_sync_matches_root_files_and_model(self):
        synced_paths = [
            "app/config.py",
            "app/upscaler.py",
            "app/desktop_launcher.py",
            "app/gpu_scheduler.py",
            "app/inpainter.py",
            "app/main.py",
            "app/static/index.html",
            "app/static/style.css",
            "app/static/app.js",
            "app/static/studio/inpaint-studio.js",
            "app/static/studio/i18n.js",
            "models/4x-UltraSharp.onnx",
            "models/RealESRGAN_x4plus.onnx",
            "models/RealESRGAN_x4plus_anime_6B.onnx",
            "models/realesr-general-x4v3.onnx",
            "models/lama_fp32.onnx",
        ]
        for rel in synced_paths:
            src = REPO_ROOT / rel
            dst = PORTABLE_ROOT / rel
            self.assertTrue(src.is_file(), f"Missing root file: {src}")
            self.assertTrue(dst.is_file(), f"Missing portable file: {dst}")
            self.assertEqual(
                hashlib.sha256(src.read_bytes()).hexdigest(),
                hashlib.sha256(dst.read_bytes()).hexdigest(),
                f"Portable out of sync for {rel}",
            )

    def test_onnx_directml_upscaler_runs_without_pytorch(self):
        from app.upscaler import get_upscaler

        self.assertNotIn("torch", sys.modules)
        img = Image.fromarray(np.full((96, 96, 3), 140, dtype=np.uint8), mode="RGB")
        up = get_upscaler()
        res = up.upscale(img, model_key="realesr-general-x4v3", target_mode="2x", color_mode="ycbcr")
        self.assertEqual(res["output_size"], [192, 192])
        self.assertGreaterEqual(res["color_stats"]["fidelity_percentage"], 99.0)

    def test_desktop_launcher_configuration_and_browser_detection(self):
        from app import desktop_launcher

        browser_exe = desktop_launcher.find_app_browser_executable()
        self.assertIsNotNone(browser_exe, "Expected Edge or Chrome for standalone desktop window")
        self.assertTrue(browser_exe.is_file())

        bat = (PORTABLE_ROOT / "Chay_AI_4K_Studio.bat").read_text(encoding="utf-8")
        vbs = (PORTABLE_ROOT / "Chay_An_Cua_So.vbs").read_text(encoding="utf-8")
        self.assertIn("pythonw.exe", bat)
        self.assertIn("app.desktop_launcher", bat)
        self.assertIn("app.desktop_launcher", vbs)
        self.assertNotIn("webbrowser.open", bat)

        # Regression test: uvicorn.Config must succeed when sys.stdout/sys.stderr are None (pythonw.exe)
        import uvicorn
        from app.main import app as fastapi_app

        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            sys.stdout = None
            sys.stderr = None
            desktop_launcher._setup_logging()
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            cfg = uvicorn.Config(
                fastapi_app,
                host="127.0.0.1",
                port=0,
                log_level="warning",
                log_config=None,
                use_colors=False,
                access_log=False,
            )
            self.assertIsNone(cfg.log_config)
        finally:
            sys.stdout = orig_out
            sys.stderr = orig_err


if __name__ == "__main__":
    unittest.main()
