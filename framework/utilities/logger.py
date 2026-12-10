
import logging
from pathlib import Path

from framework.config.settings import settings


# --------------------------------------------------
# Log directory
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

LOG_DIR = PROJECT_ROOT / "logs"

# Serverless hosts (e.g. Vercel) have a read-only project directory,
# so fall back to console-only logging when the log folder can't be written.
try:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    LOG_FILE = LOG_DIR / "automation.log"
    with open(LOG_FILE, "a", encoding="utf-8"):
        pass
except OSError:
    LOG_FILE = None


# --------------------------------------------------
# Logger configuration
# --------------------------------------------------

def get_logger(name: str) -> logging.Logger:

    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    logger.setLevel(
        getattr(logging, settings.log_level.upper(), logging.INFO)
    )

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    logger.addHandler(console_handler)

    # File handler (only where the filesystem is writable)
    if LOG_FILE is not None:
        file_handler = logging.FileHandler(
            LOG_FILE,
            encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger
