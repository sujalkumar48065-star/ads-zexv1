# file: logging_config.py
"""Structured logging for the Telegram cycler stack."""

import json
import logging
from logging.handlers import RotatingFileHandler

JOIN = "JOIN"
LEAVE = "LEAVE"
FLOOD = "FLOOD"
SUSPEND = "SUSPEND"
MIGRATE = "MIGRATE"
SKIP = "SKIP"
ERROR = "ERROR"
BOOT = "BOOT"
SHUTDOWN = "SHUTDOWN"
STATE_SAVE = "STATE_SAVE"
BUCKET_DEFER = "BUCKET_DEFER"
INVITE_PICK = "INVITE_PICK"
OWNER_CLAIM = "OWNER_CLAIM"
OWNER_RELEASE = "OWNER_RELEASE"
PEERFLOOD = "PEERFLOOD"

LOG_FORMAT = "%(asctime)s %(name)s %(levelname)s %(message)s"


def setup_logging(log_file: str, level: str = "INFO") -> logging.Logger:
    """Create the shared 'cycler' logger once and return it."""
    logger = logging.getLogger("cycler")
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    if logger.handlers:
        return logger

    fmt = logging.Formatter(LOG_FORMAT)

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(logger.level)
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.WARNING)
    console_handler.setFormatter(fmt)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


def _render(value) -> str:
    text = str(value)
    if text == "" or any(ch.isspace() for ch in text):
        return json.dumps(text, ensure_ascii=False)
    return text


def log_event(logger: logging.Logger, kind: str, **fields) -> None:
    """Emit one machine-readable event line: [KIND] key=value key=value."""
    parts = ["[%s]" % kind]
    for key, value in fields.items():
        if value is None:
            continue
        parts.append("%s=%s" % (key, _render(value)))
    logger.info(" ".join(parts))
