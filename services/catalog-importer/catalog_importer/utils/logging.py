import logging
import os
import sys


def setup_logging(level: str = os.getenv("LOG_LEVEL", "INFO")) -> logging.Logger:
    logger = logging.getLogger("catalog_importer")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    logger.propagate = False
    return logger


logger = setup_logging()


def get_logger(name: str | None = None) -> logging.Logger:
    if name:
        return logging.getLogger(f"catalog_importer.{name}")
    return logger
