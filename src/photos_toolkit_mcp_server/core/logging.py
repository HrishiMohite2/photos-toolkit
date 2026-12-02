"""Logging setup.

IMPORTANT: stdout is the MCP protocol channel. Anything printed there that is
not protocol data breaks the connection. So we log to stderr and to a file only.
"""
from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "photos_toolkit"
LOG_FILE_NAME = "photos-toolkit.log"
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def setup_logging(
    log_dir: Path | None = None, level: str = "INFO", force: bool = False
) -> logging.Logger:
    """Send logs to stderr (and to a rotating file if log_dir is given)."""
    logger = logging.getLogger(LOGGER_NAME)
    if logger.handlers and not force:
        return logger
    shutdown_logging()

    numeric = logging.getLevelName(level.upper())
    logger.setLevel(numeric if isinstance(numeric, int) else logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(formatter)
    logger.addHandler(stderr_handler)

    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_dir / LOG_FILE_NAME,
                maxBytes=1_000_000,
                backupCount=3,
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("Could not open log file in %s: %s", log_dir, exc)
        else:
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
    return logger


def shutdown_logging() -> None:
    """Remove and close all handlers (used by tests and on shutdown)."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def get_logger(name: str) -> logging.Logger:
    """Get a child logger, e.g. get_logger("library")."""
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def safe_text(value: object, max_len: int = 200) -> str:
    """Make untrusted text (filenames, metadata) safe to log: no control characters, bounded length."""
    text = _CONTROL_CHARS.sub("?", str(value))
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text