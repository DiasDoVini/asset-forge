"""Everything the library does on the internet.

- Only https and only the hosts of the sources (HOSTS); every redirect is checked again.
- Files have a size limit, are checked against the hash the source publishes and resume where they stopped (`.part`).
- What is downloaded stays in a cache next to the projects folder: adding the same item again downloads nothing.
- Metadata is cached too, so browsing asks the sources as little as possible.

Tests and offline checks set FORGE_LIBRARY_MIRROR to a server on this machine: requests for https://host/path go to
<mirror>/host/path instead, and nothing leaves the computer.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urljoin, urlsplit

import httpx

from ..files import replace_file
from ..i18n import tr
from .model import RemoteFile

# Poly Haven's terms ask for a name of the program in every request; the others get the same one.
USER_AGENT = "AssetForge/0.1 (local game asset tool; asset library)"
MIRROR = "FORGE_LIBRARY_MIRROR"
CACHE_DIR = "FORGE_LIBRARY_DIR"
HOSTS = frozenset({
    "api.polyhaven.com", "dl.polyhaven.org", "cdn.polyhaven.com",
    "ambientcg.com", "acg-media.struffelproductions.com", "acg-download.struffelproductions.com",
    "api.github.com", "raw.githubusercontent.com", "codeload.github.com",
})
MAX_JSON = 32 << 20
MAX_THUMB = 12 << 20
MAX_FILE = 4 << 30
RESERVE = 512 << 20                 # disk space left alone
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


class LibraryError(RuntimeError):
    """A message for the person: the source did not answer, a file is wrong..."""


class Interrupted(LibraryError):
    pass


def cache_dir() -> Path:
    if os.environ.get(CACHE_DIR):
        return Path(os.environ[CACHE_DIR])
    from ..config import get_settings

    return get_settings().projects_dir.parent / "library-cache"


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def _mirror() -> str:
    m = os.environ.get(MIRROR, "").rstrip("/")
    if m and urlsplit(m).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise LibraryError(f"{MIRROR} only accepts an address of this computer")
    return m


def check(url: str) -> str:
    """The url to really ask for; LibraryError when it is not one of the sources."""
    p = urlsplit(url)
    if p.scheme != "https" or p.hostname not in HOSTS or p.username or p.port not in (None, 443):
        raise LibraryError(tr("address not allowed: {url}", url=url[:200]))
    m = _mirror()
    return f"{m}/{p.hostname}{p.path}" + (f"?{p.query}" if p.query else "") if m else url


def _client(timeout: float = 30) -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(timeout, connect=10), follow_redirects=False)


_shared: dict[int, httpx.Client] = {}


def _pooled() -> httpx.Client:
    """One client for the small requests (metadata, pictures): a grid of thumbnails reuses the same few connections."""
    with _guard:
        c = _shared.get(os.getpid())
        if c is None:
            c = _shared[os.getpid()] = _client()
        return c


class _Open:
    """GET with the redirects followed by hand, each one checked."""

    def __init__(self, client: httpx.Client, url: str, headers: dict[str, str] | None = None):
        self.client, self.url, self.headers = client, url, headers or {}

    def __enter__(self) -> httpx.Response:
        url = self.url
        for _ in range(5):
            r = self.client.send(self.client.build_request("GET", check(url), headers=self.headers), stream=True)
            if r.status_code not in (301, 302, 303, 307, 308):
                self.r = r
                return r
            target = r.headers.get("location", "")
            r.close()
            url = urljoin(url, target)
        raise LibraryError(tr("too many redirects: {url}", url=self.url[:200]))

    def __exit__(self, *_: Any) -> None:
        self.r.close()


def _read(url: str, limit: int) -> bytes:
    host = urlsplit(url).hostname
    try:
        with _Open(_pooled(), url) as r:
            if r.status_code == 404:
                raise KeyError(url)
            if r.status_code in (403, 429):
                raise LibraryError(tr("{host} is limiting the requests right now; try again in a while", host=host))
            if r.status_code >= 400:
                raise LibraryError(tr("{host} answered with error {status}", host=host, status=r.status_code))
            out = bytearray()
            for chunk in r.iter_bytes(1 << 16):
                out += chunk
                if len(out) > limit:
                    raise LibraryError(tr("the answer of {host} is larger than expected", host=host))
            return bytes(out)
    except httpx.HTTPError as e:
        raise LibraryError(tr("could not reach {host}: {error}", host=host, error=e.__class__.__name__)) from e


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_bytes(data)
    replace_file(tmp, path)


def _key(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def get_json(url: str, params: dict[str, Any] | None = None, max_age: float = 24 * 3600) -> Any:
    """JSON of a public API, from the cache while it is fresh; an old copy is better than an error."""
    if params:
        url += "?" + urlencode(params)
    path = cache_dir() / "meta" / f"{_key(url)}.json"
    with _lock(path.name):
        try:
            if time.time() - path.stat().st_mtime < max_age:
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        try:
            raw = _read(url, MAX_JSON)
            data = json.loads(raw)
        except (LibraryError, ValueError) as e:
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise e if isinstance(e, LibraryError) else LibraryError(
                    tr("the answer of {host} could not be read", host=urlsplit(url).hostname)) from None
        _write(path, raw)
        return data


def thumbnail(url: str, side: int = 384) -> Path:
    """A small WebP copy of a picture of a source, so that the browser only ever talks to this server."""
    path = cache_dir() / "thumbs" / f"{_key(url)}-{side}.webp"
    with _lock(path.name):
        if not path.exists():
            import io

            from PIL import Image

            raw = _read(url, MAX_THUMB)
            try:
                im = Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP"))
                if im.width * im.height > 60_000_000:
                    raise ValueError("size")
                im = im.convert("RGBA")
            except Exception as e:  # noqa: BLE001 (whatever Pillow says about a broken picture)
                raise LibraryError(tr("the picture could not be read")) from e
            im.thumbnail((side, side))
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=82)
            _write(path, buf.getvalue())
    return path


# ---------------------------------------------------------------- files

def _hasher(spec: str, size: int):
    algo = spec.partition(":")[0]
    if algo == "gitblob":
        return hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    return hashlib.md5(usedforsecurity=False) if algo == "md5" else hashlib.sha256()


def digest(path: Path, spec: str) -> str:
    """Hash of a file with the algorithm of `spec` ("md5:…"), in the same notation."""
    h = _hasher(spec, path.stat().st_size)
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return f"{spec.partition(':')[0]}:{h.hexdigest()}"


def cached_path(f: RemoteFile) -> Path:
    return cache_dir() / "files" / _key(f.url + f.hash) / Path(f.path).name


def _valid(path: Path, f: RemoteFile) -> bool:
    return not f.size or path.stat().st_size == f.size


def fetch(f: RemoteFile, on: Callable[[int], None] | None = None, cancelled: Callable[[], bool] = lambda: False,
          limit: int = MAX_FILE, retries: int = 6, client: httpx.Client | None = None) -> Path:
    """The file in the cache, downloaded when it is not there yet. `on` gets the bytes of this file so far."""
    dest = cached_path(f)
    name = dest.name
    with _lock(str(dest)):
        if dest.exists() and _valid(dest, f):
            if on:
                on(dest.stat().st_size)
            return dest
        if f.size > limit:
            raise LibraryError(tr("{name} is too large ({size} MB)", name=name, size=round(f.size / 1e6)))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(dest.parent).free < f.size + RESERVE:
            raise LibraryError(tr("not enough disk space to download {name}", name=name))
        part = dest.with_name(name + ".part")
        for attempt in range(retries):
            try:
                _stream(client, f, part, on, cancelled, limit)
                break
            except httpx.HTTPError as e:
                if attempt == retries - 1:
                    raise LibraryError(tr("the download of {name} failed: {error}", name=name, error=e.__class__.__name__)) from e
                for _ in range(min(40, 4 << attempt)):          # 1 s, 2 s, 4 s...
                    if cancelled():
                        raise Interrupted(tr("cancelled")) from None
                    time.sleep(0.25)
        if f.size and part.stat().st_size != f.size:
            part.unlink()
            raise LibraryError(tr("{name} came with a different size than the source announces", name=name))
        if f.hash and digest(part, f.hash) != f.hash.lower():
            part.unlink()
            raise LibraryError(tr("{name} does not match the hash published by the source; it was discarded", name=name))
        replace_file(part, dest)
        return dest


def _stream(client: httpx.Client | None, f: RemoteFile, part: Path, on: Callable[[int], None] | None,
            cancelled: Callable[[], bool], limit: int) -> None:
    if client is None:
        with _client(60) as own:
            return _stream(own, f, part, on, cancelled, limit)
    have = part.stat().st_size if part.exists() else 0
    if f.size and have >= f.size:
        if have == f.size:
            return
        part.unlink()
        have = 0
    headers = {"Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})}
    with _Open(client, f.url, headers) as r:
        if r.status_code == 416 and have and not f.size:         # nothing left to send
            return
        if r.status_code >= 500 or r.status_code == 429:
            raise httpx.HTTPStatusError("busy", request=r.request, response=r)
        if r.status_code not in (200, 206):
            raise LibraryError(tr("{host} answered with error {status}", host=urlsplit(f.url).hostname, status=r.status_code))
        if "text/html" in r.headers.get("content-type", ""):
            raise LibraryError(tr("{host} sent a web page instead of the file", host=urlsplit(f.url).hostname))
        resumed = r.status_code == 206 and r.headers.get("content-range", "").startswith(f"bytes {have}-")
        got = have if resumed else 0
        with part.open("ab" if resumed else "wb") as out:
            for chunk in r.iter_raw(1 << 18):
                if cancelled():
                    raise Interrupted(tr("cancelled"))
                got += len(chunk)
                if got > (f.size or limit):
                    raise LibraryError(tr("{name} is larger than the source announces", name=part.stem))
                out.write(chunk)
                if on:
                    on(got)


def fetch_all(files: tuple[RemoteFile, ...] | list[RemoteFile], on: Callable[[float, str], None] | None = None,
              cancelled: Callable[[], bool] = lambda: False) -> dict[str, Path]:
    """{path inside the item: file in the cache}. A few files at a time over the same connections."""
    from concurrent.futures import ThreadPoolExecutor

    total = sum(f.size for f in files) or 1
    done: dict[str, int] = {}
    failed = threading.Event()

    def one(client: httpx.Client, f: RemoteFile) -> Path:
        def step(got: int) -> None:
            done[f.path] = got
            if on:
                on(min(1.0, sum(list(done.values())) / total), Path(f.path).name)

        def stop() -> bool:
            return failed.is_set() or cancelled()

        try:
            if stop():
                raise Interrupted(tr("cancelled"))
            return fetch(f, step, stop, client=client)
        except BaseException:
            failed.set()
            raise

    with _client(60) as c, ThreadPoolExecutor(4) as pool:
        jobs = [(f.path, pool.submit(one, c, f)) for f in files]
        errors = [e for _, j in jobs if (e := j.exception())]
        if errors:          # the first real problem, not the downloads it interrupted
            raise next((e for e in errors if not isinstance(e, Interrupted)), errors[0])
        return {path: j.result() for path, j in jobs}


def cache_info() -> dict[str, Any]:
    root = cache_dir()
    files = [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []
    return {"path": str(root), "bytes": sum(p.stat().st_size for p in files), "files": len(files)}


def clear_cache() -> int:
    """Removes the downloaded files, pictures and metadata. What is in the projects is a copy and stays."""
    freed = cache_info()["bytes"]
    for sub in ("meta", "thumbs", "files"):
        shutil.rmtree(cache_dir() / sub, ignore_errors=True)
    return freed
