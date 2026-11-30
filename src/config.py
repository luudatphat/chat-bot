"""Load local environment settings."""

from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_environment(dotenv_path: Path = PROJECT_ROOT / ".env") -> None:
    """Load local defaults while preserving values set by the caller."""
    load_dotenv(dotenv_path, override=False)
