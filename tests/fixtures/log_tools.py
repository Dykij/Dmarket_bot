"""Fixtures and assertions for testing log output."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any  # noqa: E402
from unittest.mock import MagicMock  # noqa: E402

import pytest  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Generator

    from _pytest.logging import LogCaptureFixture


# =============================================================================
# ФИКСТУРЫ ДЛЯ УПРАВЛЕНИЯ ЛОГАМИ
# =============================================================================


@pytest.fixture()
def suppress_logs() -> Generator[None, None, None]:
    """Фикстура для полного подавления логов в конкретном тесте.

    Usage:
        def test_something(suppress_logs):
            # Логи не будут выводиться
            noisy_function()
    """
    original_level = logging.getLogger().level
    logging.getLogger().setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        logging.getLogger().setLevel(original_level)


@pytest.fixture()
def enable_debug_logs() -> Generator[None, None, None]:
    """Фикстура для включения DEBUG логов в конкретном тесте.

    Usage:
        def test_debug_something(enable_debug_logs):
            # Все DEBUG логи будут видны
            function_with_detailed_logging()
    """
    original_level = logging.getLogger().level
    logging.getLogger().setLevel(logging.DEBUG)
    try:
        yield
    finally:
        logging.getLogger().setLevel(original_level)


@pytest.fixture()
def capture_structlog() -> Generator[list[dict[str, Any]], None, None]:
    """Фикстура для захвата structlog событий для assertions.

    Usage:
        def test_logging(capture_structlog):
            my_function_that_logs()
            assert any("expected message" in str(e) for e in capture_structlog)
    """
    captured: list[dict[str, Any]] = []

    def capture_processor(
        logger: Any, method_name: str, event_dict: dict[str, Any]
    ) -> dict[str, Any]:
        captured.append(event_dict.copy())
        return event_dict

    try:
        import structlog

        # Сохраняем оригинальную конфигурацию
        original_config = structlog.get_config()

        # Добавляем наш processor
        processors = list(original_config.get("processors", []))
        processors.insert(0, capture_processor)

        structlog.configure(
            processors=processors,
            wrapper_class=original_config.get("wrapper_class"),
            logger_factory=original_config.get("logger_factory"),
            cache_logger_on_first_use=False,
        )

        yield captured

        # Восстанавливаем конфигурацию
        structlog.configure(**original_config)

    except ImportError:
        # structlog не установлен
        yield captured


@pytest.fixture()
def log_capture(caplog: LogCaptureFixture) -> LogCaptureFixture:
    """Фикстура для захвата стандартных Python логов с предустановленным уровнем DEBUG.

    Usage:
        def test_logging(log_capture):
            my_function()
            assert "expected" in log_capture.text
            assert any(r.levelname == "ERROR" for r in log_capture.records)
    """
    caplog.set_level(logging.DEBUG)
    return caplog


# =============================================================================
# ОБЩИЕ ФИКСТУРЫ
# =============================================================================


@pytest.fixture()
def mock_logger() -> MagicMock:
    """Создает мок объекта логгера для тестирования функций логирования."""
    logger = MagicMock(spec=logging.Logger)
    logger.info = MagicMock()
    logger.debug = MagicMock()
    logger.warning = MagicMock()
    logger.error = MagicMock()
    logger.critical = MagicMock()
    logger.exception = MagicMock()
    logger.log = MagicMock()
    return logger


class LogAssertions:
    """Утилиты для проверки содержимого логов в тестах.

    Usage:
        def test_logging(caplog):
            my_function()
            LogAssertions.assert_logged(caplog, "expected message", level="INFO")
            LogAssertions.assert_not_logged(caplog, "unexpected")
    """

    @staticmethod
    def assert_logged(
        caplog: LogCaptureFixture,
        message: str,
        level: str | None = None,
        logger_name: str | None = None,
    ) -> None:
        """Проверяет что сообщение было залогировано.

        Args:
            caplog: pytest caplog fixture
            message: Подстрока для поиска в сообщении
            level: Опциональный уровень лога (INFO, ERROR, etc.)
            logger_name: Опциональное имя логгера
        """
        for record in caplog.records:
            msg_match = message in record.message
            level_match = level is None or record.levelname == level.upper()
            name_match = logger_name is None or record.name == logger_name

            if msg_match and level_match and name_match:
                return

        # Формируем сообщение об ошибке
        filters = []
        if level:
            filters.append(f"level={level}")
        if logger_name:
            filters.append(f"logger={logger_name}")
        filter_str = f" (filters: {', '.join(filters)})" if filters else ""

        all_messages = "\n".join(
            f"  [{r.levelname}] {r.name}: {r.message}" for r in caplog.records
        )
        pytest.fail(
            f"Expected log message containing '{message}'{filter_str} not found.\n"
            f"Captured logs:\n{all_messages or '  (no logs captured)'}"
        )

    @staticmethod
    def assert_not_logged(
        caplog: LogCaptureFixture,
        message: str,
        level: str | None = None,
    ) -> None:
        """Проверяет что сообщение НЕ было залогировано.

        Args:
            caplog: pytest caplog fixture
            message: Подстрока которая НЕ должна присутствовать
            level: Опциональный уровень лога
        """
        for record in caplog.records:
            if message in record.message:
                if level is None or record.levelname == level.upper():
                    pytest.fail(
                        f"Unexpected log message found: [{record.levelname}] {record.message}"
                    )

    @staticmethod
    def assert_error_logged(caplog: LogCaptureFixture, error_substr: str) -> None:
        """Shortcut для проверки что ошибка была залогирована."""
        LogAssertions.assert_logged(caplog, error_substr, level="ERROR")

    @staticmethod
    def get_log_messages(
        caplog: LogCaptureFixture,
        level: str | None = None,
    ) -> list[str]:
        """Возвращает список сообщений из логов.

        Args:
            caplog: pytest caplog fixture
            level: Опциональный фильтр по уровню

        Returns:
            Список сообщений
        """
        messages = []
        for record in caplog.records:
            if level is None or record.levelname == level.upper():
                messages.append(record.message)
        return messages
