"""Persistent, timestamped server logs.

Uvicorn logs to the terminal only and its access log carries no timestamps,
which makes after-the-fact diagnosis (e.g. "why did my notes not save last
week?") impossible. Mirror the app and uvicorn loggers into a rotating file
under the data dir.
"""

import logging
from logging.handlers import RotatingFileHandler

from app.core.config import settings

_LOGGERS = ("app", "uvicorn.error", "uvicorn.access")


def setup_logging() -> None:
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "labo.log"

    handler = RotatingFileHandler(log_file, maxBytes=10 * 1024 * 1024, backupCount=10, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    for name in _LOGGERS:
        logger = logging.getLogger(name)
        # Idempotent across re-imports (uvicorn --reload, tests).
        if any(getattr(h, "baseFilename", None) == str(log_file) for h in logger.handlers):
            continue
        logger.addHandler(handler)
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)
