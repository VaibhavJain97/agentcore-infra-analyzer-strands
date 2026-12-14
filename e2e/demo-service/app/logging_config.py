"""Logging setup for demo-service."""
import logging
import os

LOG_DIR = os.environ.get("DEMO_SERVICE_LOG_DIR", "/var/log/demo-service")
LOG_FILE = os.path.join(LOG_DIR, "app.log")


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    os.makedirs(LOG_DIR, exist_ok=True)
    logger = logging.getLogger("demo-service")
    logger.setLevel(level)
    logger.handlers.clear()

    handler = logging.FileHandler(LOG_FILE)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger
