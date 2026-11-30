"""Console and file logging for CLI jobs."""

import json
import logging
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

LOGGER = logging.getLogger("knowledge_base.jobs")
LOGGER.addHandler(logging.NullHandler())


def safe_message(message: str) -> str:
    """Remove configured API keys and keep each error on one log line."""
    for name in ("OPENAI_API_KEY", "API_KEY"):
        secret = os.getenv(name, "").strip()
        if secret:
            message = message.replace(secret, "[redacted]")
    return message.replace("\r", "\\r").replace("\n", "\\n")


def utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def job_logging(log_path: Path) -> Iterator[None]:
    """Log a command to the terminal and append its events to disk."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%SZ"
    )
    formatter.converter = time.gmtime

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.addFilter(lambda record: record.levelno < logging.ERROR)
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(logging.ERROR)
    handlers = (file_handler, stdout_handler, stderr_handler)

    previous_level, previous_propagation = LOGGER.level, LOGGER.propagate
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for handler in handlers:
        handler.setFormatter(formatter)
        LOGGER.addHandler(handler)
    try:
        yield
    finally:
        for handler in handlers:
            LOGGER.removeHandler(handler)
            handler.close()
        LOGGER.setLevel(previous_level)
        LOGGER.propagate = previous_propagation


def write_report(path: Path, report: dict) -> None:
    """Atomically replace the last report with a complete JSON document."""
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".sync-report-", delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        try:
            json.dump(report, temporary, indent=2)
            temporary.write("\n")
            temporary.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)
