"""Agent — logging configuration.

Logs go to stdout unbuffered so Render captures them in real time.
"""

from __future__ import annotations

import logging
import sys

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Chatty third-party loggers; the bot's own logs stay informative.
NOISY_LOGGERS = ("pyrogram", "wzgram", "richgram", "asyncio")
VALID_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class SafeConsoleFormatter(logging.Formatter):
    """Best-effort sink guard; callers must still avoid collecting private data.

    Format a copy so another sink never inherits cached exception text or changed
    arguments. Exception diagnostics retain type, never provider exception bodies.
    """

    def formatException(self, info):
        return 'Exception: ' + info[0].__name__[:80] + ' (details withheld)'

    def format(self, record):
        import copy
        from .platform.log_safety import safe_value, safe_fields, scrub_text
        work = copy.copy(record)
        work.exc_text = None
        work.stack_info = None  # May contain private source text or arguments.
        work.msg = work.msg if isinstance(work.msg, str) else safe_value(work.msg)
        if isinstance(work.args, dict):
            work.args = safe_fields(work.args)
        elif isinstance(work.args, tuple):
            work.args = tuple(safe_value(arg) for arg in work.args)
        else:
            work.args = ()
        try:
            text = super().format(work)
        except Exception:
            # Never stringify the original message/args while reporting failure.
            work.msg, work.args = 'Log format unavailable (details withheld)', ()
            text = super().format(work)
        text = scrub_text(text)
        return text[:16384] + (' [truncated]' if len(text) > 16384 else '')


def configure_logging(level: str = "INFO") -> None:
    """Install the Agent log handler (idempotent)."""
    resolved = (level or "INFO").strip().upper()
    if resolved not in VALID_LEVELS:
        resolved = "INFO"

    root = logging.getLogger()
    root.setLevel(resolved)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(SafeConsoleFormatter(LOG_FORMAT, DATE_FORMAT))
    root.addHandler(handler)

    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(logging.WARNING, getattr(logging, resolved)))
