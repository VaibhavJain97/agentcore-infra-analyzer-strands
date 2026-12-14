"""A minimal request loop that logs every request (verbosely)."""
import time

from app.logging_config import configure_logging


def main() -> None:
    log = configure_logging()
    while True:
        log.info("handled request path=/checkout status=200 payload=%s", "x" * 512)
        time.sleep(0.01)


if __name__ == "__main__":
    main()
