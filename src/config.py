"""Load local environment settings."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SECTIONS_PATH = PROJECT_ROOT / "config" / "sections.json"


@dataclass(frozen=True)
class Section:
    id: int
    name: str
    slug: str

    def __post_init__(self) -> None:
        if type(self.id) is not int or self.id <= 0:
            raise ValueError("Section ID must be a positive integer")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Section name must be nonempty")
        if not isinstance(self.slug, str) or not re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*", self.slug
        ):
            raise ValueError("Section slug must contain lowercase words separated by hyphens")


def load_sections(path: Path = SECTIONS_PATH) -> list[Section]:
    """Read the fixed scope used by every run."""
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Section configuration must be a nonempty list")
    try:
        sections = [Section(**entry) for entry in entries]
    except TypeError as exc:
        raise ValueError("Each section requires an ID, name, and slug") from exc
    if len({section.id for section in sections}) != len(sections):
        raise ValueError("Section IDs must be unique")
    if len({section.slug for section in sections}) != len(sections):
        raise ValueError("Section slugs must be unique")
    return sections


def load_environment(dotenv_path: Path = PROJECT_ROOT / ".env") -> None:
    """Load local defaults while preserving values set by the caller."""
    load_dotenv(dotenv_path, override=False)


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Set {name} in .env or the environment")
    return value
