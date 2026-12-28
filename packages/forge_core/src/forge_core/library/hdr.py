"""Radiance .hdr (RGBE) skies: just enough to make their preview picture."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..i18n import tr

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image


def read(path: Path, width: int = 1024) -> "np.ndarray":
    """Linear RGB, float32, about `width` pixels wide (rows are skipped, so 8K files stay light)."""
    import numpy as np

    raw = path.read_bytes()
    end = raw.find(b"\n\n")
    if not raw.startswith(b"#?") or end < 0:
        raise ValueError(tr("this is not a Radiance HDR file"))
    line_end = raw.index(b"\n", end + 2)
    size = raw[end + 2:line_end].split()
    if len(size) != 4 or size[0] != b"-Y" or size[2] != b"+X":
        raise ValueError(tr("this HDR file has an orientation that is not supported"))
    h, w = int(size[1]), int(size[3])
    if not (0 < w <= 32767 and 0 < h <= 32767):
        raise ValueError(tr("this is not a Radiance HDR file"))
    data, pos, step = np.frombuffer(raw, np.uint8), line_end + 1, max(1, w // width)
    rows = []
    for y in range(h):
        if data[pos] == 2 and data[pos + 1] == 2 and (int(data[pos + 2]) << 8 | int(data[pos + 3])) == w:
            pos, planes = pos + 4, []
            for _ in range(4):
                parts, got = [], 0
                while got < w:
                    n = raw[pos]
                    if n > 128:
                        n -= 128
                        parts.append(raw[pos + 1:pos + 2] * n)
                        pos += 2
                    else:
                        parts.append(raw[pos + 1:pos + 1 + n])
                        pos += 1 + n
                    if not n:
                        raise ValueError(tr("this HDR file is damaged"))
                    got += n
                planes.append(np.frombuffer(b"".join(parts), np.uint8, w))
            row = np.stack(planes, -1)
        else:
            row = data[pos:pos + w * 4].reshape(w, 4)
            pos += w * 4
        if y % step == 0:
            rows.append(row[::step])
    px = np.stack(rows).astype(np.float32)
    return px[..., :3] * np.exp2(px[..., 3:] - 136.0) * (px[..., 3:] > 0)


def picture(rgb: "np.ndarray") -> "Image.Image":
    """Tone-mapped picture: exposed for the middle of the scene, with the highlights compressed."""
    import numpy as np
    from PIL import Image

    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    x = rgb * (0.35 / max(1e-6, float(np.exp(np.log(lum + 1e-6).mean()))))
    x = np.clip(x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14), 0, 1)
    return Image.fromarray((np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055) * 255 + 0.5).astype(np.uint8), "RGB")
