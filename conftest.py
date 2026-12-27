"""Shared test configuration: nothing writes to the user's real installation.

Without this, tests that run pipelines through the CLI/MCP path (record_direct_run) would write to the real job history
(`~/AssetForge/projects/.forge/jobs.db`), and preferences saved by the screens would go to the real `settings.json`.
"""
import os
import tempfile
from pathlib import Path

import pytest

_SANDBOX = Path(tempfile.mkdtemp(prefix="forge-tests-"))
os.environ["FORGE_PROJECTS_DIR"] = str(_SANDBOX / "projects")
os.environ["FORGE_LANG"] = "en"   # messages do not depend on the machine's language
os.environ["FORGE_ALLOWED_HOSTS"] = "testserver"   # Host of Starlette's TestClient
os.environ.setdefault("FORGE_SOULS_DIR", str(_SANDBOX / "souls"))


@pytest.fixture(autouse=True, scope="session")
def _isolated_settings():
    from forge_core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
