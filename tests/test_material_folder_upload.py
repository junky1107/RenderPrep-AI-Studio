import io
import json
import sys
import tempfile
import unittest
import uuid
import asyncio
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app import main as main_module  # noqa: E402


def _image_bytes(color, image_format="JPEG"):
    output = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format=image_format)
    return output.getvalue()


def _request_files(entries):
    files = []
    relative_paths = []
    for relative_path, image_data in entries:
        files.append(("files", (Path(relative_path).name, image_data, "image/jpeg")))
        relative_paths.append(relative_path.replace("\\", "/"))
    return files, relative_paths


def _multipart_body(fields, files):
    boundary = "----upgrade4k-" + uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode(),
            str(value).encode("utf-8"),
            b"\r\n",
        ])
    for field_name, (filename, content, content_type) in files:
        chunks.extend([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n".encode(),
            content,
            b"\r\n",
        ])
    chunks.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(chunks)


def _asgi_post(path, fields, files):
    boundary, body = _multipart_body(fields, files)
    messages = []
    response_messages = []

    async def receive():
        if messages:
            return messages.pop(0)
        return {"type": "http.disconnect"}

    async def send(message):
        response_messages.append(message)

    messages.append({"type": "http.request", "body": body, "more_body": False})
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"127.0.0.1:7860"),
            (b"origin", b"http://127.0.0.1:7860"),
            (b"content-type", f"multipart/form-data; boundary={boundary}".encode("ascii")),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        "server": ("127.0.0.1", 7860),
        "client": ("127.0.0.1", 12345),
    }
    asyncio.run(main_module.app(scope, receive, send))
    start = next(message for message in response_messages if message["type"] == "http.response.start")
    payload = b"".join(message.get("body", b"") for message in response_messages if message["type"] == "http.response.body")
    return start["status"], payload


class _EmptyMaterialRepository:
    def get(self, material_id):
        return None


class MaterialFolderUploadTests(unittest.TestCase):
    def test_browser_folder_selection_scans_the_selected_tree(self):
        entries = [
            ("sample/21006/21006-bitmap-fullresolution.jpg", _image_bytes((120, 75, 40))),
            ("sample/21006/Bump-NWG.jpg", _image_bytes((100, 100, 100))),
            ("sample/21386/21386-fullresolution.jpg", _image_bytes((80, 120, 65))),
            ("sample/21386/21386-normal.png", _image_bytes((128, 128, 255), "PNG")),
            ("sample/21386/Bump EV.jpg", _image_bytes((100, 100, 100))),
            ("sample/21387/21387-fullresolution.jpg", _image_bytes((150, 100, 60))),
            ("sample/21387/21387-normal.png", _image_bytes((128, 128, 255), "PNG")),
            ("sample/21387/Bump EV.jpg", _image_bytes((100, 100, 100))),
            ("sample/MELAMINE S6/21334-fullresolution.jpg", _image_bytes((110, 90, 60))),
        ]
        files, relative_paths = _request_files(entries)

        with tempfile.TemporaryDirectory() as temporary_directory:
            data_dir = Path(temporary_directory) / "data"
            with patch.object(main_module, "DATA_DIR", data_dir, create=True), patch.object(
                main_module, "get_material_document_repository", return_value=_EmptyMaterialRepository()
            ):
                status, payload = _asgi_post(
                    "/api/material/scan-browser-folder",
                    {
                        "folder_name": "sample",
                        "relative_paths_json": json.dumps(relative_paths),
                    },
                    files,
                )
            self.assertEqual(status, 200, payload.decode("utf-8"))
            result = json.loads(payload)
            self.assertEqual({item["display_code"] for item in result["materials"]}, {"21006", "21386", "21387"})
            for material in result["materials"]:
                for key in ("base_color", "bump", "normal"):
                    path = material.get(key, {}).get("path")
                    if path:
                        self.assertTrue(Path(path).is_file(), path)

    def test_browser_folder_upload_rejects_path_traversal(self):
        files = [("files", ("escape.png", _image_bytes((100, 80, 60), "PNG"), "image/png"))]
        status, payload = _asgi_post(
            "/api/material/scan-browser-folder",
            {
                "folder_name": "sample",
                "relative_paths_json": json.dumps(["sample/../../escape.png"]),
            },
            files,
        )
        self.assertEqual(status, 400, payload.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
