"""Build native RenderPrepAIStudio.exe launcher, Store visual assets, and MSIX package.

Usage:
    Upgrade4K_Portable\\python_embeded\\python.exe tools\\build_msix.py ^
        --identity-name "RenderPrepAIStudio" ^
        --publisher "CN=RenderPrepAIStudio" ^
        --version "1.0.0.0"

When submitting to Microsoft Partner Center, replace --identity-name and --publisher
with the exact Package/Identity/Name and Package/Identity/Publisher values shown
under Product Management -> Product Identity in Partner Center, then re-run this script.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
PORTABLE_ROOT = REPO_ROOT / "Upgrade4K_Portable"
PACKAGING_DIR = REPO_ROOT / "packaging" / "msix"
BUILD_STAGE = REPO_ROOT / "build" / "msix_stage"
DIST_DIR = REPO_ROOT / "dist"

ONNX_MODELS = [
    "4x-UltraSharp.onnx",
    "RealESRGAN_x4plus.onnx",
    "RealESRGAN_x4plus_anime_6B.onnx",
    "realesr-general-x4v3.onnx",
    "lama_fp32.onnx",
]

CS_LAUNCHER_SOURCE = r"""using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("RenderPrep AI Studio")]
[assembly: AssemblyDescription("Offline 4K/8K AI Upscaler, Smart Eraser & 3D Material Studio")]
[assembly: AssemblyCompany("Mikan 888")]
[assembly: AssemblyProduct("RenderPrep AI Studio")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace RenderPrepLauncher {
    internal static class Program {
        [STAThread]
        private static int Main(string[] args) {
            try {
                string baseDir = AppDomain.CurrentDomain.BaseDirectory;
                string pythonw = Path.Combine(baseDir, "python_embeded", "pythonw.exe");
                if (!File.Exists(pythonw)) {
                    MessageBox.Show(
                        "Missing runtime file:\n" + pythonw,
                        "RenderPrep AI Studio",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                var psi = new ProcessStartInfo();
                psi.FileName = pythonw;
                psi.Arguments = "-m app.desktop_launcher";
                psi.WorkingDirectory = baseDir;
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.EnvironmentVariables["PYTHONPATH"] = baseDir;

                Process.Start(psi);
                return 0;
            } catch (Exception ex) {
                MessageBox.Show(
                    "Unable to launch RenderPrep AI Studio:\n" + ex.Message,
                    "RenderPrep AI Studio",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
"""


def draw_brand_icon(size: int, pad_ratio: float = 0.08, bg_rounded: bool = True) -> Image.Image:
    """Render high-resolution supersampled cyan-violet cube icon for RenderPrep AI Studio."""
    ss = max(256, size * 4)
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Diagonal gradient from cyan (#06b6d4) to violet (#8b5cf6)
    pad = int(ss * pad_ratio)
    box_w = ss - pad * 2
    grad = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(grad)
    for y in range(pad, ss - pad):
        t = (y - pad) / max(1, box_w - 1)
        r = int(6 + (139 - 6) * t)
        g = int(182 + (92 - 182) * t)
        b = int(212 + (246 - 212) * t)
        g_draw.line([(pad, y), (ss - pad, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (ss, ss), 0)
    m_draw = ImageDraw.Draw(mask)
    radius = int(box_w * 0.24) if bg_rounded else 0
    m_draw.rounded_rectangle([pad, pad, ss - pad, ss - pad], radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    # Crisp isometric cube in white
    cx, cy = ss / 2.0, ss / 2.0
    r_hex = box_w * 0.34
    dx = r_hex * 0.866
    dy = r_hex * 0.5
    top = (cx, cy - r_hex)
    tr = (cx + dx, cy - dy)
    br = (cx + dx, cy + dy)
    bot = (cx, cy + r_hex)
    bl = (cx - dx, cy + dy)
    tl = (cx - dx, cy - dy)
    center = (cx, cy)

    stroke = max(4, int(round(ss * 0.062)))
    outline = [top, tr, br, bot, bl, tl, top]
    draw.line(outline, fill=(255, 255, 255, 255), width=stroke, joint="curve")
    draw.line([tl, center, tr], fill=(255, 255, 255, 255), width=stroke, joint="curve")
    draw.line([center, bot], fill=(255, 255, 255, 255), width=stroke)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_store_assets(assets_dir: Path, ico_path: Path) -> None:
    assets_dir.mkdir(parents=True, exist_ok=True)
    ico_base = draw_brand_icon(256, pad_ratio=0.06, bg_rounded=True)
    ico_base.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    draw_brand_icon(50, pad_ratio=0.08).save(assets_dir / "StoreLogo.png")
    draw_brand_icon(44, pad_ratio=0.08).save(assets_dir / "Square44x44Logo.png")
    draw_brand_icon(44, pad_ratio=0.04).save(
        assets_dir / "Square44x44Logo.targetsize-44_altform-unplated.png"
    )
    draw_brand_icon(256, pad_ratio=0.04).save(
        assets_dir / "Square44x44Logo.targetsize-256_altform-unplated.png"
    )
    draw_brand_icon(150, pad_ratio=0.14).save(assets_dir / "Square150x150Logo.png")

    def _wide_banner(w: int, h: int) -> Image.Image:
        canvas = Image.new("RGBA", (w, h), (10, 13, 20, 255))
        icon_sz = int(h * 0.62)
        ic = draw_brand_icon(icon_sz, pad_ratio=0.05)
        canvas.alpha_composite(ic, ((w - icon_sz) // 2, (h - icon_sz) // 2))
        return canvas

    _wide_banner(310, 150).save(assets_dir / "Wide310x150Logo.png")
    _wide_banner(620, 300).save(assets_dir / "SplashScreen.png")


def find_csc() -> Path:
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework64\v3.5\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    raise FileNotFoundError("Windows C# compiler (csc.exe) not found.")


def find_makeappx() -> Path:
    kits_root = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    if kits_root.is_dir():
        matches = sorted(kits_root.rglob("x64/makeappx.exe"), reverse=True)
        if matches:
            return matches[0]
    found = shutil.which("makeappx.exe")
    if found:
        return Path(found)
    raise FileNotFoundError("Windows SDK makeappx.exe not found.")


def compile_native_exe(out_exe: Path, ico_path: Path) -> None:
    PACKAGING_DIR.mkdir(parents=True, exist_ok=True)
    cs_path = PACKAGING_DIR / "RenderPrepLauncher.cs"
    cs_path.write_text(CS_LAUNCHER_SOURCE, encoding="utf-8")
    csc = find_csc()
    cmd = [
        str(csc),
        "/nologo",
        "/optimize+",
        "/target:winexe",
        f"/win32icon:{ico_path}",
        f"/out:{out_exe}",
        "/r:System.Windows.Forms.dll",
        str(cs_path),
    ]
    subprocess.run(cmd, check=True)
    print(f"Compiled native launcher: {out_exe} ({out_exe.stat().st_size} bytes)", flush=True)


def write_appx_manifest(
    dest: Path,
    identity_name: str,
    publisher: str,
    publisher_display_name: str,
    version: str,
) -> None:
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">

  <Identity
    Name="{identity_name}"
    Publisher="{publisher}"
    Version="{version}"
    ProcessorArchitecture="x64" />

  <Properties>
    <DisplayName>RenderPrep AI Studio</DisplayName>
    <PublisherDisplayName>{publisher_display_name}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>

  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>

  <Resources>
    <Resource Language="en-us" />
    <Resource Language="vi-vn" />
  </Resources>

  <Applications>
    <Application
      Id="RenderPrepAIStudio"
      Executable="RenderPrepAIStudio.exe"
      EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements
        DisplayName="RenderPrep AI Studio"
        Description="Offline 4K/8K AI Upscaler, Smart Object Eraser and 3D Material Studio"
        BackgroundColor="#0a0d14"
        Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" />
        <uap:SplashScreen Image="Assets\\SplashScreen.png" BackgroundColor="#0a0d14" />
      </uap:VisualElements>
    </Application>
  </Applications>

  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""
    dest.write_text(manifest, encoding="utf-8")


def _ignore_pycache(_dir, names):
    return [n for n in names if n == "__pycache__" or n.endswith(".pyc")]


def build_msix(identity_name: str, publisher: str, publisher_display_name: str, version: str) -> Path:
    PACKAGING_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    ico_path = PACKAGING_DIR / "RenderPrepAIStudio.ico"
    assets_src = PACKAGING_DIR / "Assets"
    exe_src = PACKAGING_DIR / "RenderPrepAIStudio.exe"

    print("1/4 Generating Store icons & visual assets...", flush=True)
    generate_store_assets(assets_src, ico_path)

    print("2/4 Compiling native RenderPrepAIStudio.exe...", flush=True)
    compile_native_exe(exe_src, ico_path)
    # Also place native EXE in Upgrade4K_Portable for 1-click launch!
    shutil.copy2(exe_src, PORTABLE_ROOT / "RenderPrepAIStudio.exe")

    print("3/4 Staging clean MSIX payload...", flush=True)
    if BUILD_STAGE.exists():
        shutil.rmtree(BUILD_STAGE)
    BUILD_STAGE.mkdir(parents=True)

    write_appx_manifest(BUILD_STAGE / "AppxManifest.xml", identity_name, publisher, publisher_display_name, version)
    write_appx_manifest(PACKAGING_DIR / "AppxManifest.xml", identity_name, publisher, publisher_display_name, version)
    shutil.copytree(assets_src, BUILD_STAGE / "Assets")
    shutil.copy2(exe_src, BUILD_STAGE / "RenderPrepAIStudio.exe")
    shutil.copy2(REPO_ROOT / "THIRD_PARTY_NOTICES.txt", BUILD_STAGE / "THIRD_PARTY_NOTICES.txt")

    shutil.copytree(REPO_ROOT / "app", BUILD_STAGE / "app", ignore=_ignore_pycache)
    shutil.copytree(PORTABLE_ROOT / "tools", BUILD_STAGE / "tools", ignore=_ignore_pycache)
    shutil.copytree(PORTABLE_ROOT / "python_embeded", BUILD_STAGE / "python_embeded", ignore=_ignore_pycache)
    shutil.copytree(PORTABLE_ROOT / "render_runtime", BUILD_STAGE / "render_runtime", ignore=_ignore_pycache)

    models_dest = BUILD_STAGE / "models"
    models_dest.mkdir(parents=True)
    for model_name in ONNX_MODELS:
        src_m = REPO_ROOT / "models" / model_name
        if not src_m.is_file():
            raise FileNotFoundError(f"Missing required ONNX model: {src_m}")
        shutil.copy2(src_m, models_dest / model_name)

    print("4/4 Packing .msix with Windows SDK makeappx.exe...", flush=True)
    makeappx = find_makeappx()
    msix_out = DIST_DIR / f"RenderPrepAIStudio_{version}_x64.msix"
    subprocess.run(
        [str(makeappx), "pack", "/d", str(BUILD_STAGE), "/p", str(msix_out), "/o"],
        check=True,
    )
    size_mb = msix_out.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Built {msix_out} ({size_mb:.1f} MB)", flush=True)
    return msix_out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--identity-name", default="Mikan888.RenderPrepAIStudio")
    parser.add_argument("--publisher", default="CN=FEE1924B-DC60-4264-9EB7-4A6B1C6430D8")
    parser.add_argument("--publisher-display-name", default="Mikan 888")
    parser.add_argument("--version", default="1.0.0.0")
    args = parser.parse_args()
    build_msix(args.identity_name, args.publisher, args.publisher_display_name, args.version)
