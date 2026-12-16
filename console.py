"""Terminal output shared by install.py and cleanup.py.

Stdlib only, like both of its importers: install.py runs on machines that are
not provisioned yet, so nothing here may need a venv.
"""

from __future__ import annotations

import logging
import os
import sys


class Style:
    """ANSI styling, only when stderr is a terminal and NO_COLOR is unset."""

    enabled = sys.stderr.isatty() and "NO_COLOR" not in os.environ

    @classmethod
    def wrap(cls, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if cls.enabled else text

    @classmethod
    def bold(cls, text: str) -> str:
        return cls.wrap("1", text)

    @classmethod
    def dim(cls, text: str) -> str:
        return cls.wrap("2", text)

    @classmethod
    def green(cls, text: str) -> str:
        return cls.wrap("32", text)

    @classmethod
    def yellow(cls, text: str) -> str:
        return cls.wrap("33", text)

    @classmethod
    def red(cls, text: str) -> str:
        return cls.wrap("31", text)


class Formatter(logging.Formatter):
    """Plain messages; warnings and errors named and coloured, debug dimmed."""

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if record.levelno >= logging.ERROR:
            return Style.red(f"error: {message}")
        if record.levelno >= logging.WARNING:
            return Style.yellow(f"warning: {message}")
        if record.levelno <= logging.DEBUG:
            return Style.dim(message)
        return message
