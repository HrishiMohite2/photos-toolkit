"""The shared context every feature module receives in register(mcp, ctx)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import Settings
from .db import Database


@dataclass(frozen=True)
class AppContext:
    """Everything a feature needs from the core: settings, database, logger."""

    settings: Settings
    db: Database
    logger: logging.Logger