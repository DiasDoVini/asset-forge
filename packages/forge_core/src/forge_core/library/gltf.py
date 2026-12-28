"""A glTF model with separate buffers and textures -> one self-contained GLB, without touching the content (materials,
skeletons and animations stay as the author made them)."""
from __future__ import annotations

import base64
import json
import struct
from pathlib import Path
from urllib.parse import unquote

from ..i18n import tr

_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _data(uri: str, folder: Path) -> tuple[bytes, str]:
    if uri.startswith("data:"):
        head, _, body = uri.partition(",")
        return base64.b64decode(body), head[5:].split(";")[0]
    path = (folder / unquote(uri)).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(tr("the model points to a file that is not there: {name}", name=uri[:120]))
    return path.read_bytes(), _MIME.get(path.suffix.lower(), "application/octet-stream")


def pack(src: Path, dest: Path) -> Path:
    doc = json.loads(src.read_text(encoding="utf-8"))
    if "KHR_draco_mesh_compression" in (doc.get("extensionsRequired") or []):
        raise ValueError(tr("this model uses Draco compression, which is not supported yet"))
    blob = bytearray()
    starts = []
    for b in doc.get("buffers") or []:
        blob += b"\0" * (-len(blob) % 4)
        starts.append(len(blob))
        blob += _data(b["uri"], src.parent)[0]
    views = doc.setdefault("bufferViews", [])
    for v in views:
        v["byteOffset"] = v.get("byteOffset", 0) + starts[v.get("buffer", 0)]
        v["buffer"] = 0
    for im in doc.get("images") or []:
        if "uri" not in im:
            continue
        data, mime = _data(im.pop("uri"), src.parent)
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        im.update(bufferView=len(views) - 1, mimeType=mime)
        blob += data
    blob += b"\0" * (-len(blob) % 4)
    doc["buffers"] = [{"byteLength": len(blob)}] if blob else []
    if not views:
        del doc["bufferViews"]
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    body = struct.pack("<I4s", len(head), b"JSON") + head + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob)
    dest.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)
    return dest
