"""Application logging, including stdlib/Uvicorn records."""

import logging
import sys

from loguru import logger


class InterceptHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        # HTTP client diagnostics can include signed URLs and request headers.
        if record.name.split(".")[0] in {"httpx", "httpcore"} and record.levelno < logging.WARNING:
            return
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        logger.bind(component=record.name).opt(exception=record.exc_info).log(
            level, record.getMessage()
        )


def configure_logging(level: str = "INFO") -> None:
    logger.remove()
    logger.configure(extra={"component": "gif_finder"})
    logger.add(
        sys.stderr,
        level=level,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS Z} | {level: <8} | {extra[component]} | {message}",
        backtrace=False,
        diagnose=False,
    )
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        target.handlers.clear()
        target.propagate = True


def get_logger(component: str):
    return logger.bind(component=component)
