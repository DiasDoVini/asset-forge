"""Project = folder with project.yaml (global style + per-modality blocks), refs/ and assets/.

Layout:
    <project>/project.yaml
    <project>/refs/            style reference images
    <project>/assets/<slug>/vNNN/asset.json + files
    <project>/.forge/          SQLite index and internal data (regenerable)
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .files import replace_file
from .i18n import tr

PROJECT_FILE = "project.yaml"
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, max_len: int = 48) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = _SLUG_RE.sub("-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "item"


class LoraRef(BaseModel):
    name: str
    strength: float = 1.0


class SoulRef(BaseModel):
    """Creator Soul attached to the project."""

    id: str
    strength: float = Field(0.8, ge=0.0, le=1.0, description="0 = references only; 1 = the soul's style dominates")
    enabled: bool = True
    modalities: list[str] = Field(default_factory=list, description="empty = all")


class Style(BaseModel):
    """Style shared by all modalities."""

    model_config = ConfigDict(extra="allow")

    prompt: str = ""
    negative: str = ""
    system_prompt: str = ""
    refs: list[str] = Field(default_factory=list, description="paths relative to refs/")
    loras: list[LoraRef] = Field(default_factory=list)
    palette: list[str] = Field(default_factory=list, description="hex colors, e.g. #1a1c2c")


class Category(BaseModel):
    id: str
    name: str
    color: str = "#888888"


DEFAULT_CATEGORIES = [
    Category(id="character", name="Characters", color="#60a5fa"),
    Category(id="enemy", name="Enemies", color="#f87171"),
    Category(id="item", name="Items", color="#fbbf24"),
    Category(id="weapon", name="Weapons", color="#fb923c"),
    Category(id="environment", name="Environment", color="#34d399"),
    Category(id="ui", name="UI", color="#c084fc"),
    Category(id="effect", name="Effects", color="#22d3ee"),
    Category(id="other", name="Other", color="#a3a3a3"),
]


def normalize_folder(path: str | None) -> str:
    """'  Characters//Knight/ ' -> 'Characters/Knight'. Empty = root. No '..'."""
    if not path:
        return ""
    parts = [p.strip() for p in str(path).replace("\\", "/").split("/")]
    parts = [p for p in parts if p and p not in (".", "..")]
    return "/".join(parts)


class ProjectConfig(BaseModel):
    """project.yaml. Extra top-level keys ("2d", "3d", ...) are modality blocks (free dict)."""

    model_config = ConfigDict(extra="allow")

    name: str
    description: str = ""
    created: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    style: Style = Field(default_factory=Style)
    # organization: created folders (including empty ones; those with assets show up on their own) and categories
    folders: list[str] = Field(default_factory=list)
    categories: list[Category] = Field(default_factory=lambda: [c.model_copy() for c in DEFAULT_CATEGORIES])
    # 18+ mode: only the user turns it on (UI/CLI, with age confirmation). See forge_core.content.
    nsfw: bool = False
    nsfw_confirmed_at: datetime | None = None
    souls: list[SoulRef] = Field(default_factory=list)

    def modality(self, name: str) -> dict[str, Any]:
        block = (self.model_extra or {}).get(name)
        return dict(block) if isinstance(block, dict) else {}

    def set_modality(self, name: str, block: dict[str, Any]) -> None:
        setattr(self, name, dict(block))


class Project:
    def __init__(self, root: Path, config: ProjectConfig):
        self.root = Path(root)
        self.config = config
        self._store = None

    # ---- lifecycle -----------------------------------------------------
    @classmethod
    def create(cls, root: Path, name: str | None = None, **fields: Any) -> "Project":
        root = Path(root)
        if (root / PROJECT_FILE).exists():
            raise FileExistsError(tr("project already exists: {root}", root=root))
        root.mkdir(parents=True, exist_ok=True)
        config = ProjectConfig(name=name or root.name, **fields)
        project = cls(root, config)
        project.refs_dir.mkdir(exist_ok=True)
        project.assets_dir.mkdir(exist_ok=True)
        project.save()
        return project

    @classmethod
    def load(cls, root: Path) -> "Project":
        root = Path(root)
        path = root / PROJECT_FILE
        if not path.exists():
            raise FileNotFoundError(tr("project.yaml not found in {root}", root=root))
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(root, ProjectConfig.model_validate(data))

    def save(self) -> None:
        data = self.config.model_dump(mode="json", exclude_none=True)
        tmp = self.root / (PROJECT_FILE + ".tmp")
        tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        replace_file(tmp, self.root / PROJECT_FILE)

    # ---- paths ------------------------------------------------------
    @property
    def slug(self) -> str:
        return self.root.name

    @property
    def refs_dir(self) -> Path:
        return self.root / "refs"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def forge_dir(self) -> Path:
        d = self.root / ".forge"
        d.mkdir(exist_ok=True)
        return d

    @property
    def store(self):
        if self._store is None:
            from .assets import AssetStore

            self._store = AssetStore(self)
        return self._store

    # ---- style --------------------------------------------------------
    def style_for(self, modality: str) -> dict[str, Any]:
        """Global style merged with the modality block (block wins). refs become absolute paths."""
        merged: dict[str, Any] = self.config.style.model_dump(mode="json")
        merged.update(self.config.modality(modality))
        merged["refs"] = [str(self.refs_dir / r) for r in merged.get("refs", []) if (self.refs_dir / r).exists()]
        if self.config.souls:
            _merge_souls(self, merged, modality)
        return merged

    # ---- creator souls -------------------------------------------------
    def attach_soul(self, soul_id: str, strength: float = 0.8, modalities: list[str] | None = None) -> None:
        from .souls import get_library

        soul = get_library().get(soul_id)
        if soul.manifest.nsfw and not self.config.nsfw:
            raise PermissionError(tr("this Soul is 18+: enable 18+ mode on the project to attach it"))
        refs = [s for s in self.config.souls if s.id != soul_id]
        refs.append(SoulRef(id=soul_id, strength=strength, modalities=modalities or []))
        self.config.souls = refs
        self.save()

    def update_soul(self, soul_id: str, **fields: Any) -> None:
        for i, s in enumerate(self.config.souls):
            if s.id == soul_id:
                self.config.souls[i] = s.model_copy(update={k: v for k, v in fields.items() if v is not None})
                self.save()
                return
        raise KeyError(tr("soul not attached: {soul_id}", soul_id=soul_id))

    def detach_soul(self, soul_id: str) -> None:
        self.config.souls = [s for s in self.config.souls if s.id != soul_id]
        self.save()

    def add_ref(self, src: Path, name: str | None = None) -> str:
        src = Path(src)
        self.refs_dir.mkdir(exist_ok=True)
        dest_name = name or src.name
        dest = self.refs_dir / dest_name
        i = 1
        while dest.exists():
            dest = self.refs_dir / f"{Path(dest_name).stem}_{i}{Path(dest_name).suffix}"
            i += 1
        shutil.copy2(src, dest)
        if dest.name not in self.config.style.refs:
            self.config.style.refs.append(dest.name)
            self.save()
        return dest.name

    def remove_ref(self, name: str) -> None:
        if name in self.config.style.refs:
            self.config.style.refs.remove(name)
            self.save()
        (self.refs_dir / name).unlink(missing_ok=True)

    # ---- generic editing by dotted path ------------------------------
    def set_value(self, dotted: str, value: Any) -> None:
        """E.g. set_value("style.prompt", "...") or set_value("2d.pixel_size", 2)."""
        if dotted.split(".")[0] in ("nsfw", "nsfw_confirmed_at"):
            raise PermissionError(tr("18+ mode can only be changed by the user (UI or `forge project nsfw`)"))
        data = self.config.model_dump(mode="json")
        keys = dotted.split(".")
        cur = data
        for k in keys[:-1]:
            cur = cur.setdefault(k, {})
            if not isinstance(cur, dict):
                raise ValueError(tr("'{k}' is not a block in {dotted}", k=k, dotted=dotted))
        cur[keys[-1]] = value
        self.config = ProjectConfig.model_validate(data)
        self.save()

    def set_nsfw(self, enabled: bool, *, confirm_adult: bool = False) -> None:
        """Turns 18+ mode on/off. Turning it on requires the user's explicit age confirmation."""
        if enabled and not confirm_adult:
            raise PermissionError(tr("enabling 18+ mode requires confirming that you are 18 or older"))
        self.config.nsfw = bool(enabled)
        self.config.nsfw_confirmed_at = datetime.now(timezone.utc) if enabled else None
        self.save()

    def summary(self) -> dict[str, Any]:
        return {"slug": self.slug, "path": str(self.root), **self.config.model_dump(mode="json")}


class ProjectRegistry:
    """Projects under a root directory (FORGE_PROJECTS_DIR)."""

    def __init__(self, base: Path):
        self.base = Path(base)

    def list(self) -> list[Project]:
        if not self.base.is_dir():
            return []
        out = []
        for d in sorted(self.base.iterdir()):
            if (d / PROJECT_FILE).exists():
                try:
                    out.append(Project.load(d))
                except Exception:  # a corrupted project does not take down the listing
                    continue
        return out

    def resolve(self, ref: str | Path) -> Project:
        """Accepts a slug (under base) or a folder path."""
        p = Path(ref)
        if (p / PROJECT_FILE).exists():
            return Project.load(p)
        candidate = self.base / str(ref)
        if (candidate / PROJECT_FILE).exists():
            return Project.load(candidate)
        raise FileNotFoundError(tr("project not found: {ref}", ref=ref))

    def create(self, slug: str, name: str | None = None, **fields: Any) -> Project:
        return Project.create(self.base / slugify(slug), name=name or slug, **fields)


def _merge_souls(project: "Project", merged: dict[str, Any], modality: str) -> None:
    """Merges the style of the attached Souls into the effective style (the project always wins on what it defined)."""
    from .souls import soul_context

    ctx = soul_context(project, modality)
    if not ctx:
        return
    prompts = [merged.get("prompt") or ""]
    souls_info = []
    for soul, strength in ctx:
        m = soul.manifest
        if strength >= 0.3 and m.style.prompt:
            prompts.append(m.style.prompt)
        if m.style.negative:
            merged["negative"] = ", ".join(x for x in [merged.get("negative"), m.style.negative] if x)
        if not merged.get("palette") and m.palette and strength >= 0.5:
            merged["palette"] = list(m.palette)
        if modality == "2d" and m.pixel.is_pixel_art and strength >= 0.5:
            px = dict(merged.get("pixel") or {})
            px.setdefault("size", max(16, min(256, m.pixel.art_size or 64)))
            px.setdefault("colors", max(4, min(64, m.pixel.colors or 16)))
            if m.pixel.outline:
                px.setdefault("outline", m.pixel.outline)
            merged["pixel"] = px
            merged.setdefault("pixel_art", True)
        souls_info.append({"id": soul.id, "strength": strength})
    merged["prompt"] = ", ".join(p for p in prompts if p)
    merged["souls"] = souls_info
