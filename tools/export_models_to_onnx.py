"""Export all 4 PyTorch upscaler models to ONNX and fetch/verify lama_fp32.onnx."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import requests
import torch
from spandrel import ModelLoader

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = REPO_ROOT / "models"

UPSCALERS = [
    ("4x-UltraSharp.pth", "4x-UltraSharp.onnx"),
    ("RealESRGAN_x4plus.pth", "RealESRGAN_x4plus.onnx"),
    ("RealESRGAN_x4plus_anime_6B.pth", "RealESRGAN_x4plus_anime_6B.onnx"),
    ("realesr-general-x4v3.pth", "realesr-general-x4v3.onnx"),
]

LAMA_ONNX_URL = "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx"
LAMA_ONNX_PATH = MODELS_DIR / "lama_fp32.onnx"


def export_upscalers():
    loader = ModelLoader(device=torch.device("cpu"))
    dummy = torch.rand(1, 3, 64, 64, dtype=torch.float32)

    for pth_name, onnx_name in UPSCALERS:
        pth_path = MODELS_DIR / pth_name
        onnx_path = MODELS_DIR / onnx_name
        if not pth_path.is_file():
            raise FileNotFoundError(f"Missing {pth_path}")

        print(f"=== Exporting {pth_name} -> {onnx_name} ===", flush=True)
        loaded = loader.load_from_file(str(pth_path))
        model = loaded.model.eval().float()

        with torch.inference_mode():
            pt_out = model(dummy).numpy()

        torch.onnx.export(
            model,
            dummy,
            str(onnx_path),
            export_params=True,
            opset_version=17,
            do_constant_folding=True,
            input_names=["input"],
            output_names=["output"],
            dynamic_axes={
                "input": {2: "height", 3: "width"},
                "output": {2: "out_height", 3: "out_width"},
            },
        )

        # Verify on DirectML GPU + compare output against PyTorch
        providers = ["DmlExecutionProvider", "CPUExecutionProvider"]
        sess = ort.InferenceSession(str(onnx_path), providers=providers)
        t0 = time.time()
        ort_out = sess.run(None, {"input": dummy.numpy()})[0]
        dt = time.time() - t0
        max_diff = float(np.abs(pt_out - ort_out).max()) * 255.0
        size_mb = onnx_path.stat().st_size / (1024 * 1024)
        print(
            f"  OK: {onnx_name} ({size_mb:.1f} MB) | providers={sess.get_providers()} | "
            f"shape={ort_out.shape} | max_diff_255={max_diff:.4f} | time={dt:.3f}s",
            flush=True,
        )
        assert max_diff < 1.5, f"Too large diff {max_diff} for {onnx_name}"


def download_and_verify_lama_onnx():
    if not LAMA_ONNX_PATH.is_file() or LAMA_ONNX_PATH.stat().st_size < 180 * 1024 * 1024:
        print(f"=== Downloading {LAMA_ONNX_URL} ===", flush=True)
        tmp = LAMA_ONNX_PATH.with_suffix(".onnx.tmp")
        r = requests.get(LAMA_ONNX_URL, stream=True, timeout=120)
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
        if LAMA_ONNX_PATH.exists():
            LAMA_ONNX_PATH.unlink()
        tmp.rename(LAMA_ONNX_PATH)
        print(f"  Saved {LAMA_ONNX_PATH.name} ({LAMA_ONNX_PATH.stat().st_size / 1024 / 1024:.1f} MB)", flush=True)

    for prov in (["DmlExecutionProvider", "CPUExecutionProvider"], ["CPUExecutionProvider"]):
        print(f"=== Testing lama_fp32.onnx with {prov} ===", flush=True)
        try:
            so = ort.SessionOptions()
            so.intra_op_num_threads = max(1, os.cpu_count() or 4)
            sess = ort.InferenceSession(str(LAMA_ONNX_PATH), sess_options=so, providers=prov)
            inputs = [(i.name, i.shape, i.type) for i in sess.get_inputs()]
            outputs = [(o.name, o.shape, o.type) for o in sess.get_outputs()]
            print(f"  active={sess.get_providers()} inputs={inputs} outputs={outputs}", flush=True)

            img = np.full((1, 3, 512, 512), 0.7, dtype=np.float32)
            img[:, :, 420:500, 420:500] = np.array([1.0, 0.0, 1.0], dtype=np.float32)[:, None, None]
            msk = np.zeros((1, 1, 512, 512), dtype=np.float32)
            msk[:, :, 415:505, 415:505] = 1.0
            feed = {sess.get_inputs()[0].name: img, sess.get_inputs()[1].name: msk}
            t0 = time.time()
            out = sess.run(None, feed)[0]
            dt = time.time() - t0
            patch_mean = out[0, :, 430:490, 430:490].mean(axis=(1, 2))
            print(
                f"  RUN OK in {dt:.3f}s | out.shape={out.shape} | min={out.min():.2f} max={out.max():.2f} | "
                f"patch_mean={np.round(patch_mean, 2)}",
                flush=True,
            )
        except Exception as exc:
            print(f"  FAILED with {prov}: {exc}", flush=True)


if __name__ == "__main__":
    print("Available ORT providers:", ort.get_available_providers(), flush=True)
    export_upscalers()
    download_and_verify_lama_onnx()
