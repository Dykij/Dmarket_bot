"""logging_setup.py — Shared logging configuration for all entry points.

Every bot entry point (__main__.py, control_bot/__main__.py, bot.py)
must call configure_logging() so SecurityAuditor redaction is active
everywhere, not just when launched through __main__.py.

v15.1: Added JSON formatter for structured logging (ELK/Loki compatible).
v15.2: Integrated structlog for structured context binding.

Usage:
    from src.utils.logging_setup import configure_logging
    configure_logging(component="control_bot")
    configure_logging(component="bot", json_format=True)  # JSON logs
"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any, TextIO


class JSONFormatter(logging.Formatter):
    """v15.1: Structured JSON log formatter for ELK/Loki/Grafana.

    Output format:
        {"ts": "2026-07-12T08:47:00", "level": "INFO", "logger": "SnipingBot",
         "component": "bot", "msg": "Cycle complete", "extra": {...}}
    """

    def __init__(self, component: str = "bot") -> None:
        super().__init__()
        self.component = component

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "component": self.component,
            "msg": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)
        if hasattr(record, "extra_data"):
            log_entry["extra"] = record.extra_data
        return json.dumps(log_entry, ensure_ascii=False)


def _scrub_event(logger: Any, method_name: str, event_dict: Any) -> Any:
    """structlog processor: redact secrets in every field, the rendered traceback among them."""
    from src.risk.security_auditor import SecurityAuditor

    for key, value in event_dict.items():
        try:
            # With the name: a key may be recognised only by it, as in X-Api-Key
            field = f"{key}={value if isinstance(value, str) else repr(value)}"
            scrubbed = SecurityAuditor.sanitize(field)
        except Exception:  # a broken repr: a log call must not fail the code that made it
            event_dict[key] = "[REDACTED - scrub error]"
            continue
        if scrubbed != field:
            event_dict[key] = scrubbed.removeprefix(f"{key}=")
    return event_dict


def _wrap_scrubbed_event(logger: Any, method_name: str, event_dict: Any) -> Any:
    """Hand the event to the ProcessorFormatter without the exception, already rendered in the event.

    `exception()` of logging adds it again. The filter of the handler would then turn the event into
    a string, the formatter fails on it, and logging prints the original error to stderr.
    """
    import structlog

    args, kwargs = structlog.stdlib.ProcessorFormatter.wrap_for_formatter(logger, method_name, event_dict)
    return args, {**kwargs, "exc_info": None}


def _configure_structlog(json_format: bool = False, component: str = "bot") -> None:
    """v15.2: Configure structlog to integrate with stdlib logging.
    
    This makes structlog.log.get_logger() produce log entries that
    flow through the same handlers/filters (including SecurityAuditor).
    """
    try:
        import structlog

        shared_processors: list[structlog.types.Processor] = [
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.UnicodeDecoder(),
        ]

        if json_format:
            renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
        else:
            # The default one (rich) prints the local variables of every frame, a token or a key
            # among them, and it runs after _scrub_event and the SecurityAuditor filter
            renderer = structlog.dev.ConsoleRenderer(
                colors=False, exception_formatter=structlog.dev.plain_traceback
            )

        structlog.configure(
            processors=[
                *shared_processors,
                structlog.processors.format_exc_info,
                _scrub_event,
                _wrap_scrubbed_event,
            ],
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )

        # Set up the formatter for structlog entries
        formatter = structlog.stdlib.ProcessorFormatter(
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                renderer,
            ],
            foreign_pre_chain=shared_processors,
        )

        return formatter
    except ImportError:
        return None


def configure_logging(
    *,
    component: str = "bot",
    level: str | int = logging.INFO,
    stream: TextIO | None = None,
    log_file: str | None = None,
    json_format: bool = False,
) -> None:
    """Configure root logger with console + optional file handler.

    Installs the SecurityAuditor logging filter on all handlers so
    that secrets (API keys, tokens, passwords) are redacted at the
    log-emission level.

    v15.2: Integrates structlog for structured context binding.

    Args:
        component: Human-readable component name (for log prefix).
        level: Logging level (default: INFO).
        stream: Output stream (default: stderr).
        log_file: Optional path to a log file (e.g. "logs/bot.log").
        json_format: If True, use JSON formatter (for ELK/Loki).
    """
    if stream is None:
        stream = sys.stderr

    root = logging.getLogger()
    root.setLevel(level)

    # v15.2: Try to configure structlog integration
    structlog_formatter = _configure_structlog(json_format=json_format, component=component)

    if structlog_formatter is not None:
        formatter = structlog_formatter
    elif json_format:
        formatter = JSONFormatter(component=component)
    else:
        formatter = logging.Formatter(
            f"%(asctime)s [{component}] %(levelname)-8s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    # Console handler
    console = logging.StreamHandler(stream)
    console.setFormatter(formatter)
    root.addHandler(console)

    # File handler (optional)
    if log_file:
        from logging.handlers import RotatingFileHandler
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    # Install SecurityAuditor redaction filter on ALL handlers
    try:
        from src.risk.security_auditor import SecurityAuditor
        audit_filter = SecurityAuditor.as_logging_filter()
        for handler in root.handlers:
            handler.addFilter(audit_filter)
    except Exception as e:
        logging.getLogger(__name__).warning(
            "SecurityAuditor filter not installed: %s", e
        )

    logger = logging.getLogger(__name__)
    logger.info(
        "Logging configured (component=%s, level=%s, file=%s, json=%s, structlog=%s)",
        component,
        logging.getLevelName(level),
        log_file or "(none)",
        json_format,
        structlog_formatter is not None,
    )


def route_structlog_to_logging() -> None:
    """Hand structlog events to the stdlib handlers, with their level and SecurityAuditor filter.

    Not configured, structlog prints to stdout by itself, past the filter and LOG_LEVEL, and with rich
    installed it shows the local variables of every frame: the API key, the signature, the secret key.
    """
    import structlog

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.stdlib.render_to_log_kwargs,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
    )
