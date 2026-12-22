"""Small file helpers shared by everything that saves state to disk."""
from __future__ import annotations

import time
from pathlib import Path


def replace_file(tmp: Path, dst: Path, tries: int = 40) -> None:
    """os.replace with retries: on Windows it fails if another reader has the file open at that instant."""
    for i in range(tries):
        try:
            tmp.replace(dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.025)
