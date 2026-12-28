"""The sources of the asset library, played by a server on this computer: nothing is downloaded from the internet.

The answers have the shape of the real ones (recorded and trimmed by hand); the files are drawn here, so their sizes and
hashes are filled in. Paths are /<host>/<path>, as FORGE_LIBRARY_MIRROR asks. Also runs by itself, to try the UI:
    python library_mock.py 8795
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import numpy as np
from PIL import Image


def png(color=(150, 80, 60), size=(64, 64), fmt="PNG", noise=20) -> bytes:
    rng = np.random.default_rng(sum(color))
    px = np.clip(np.array(color)[None, None] + rng.integers(-noise, noise + 1, (size[1], size[0], 1)), 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(px).save(buf, fmt)
    return buf.getvalue()


def cube_gltf(texture: str, bin_name: str) -> tuple[bytes, bytes]:
    """A 1 m cube with UVs: (.gltf, .bin)."""
    pos, uv, idx = [], [], []
    for axis in range(3):
        for s in (-1, 1):
            n = len(pos)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = [0.0, 0.0, 0.0]
                p[axis], p[(axis + 1) % 3], p[(axis + 2) % 3] = s / 2, a / 2 * s, b / 2
                pos.append(p)
                uv.append([(a + 1) / 2, (b + 1) / 2])
            idx += [n, n + 1, n + 2, n, n + 2, n + 3]
    parts = [np.array(idx, np.uint16).tobytes(), np.array(pos, np.float32).tobytes(), np.array(uv, np.float32).tobytes()]
    blob, views = b"", []
    for x in parts:
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(x)})
        blob += x
    doc = {"asset": {"version": "2.0", "generator": "test"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "cube"}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 1, "TEXCOORD_0": 2}, "indices": 0, "material": 0}]}],
           "materials": [{"name": "painted", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0}}],
           "textures": [{"source": 0}], "images": [{"uri": texture}], "buffers": [{"uri": bin_name, "byteLength": len(blob)}], "bufferViews": views,
           "accessors": [{"bufferView": 0, "componentType": 5123, "count": 36, "type": "SCALAR"},
                         {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC3", "min": [-.5] * 3, "max": [.5] * 3},
                         {"bufferView": 2, "componentType": 5126, "count": 24, "type": "VEC2"}]}
    return json.dumps(doc).encode(), blob


def sky_hdr(w=64, h=32) -> bytes:
    """A gradient sky in Radiance RGBE with run-length rows, the way the real files are."""
    out = bytearray(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n" + f"-Y {h} +X {w}\n".encode())
    for y in range(h):
        out += struct.pack(">BBH", 2, 2, w)
        for c in (int(90 + y * 3), int(120 + y * 2), 220 - y * 3):
            out += bytes([128 + w, c])                          # a run
        out += bytes([w]) + bytes([129] * w)                    # literal values
    return bytes(out)


def zipped(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def material_zip(name: str, color=(80, 130, 50)) -> bytes:
    return zipped({f"{name}.png": png(color), f"{name}_1K-JPG_Color.jpg": png(color, fmt="JPEG"), f"{name}_1K-JPG_NormalGL.jpg": png((128, 128, 255), fmt="JPEG", noise=0),
                   f"{name}_1K-JPG_NormalDX.jpg": png((128, 128, 255), fmt="JPEG", noise=0), f"{name}_1K-JPG_Roughness.jpg": png((200, 200, 200), fmt="JPEG"),
                   f"{name}_1K-JPG_AmbientOcclusion.jpg": png((230, 230, 230), fmt="JPEG"), f"{name}_1K-JPG_Displacement.jpg": png((120, 120, 120), fmt="JPEG"),
                   f"{name}_1K-JPG.usdc": b"x", f"{name}_1K-JPG.mtlx": b"x"})


KIT_LICENSE = (b"KayKit : Dungeon Pack Remastered (1.0)\n\nCreated/distributed by Kay Lousberg (www.kaylousberg.com)\n\n"
               b"License: (Creative Commons Zero, CC0)\nhttp://creativecommons.org/publicdomain/zero/1.0/\n")
KENNEY_LICENSE = (b"\n\tFurniture Kit (2.0)\n\n\tCreated/distributed by Kenney (www.kenney.nl)\n\n\tLicense: (Creative Commons Zero, CC0)\n"
                  b"\thttp://creativecommons.org/publicdomain/zero/1.0/\n")
DL = "https://dl.polyhaven.org/file/ph-assets"
CDN = "https://cdn.polyhaven.com/asset_img/thumbs"


class Mock:
    """`files` by "/host/path"; `hits` counts the requests; `broken` makes a host answer 503."""

    def __init__(self) -> None:
        self.hits: list[str] = []
        self.ranges: list[str] = []
        self.broken: set[str] = set()
        self.cut: dict[str, int] = {}           # path -> bytes sent before the connection drops, once
        self.slow = 0.0
        f: dict[str, bytes] = {}
        gltf, blob = cube_gltf("textures/Barrel_01_diff_1k.jpg", "Barrel_01.bin")
        f["/Models/gltf/1k/Barrel_01/Barrel_01_1k.gltf"], f["/Models/gltf/1k/Barrel_01/Barrel_01.bin"] = gltf, blob
        f["/Models/jpg/1k/Barrel_01/Barrel_01_diff_1k.jpg"] = png((170, 50, 40), fmt="JPEG")
        for m, c in (("diffuse", (150, 80, 60)), ("nor_gl", (128, 128, 255)), ("rough", (190,) * 3), ("ao", (235,) * 3), ("disp", (120,) * 3)):
            f[f"/Textures/jpg/1k/brick_wall_001/brick_wall_001_{m}_1k.jpg"] = png(c, fmt="JPEG", noise=0 if m == "nor_gl" else 25)
        f["/HDRIs/hdr/1k/clear_sky_1k.hdr"] = sky_hdr()
        self.files = {f"/dl.polyhaven.org/file/ph-assets{k}": v for k, v in f.items()}
        self.files["/acg-download.struffelproductions.com/file/Grass005_1K-JPG.zip"] = material_zip("Grass005")
        self.files["/acg-download.struffelproductions.com/file/EveningSkyHDRI049B_1K.zip"] = zipped(
            {"EveningSkyHDRI049B_1K_HDR.exr": b"\x76\x2f\x31\x01 not a real one", "EveningSkyHDRI049B_1K_TONEMAPPED.jpg": png((200, 140, 90), (128, 64), "JPEG")})
        self.files["/dl.polyhaven.org/big.bin"] = bytes(range(256)) * 4096
        for name, c in (("Barrel_01", (170, 50, 40)), ("brick_wall_001", (150, 80, 60)), ("clear_sky", (110, 160, 220))):
            self.files[f"/cdn.polyhaven.com/asset_img/thumbs/{name}.png"] = png(c, (256, 256))
        for name, c in (("Grass005", (80, 130, 50)), ("EveningSkyHDRI049B", (200, 140, 90))):
            self.files[f"/acg-media.struffelproductions.com/file/ambientCG-Web/media/thumbnail/256-PNG/{name}.png"] = png(c, (256, 256))
        gltf, blob = cube_gltf("dungeon_texture.png", "chest.bin")
        kit = "addons/kaykit_dungeon_remastered/Assets/gltf"
        self.kit = {f"{kit}/chest.gltf": gltf, f"{kit}/chest.bin": blob, f"{kit}/barrel_large.gltf": gltf.replace(b"chest.bin", b"barrel_large.bin"),
                    f"{kit}/barrel_large.bin": blob, f"{kit}/dungeon_texture.png": png((90, 90, 120)), "LICENSE.txt": KIT_LICENSE,
                    "addons/kaykit_dungeon_remastered/Assets/fbx/chest.fbx": b"fbx", "Samples/dungeon.png": png((90, 90, 120), (320, 180))}

    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def _file(self, path: str) -> dict:
        data = self.files[f"/dl.polyhaven.org/file/ph-assets{path}"]
        return {"url": DL + path, "size": len(data), "md5": hashlib.md5(data).hexdigest()}

    def answer(self, host: str, path: str, q: dict[str, str]):
        if host == "api.polyhaven.com":
            return self._polyhaven(path, q)
        if host == "ambientcg.com":
            if path == "/get":
                return "redirect", f"https://acg-download.struffelproductions.com/file/{q['file']}"
            return self._ambientcg(q)
        if host == "api.github.com":
            # GitHub answers for every pack; here only the dungeon has files
            tree = self.kit if "Dungeon" in path else {}
            return {"truncated": False, "tree": [{"path": p, "type": "blob", "size": len(d), "sha": hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()}
                                                 for p, d in tree.items()]}
        if host == "raw.githubusercontent.com":
            return self.kit.get(unquote(path).split("/", 4)[4])
        return self.files.get(f"/{host}{unquote(path)}")

    def _polyhaven(self, path: str, q: dict[str, str]):
        lists = {"models": {"Barrel_01": {"type": 2, "name": "Barrel_01", "categories": ["industrial", "containers"], "authors": {"Jorge Camacho": "All"},
                                          "polycount": 2682, "dimensions": [563.03, 563.03, 880.0], "tags": ["barrel", "oil", "metal"], "description": "Worn red oil drum.",
                                          "download_count": 62567, "thumbnail_url": f"{CDN}/Barrel_01.png?width=256&height=256"}},
                 "textures": {"brick_wall_001": {"type": 1, "name": "Brick Wall 001", "categories": ["brick", "wall", "collection: hidden_alley"],
                                                 "authors": {"Rob Tuytel": "Processing", "Dimitrios Savva": "Photography"}, "dimensions": [3000, 3000],
                                                 "tags": ["red", "rough"], "download_count": 900, "thumbnail_url": f"{CDN}/brick_wall_001.png?width=256"}},
                 "hdris": {"clear_sky": {"type": 0, "name": "Clear Sky", "categories": ["outdoor", "skies"], "authors": {"Greg Zaal": "All"},
                                         "tags": ["sun", "sky"], "download_count": 500, "thumbnail_url": f"{CDN}/clear_sky.png"}}}
        if path == "/assets":
            return lists[q["type"]]
        if path == "/search":
            words = {"barril": "barrel", "tijolo": "brick", "ceu": "sky"}
            w = words.get(q["q"], q["q"])
            return {"total": 1, "results": [{"slug": k, "score": 0.7} for k, v in lists[q["t"]].items() if w in json.dumps(v).lower()]}
        if path == "/files/Barrel_01":
            m = "/Models/gltf/1k/Barrel_01/Barrel_01"
            return {"blend": {}, "gltf": {"1k": {"gltf": {**self._file(f"{m}_1k.gltf"), "include": {
                "Barrel_01.bin": self._file(f"{m}.bin"), "textures/Barrel_01_diff_1k.jpg": self._file("/Models/jpg/1k/Barrel_01/Barrel_01_diff_1k.jpg")}}}}}
        if path == "/files/brick_wall_001":
            t = "/Textures/jpg/1k/brick_wall_001/brick_wall_001_"
            return {k: {"1k": {"jpg": self._file(f"{t}{m}_1k.jpg")}} for k, m in
                    (("Diffuse", "diffuse"), ("nor_gl", "nor_gl"), ("Rough", "rough"), ("AO", "ao"), ("Displacement", "disp"))}
        if path == "/files/clear_sky":
            return {"hdri": {"1k": {"hdr": self._file("/HDRIs/hdr/1k/clear_sky_1k.hdr")}}}
        return None

    def _ambientcg(self, q: dict[str, str]):
        def zip_(name: str, attr: str):
            f = f"{name}_{attr}.zip"
            return {"attributes": attr, "extension": "zip", "url": f"https://ambientcg.com/get?file={f}",
                    "size": len(self.files[f"/acg-download.struffelproductions.com/file/{f}"])}

        rows = [{"id": "Grass005", "type": "material", "title": "Grass 005", "tags": ["grass", "green", "2020"], "downloads": [
                    zip_("Grass005", "1K-JPG"), {"attributes": "16K-PNG", "extension": "zip", "url": "https://ambientcg.com/get?file=x.zip", "size": 9}]},
                {"id": "EveningSkyHDRI049B", "type": "hdri", "title": "Evening Sky HDRI 049 B", "tags": ["sky", "evening"],
                 "downloads": [zip_("EveningSkyHDRI049B", "1K")]}]
        rows = [r for r in rows if ("id" not in q or r["id"] in q["id"].split(",")) and ("type" not in q or r["type"] in q["type"].split(","))
                and all(w in json.dumps(r).lower() for w in q.get("q", "").split())]
        return {"totalResults": len(rows), "assets": rows[int(q.get("offset", 0)):][:int(q.get("limit", 100))]}

    # ---- server
    def start(self, port: int = 0) -> "Mock":
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                import time

                u = urlsplit(self.path)
                host, _, rest = u.path.lstrip("/").partition("/")
                mock.hits.append(f"/{host}/{rest}")
                got = None if host in mock.broken else mock.answer(host, f"/{rest}", {k: v[0] for k, v in parse_qs(u.query).items()})
                if host in mock.broken or got is None:
                    self.send_response(503 if host in mock.broken else 404)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                if isinstance(got, tuple):
                    self.send_response(302)
                    self.send_header("Location", got[1])
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                data = got if isinstance(got, bytes) else json.dumps(got).encode()
                start, rng = 0, self.headers.get("Range")
                if rng:
                    mock.ranges.append(rng)
                    start = int(rng.split("=")[1].rstrip("-"))
                self.send_response(206 if rng else 200)
                self.send_header("Content-Type", "application/octet-stream" if isinstance(got, bytes) else "application/json")
                self.send_header("Content-Length", str(len(data) - start))
                if rng:
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                self.end_headers()
                stop = mock.cut.pop(f"/{host}/{rest}", None)
                body = data[start:stop]
                time.sleep(mock.slow if isinstance(got, bytes) else 0)
                self.wfile.write(body)
                if stop is not None:
                    self.close_connection = True

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    m = Mock()
    m.slow = 0.4
    m.start(int(sys.argv[1]) if len(sys.argv) > 1 else 8795)
    print(m.url(), flush=True)
    threading.Event().wait()
