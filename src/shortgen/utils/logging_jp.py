"""工学系の利用者が原因と対処法をすぐ把握できる日本語ロガー。"""

from __future__ import annotations

import logging
import sys

_LEVEL_LABELS = {
    logging.DEBUG: "詳細",
    logging.INFO: "情報",
    logging.WARNING: "警告",
    logging.ERROR: "エラー",
    logging.CRITICAL: "致命的",
}


class _JapaneseFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        label = _LEVEL_LABELS.get(record.levelno, record.levelname)
        ts = self.formatTime(record, "%H:%M:%S")
        msg = record.getMessage()
        if record.exc_info:
            msg = f"{msg}\n{self.formatException(record.exc_info)}"
        return f"[{ts}][{label}] {msg}"


def setup_logger(name: str = "shortgen", level: int = logging.INFO) -> logging.Logger:
    """UTF-8 日本語フォーマットのロガーを返す。"""
    logger = logging.getLogger(name)
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler(stream=sys.stderr)
        handler.setFormatter(_JapaneseFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger
