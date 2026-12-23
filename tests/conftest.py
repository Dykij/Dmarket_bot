"""Глобальная конфигурация pytest для тестового окружения DMarket Bot.

Этот файл содержит:
- Настройку логирования для тестов (structlog + стандартный logging)
- Фикстуры для контроля verbosity логов
- Общие фикстуры для всех тестовых модулей
- Хуки для улучшения читаемости вывода тестов
- Интеграцию с Sentry для тестового окружения
"""

from __future__ import annotations

import logging
import os
import tempfile
import shutil
import atexit

_test_data_dir = tempfile.mkdtemp(prefix="dmarket_test_data_")
os.environ["DMARKET_DATA_DIR"] = _test_data_dir
os.environ["TELEGRAM_CHAT_ID"] = ""  # load_dotenv keeps a set variable: tests must not write to the owner's chat
os.environ["WATCHDOG_STATE_FILE"] = os.path.join(_test_data_dir, "watchdog_state.json")
os.environ["WATCHDOG_HEARTBEAT_FILE"] = os.path.join(_test_data_dir, "watchdog_heartbeat.txt")
atexit.register(shutil.rmtree, _test_data_dir, ignore_errors=True)
assert os.path.realpath(_test_data_dir) != os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")), "test data dir must never be the project data dir"

import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import TYPE_CHECKING, Any  # noqa: E402
os.environ.setdefault("MIN_SPREAD_PCT", "1.5")
os.environ.setdefault("MAX_SAME_ITEM_HOLDINGS", "2")
from unittest.mock import MagicMock  # noqa: E402

import pytest  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Generator

    from _pytest.config import Config

# =============================================================================
# НАСТРОЙКА ПУТЕЙ
# =============================================================================

# Добавляем корневую директорию проекта в sys.path
PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =============================================================================
# НАСТРОЙКА ЛОГИРОВАНИЯ ДЛЯ ТЕСТОВ
# =============================================================================


def configure_test_logging(
    level: str = "WARNING",
    enable_structlog: bool = False,
    json_format: bool = False,
) -> None:
    """Настраивает логирование для тестового окружения.

    По умолчанию подавляет низкоуровневые логи для улучшения читаемости
    вывода тестов. Можно переопределить через переменные окружения.

    Args:
        level: Уровень логирования (DEBUG, INFO, WARNING, ERROR)
        enable_structlog: Включить structlog processors
        json_format: Использовать JSON формат вывода

    Environment Variables:
        TEST_LOG_LEVEL: Переопределяет уровень логирования
        TEST_LOG_STRUCTLOG: "1" для включения structlog
        TEST_LOG_JSON: "1" для JSON формата
    """
    # Переопределение через env vars
    level = os.getenv("TEST_LOG_LEVEL", level).upper()
    enable_structlog = os.getenv("TEST_LOG_STRUCTLOG", "0") == "1" or enable_structlog
    json_format = os.getenv("TEST_LOG_JSON", "0") == "1" or json_format

    # Базовая настройка logging
    numeric_level = getattr(logging, level, logging.WARNING)

    # Формат для консоли
    if json_format:
        log_format = '{"time": "%(asctime)s", "level": "%(levelname)s", "logger": "%(name)s", "message": "%(message)s"}'
    else:
        log_format = "%(asctime)s [%(levelname)8s] %(name)s: %(message)s"

    # Настраиваем корневой логгер
    logging.basicConfig(
        level=numeric_level,
        format=log_format,
        datefmt="%H:%M:%S",
        force=True,  # Перезаписать существующую конфигурацию
    )

    # Подавляем шумные логгеры
    noisy_loggers = [
        "httpx",
        "httpcore",
        "urllib3",
        "asyncio",
        "telegram",
        "Algoosqlite",
        "sqlalchemy.engine",
        "sqlalchemy.pool",
        "vcr",
        "faker",
        "hypothesis",
    ]
    for logger_name in noisy_loggers:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    # Настраиваем structlog если включен
    if enable_structlog:
        try:
            import structlog

            processors: list[Any] = [
                structlog.stdlib.filter_by_level,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.TimeStamper(fmt="%H:%M:%S"),
                structlog.processors.StackInfoRenderer(),
            ]

            if json_format:
                processors.append(structlog.processors.JSONRenderer())
            else:
                processors.extend(
                    [
                        structlog.processors.UnicodeDecoder(),
                        structlog.dev.ConsoleRenderer(colors=sys.stdout.isatty()),
                    ]
                )

            structlog.configure(
                processors=processors,
                wrapper_class=structlog.stdlib.BoundLogger,
                logger_factory=structlog.stdlib.LoggerFactory(),
                cache_logger_on_first_use=True,
            )
        except ImportError:
            pass  # structlog не установлен


# =============================================================================
# PYTEST HOOKS
# =============================================================================


def pytest_configure(config: Config) -> None:
    """Выполняется при загрузке pytest.

    Настраивает:
    - Логирование для тестов
    - Кастомные маркеры
    - Отключает Sentry в тестах
    """
    # Отключаем Sentry во время тестов
    os.environ.setdefault("SENTRY_DSN", "")

    # Настраиваем логирование
    configure_test_logging()

    # Регистрируем дополнительные маркеры
    config.addinivalue_line(
        "markers", "log_level(level): Set logging level for this test"
    )
    config.addinivalue_line("markers", "quiet_logs: Suppress all logs during this test")
    config.addinivalue_line(
        "markers", "verbose_logs: Show all DEBUG logs during this test"
    )
    config.addinivalue_line(
        "markers", "timeout(seconds): Set custom timeout for this test"
    )


def pytest_collection_modifyitems(config: Config, items: list[pytest.Item]) -> None:
    """Автоматически применяет маркеры на основе расположения теста.

    - Тесты в performance/ и e2e/ помечаются как slow
    - Тесты в integration/ получают увеличенный таймаут
    """
    for item in items:
        # Автоматически маркируем медленные тесты
        if "/performance/" in str(item.fspath) or "/e2e/" in str(item.fspath):
            item.add_marker(pytest.mark.slow)

        if "/comprehensive/" in str(item.fspath):
            item.add_marker(pytest.mark.slow)

        # Добавляем таймаут для интеграционных тестов
        if "/integration/" in str(item.fspath):
            # Увеличенный таймаут для интеграционных тестов
            if not any(mark.name == "timeout" for mark in item.iter_markers()):
                item.add_marker(pytest.mark.timeout(60))


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Выполняется перед каждым тестом.

    Обрабатывает маркеры для управления логированием.
    """
    # Обработка маркера quiet_logs
    if item.get_closest_marker("quiet_logs"):
        logging.getLogger().setLevel(logging.CRITICAL)
        return

    # Обработка маркера verbose_logs
    if item.get_closest_marker("verbose_logs"):
        logging.getLogger().setLevel(logging.DEBUG)
        return

    # Обработка маркера log_level
    log_level_marker = item.get_closest_marker("log_level")
    if log_level_marker:
        level = log_level_marker.args[0] if log_level_marker.args else "WARNING"
        numeric_level = getattr(logging, level.upper(), logging.WARNING)
        logging.getLogger().setLevel(numeric_level)


def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Выполняется после каждого теста.

    Восстанавливает стандартный уровень логирования.
    """
    logging.getLogger().setLevel(logging.WARNING)


@pytest.fixture(autouse=True)
def _no_external_network(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    """Tests never reach DMarket, Telegram or any other host; a test that tries to fails."""
    import socket

    real = socket.getaddrinfo
    attempts: list[str] = []

    def local_only(host: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name in (None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0"):  # noqa: S104
            return real(host, *args, **kwargs)
        attempts.append(str(name))
        raise socket.gaierror(f"network is disabled in tests: {name}")

    monkeypatch.setattr(socket, "getaddrinfo", local_only)
    yield
    assert attempts == [], f"test tried to reach {sorted(set(attempts))}"


@pytest.fixture(autouse=True)
def _reset_config_singleton() -> Generator[None, None, None]:
    """Undo every change a test makes to Config.

    Modules keep the object they got from `from src.config import Config`, so it must stay the
    same object: replacing it (reset_config) left half of the modules with another Config.
    """
    import src.config as config_module

    original = config_module.Config
    saved = dict(original.__dict__)
    yield
    original.__dict__.clear()
    original.__dict__.update(saved)
    config_module.Config = original


@pytest.fixture()
def mock_sentry() -> Generator[MagicMock, None, None]:
    """Фикстура для мокирования Sentry SDK в тестах.

    Usage:
        def test_error_tracking(mock_sentry):
            # Вызываем код который отправляет ошибки в Sentry
            raise_error()
            # Проверяем что ошибка была захвачена
            mock_sentry.capture_exception.assert_called_once()
    """
    from unittest.mock import patch

    with (
        patch("sentry_sdk.capture_exception") as mock_capture_exception,
        patch("sentry_sdk.capture_message") as mock_capture_message,
        patch("sentry_sdk.add_breadcrumb") as mock_add_breadcrumb,
        patch("sentry_sdk.set_user") as mock_set_user,
        patch("sentry_sdk.push_scope") as mock_push_scope,
        patch("sentry_sdk.is_initialized", return_value=False),
    ):

        mock_sentry_obj = MagicMock()
        mock_sentry_obj.capture_exception = mock_capture_exception
        mock_sentry_obj.capture_message = mock_capture_message
        mock_sentry_obj.add_breadcrumb = mock_add_breadcrumb
        mock_sentry_obj.set_user = mock_set_user
        mock_sentry_obj.push_scope = mock_push_scope

        yield mock_sentry_obj


# =============================================================================
# ФИКСТУРЫ ДЛЯ ИЗОЛЯЦИИ ОТ CIRCUIT BREAKER
# =============================================================================


@pytest.fixture()
def disable_circuit_breaker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Отключает Circuit Breaker для изоляции тестов.

    Circuit Breaker может блокировать запросы после сбоев,
    что мешает тестированию. Эта фикстура отключает его.

    Usage:
        def test_api_call(disable_circuit_breaker):
            # CB не будет блокировать запросы
            result = await api.get_items()
    """
    try:
        # Патчим is_open чтобы всегда возвращал False (CB закрыт)
        monkeypatch.setattr(
            "src.utils.api_circuit_breaker.CircuitBreaker.is_open",
            property(lambda self: False),
        )
        # Патчим should_allow_request чтобы всегда разрешал
        monkeypatch.setattr(
            "src.utils.api_circuit_breaker.CircuitBreaker.should_allow_request",
            lambda self: True,
        )
    except (ImportError, AttributeError):
        pass  # Модуль не импортирован


@pytest.fixture()
def reset_circuit_breaker() -> Generator[None, None, None]:
    """Сбрасывает состояние Circuit Breaker до и после теста.

    Usage:
        def test_with_fresh_cb(reset_circuit_breaker):
            # CB в начальном состоянии
            ...
    """
    try:
        from src.utils.api_circuit_breaker import reset_all_circuit_breakers

        # Сбрасываем перед тестом
        reset_all_circuit_breakers()
    except ImportError:
        pass

    yield

    try:
        from src.utils.api_circuit_breaker import reset_all_circuit_breakers

        # Сбрасываем после теста
        reset_all_circuit_breakers()
    except ImportError:
        pass


# =============================================================================
# ФИКСТУРЫ ДЛЯ MOCK ДАННЫХ
# =============================================================================


@pytest.fixture(autouse=True)
def mock_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Автоматически устанавливает фиктивные переменные окружения для всех тестов.

    Это предотвращает ошибки при отсутствии реальных ключей в CI/CD окружении.
    """
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "dummy_bot_token")
    monkeypatch.setenv("DMARKET_PUBLIC_KEY", "dummy_public_key")
    monkeypatch.setenv("DMARKET_PRIVATE_KEY", "dummy_private_key")
    # Также установим PYTHONPATH если это необходимо для тестов,
    # хотя обычно pytest сам справляется с этим.
    monkeypatch.setenv("PYTHONPATH", ".")


@pytest.fixture(autouse=True)
def _reset_fee_schedule() -> Generator[None, None, None]:
    """No fee list between tests: every title costs the unknown fee."""
    from src.utils.fee_utils import set_fee_schedule

    set_fee_schedule(None)
    yield
    set_fee_schedule(None)


@pytest.fixture()
def fee_5pct(_reset_fee_schedule: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Flat 5% fee for scenarios whose prices were chosen for it and that test something else."""
    from backtest.fake_client import FakeDMarketClient
    from src.utils import fee_utils

    monkeypatch.setattr(fee_utils, "UNKNOWN_FEE_RATE", 0.05)
    monkeypatch.setattr(FakeDMarketClient, "default_fee", "0.05")


@pytest.fixture()
def no_trade_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bought items can be sold at once, so the margin is not reduced for the days of the lock."""
    from src.config import Config as BotConfig

    monkeypatch.setattr(BotConfig, "TRADE_LOCK_HOURS", 0)


@pytest.fixture(autouse=True)
def reset_ranking_regime() -> Any:
    """Audit 2026-12-13: ranking keeps a market regime across calls (module state);
    start every test from a clean state so test order does not change rankings.
    Only touches the module if it is already imported (no import side effect on Config)."""
    import sys

    def _reset() -> None:
        mod = sys.modules.get("src.core.target_sniping.ranking")
        if mod is not None:
            mod.reset_regime_state()

    _reset()
    yield
    _reset()


from tests.fixtures.log_tools import (  # noqa: E402, F401
    LogAssertions,
    capture_structlog,
    enable_debug_logs,
    log_capture,
    mock_logger,
    suppress_logs,
)
from tests.fixtures.sample_data import (  # noqa: E402, F401
    generate_test_item_data,
    generate_test_user_data,
    mock_async_client,
    mock_balance_response,
    mock_http_error_response,
    mock_http_response,
    mock_item_response,
    mock_items_list_response,
    mock_target_response,
)
