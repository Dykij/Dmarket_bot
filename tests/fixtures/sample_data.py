"""Sample HTTP responses and generated user and item data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any  # noqa: E402
from unittest.mock import AsyncMock, MagicMock  # noqa: E402

import pytest  # noqa: E402

if TYPE_CHECKING:

    pass


@pytest.fixture()
def mock_http_response() -> MagicMock:
    """Создает мок HTTP ответа для тестирования функций обработки API ошибок."""
    response = MagicMock()
    response.status_code = 200
    response.json = MagicMock(return_value={"success": True, "data": {}})
    response.text = '{"success": true, "data": {}}'
    response.headers = {"Content-Type": "application/json"}
    return response


@pytest.fixture()
def mock_http_error_response() -> MagicMock:
    """Создает мок HTTP ответа с ошибкой для тестирования обработки ошибок API."""
    response = MagicMock()
    response.status_code = 429
    response.json = MagicMock(return_value={"error": "Rate limit exceeded"})
    response.text = '{"error": "Rate limit exceeded"}'
    response.headers = {"Content-Type": "application/json", "Retry-After": "5"}
    return response


@pytest.fixture()
def mock_async_client() -> AsyncMock:
    """Создает мок для асинхронного HTTP клиента."""
    client = AsyncMock()
    client.get = AsyncMock()
    client.post = AsyncMock()
    client.put = AsyncMock()
    client.delete = AsyncMock()
    client.patch = AsyncMock()
    client.request = AsyncMock()
    return client


# =============================================================================
# УТИЛИТЫ ДЛЯ ТЕСТОВ
# =============================================================================


def generate_test_user_data() -> dict[str, Any]:
    """Генерирует тестовые данные пользователя для тестов БД."""
    return {
        "telegram_id": 123456789,
        "username": "test_user",
        "first_name": "Test",
        "last_name": "User",
        "language_code": "en",
    }


def generate_test_item_data(
    title: str = "Test Item",
    price_usd: float = 10.0,
    game: str = "csgo",
) -> dict[str, Any]:
    """Генерирует тестовые данные предмета для тестов.

    Args:
        title: Название предмета
        price_usd: Цена в USD
        game: Идентификатор игры

    Returns:
        Словарь с данными предмета
    """
    return {
        "itemId": "test_item_123",
        "title": title,
        "price": {"USD": int(price_usd * 100)},  # В центах
        "suggestedPrice": {"USD": int(price_usd * 110)},
        "gameId": game,
        "image": "https://example.com/image.png",
        "extra": {
            "exterior": "Factory New",
            "rarity": "Covert",
        },
    }


@pytest.fixture()
def mock_balance_response() -> dict[str, Any]:
    """Стандартный mock ответ баланса DMarket.

    Returns:
        Dict в формате DMarket API с балансом $1000 USD
    """
    return {
        "usd": {
            "amount": "100000",  # $1000.00 в центах
            "currency": "USD",
        },
        "dmc": {
            "amount": "50000",  # $500.00 DMC
            "currency": "DMC",
        },
    }


@pytest.fixture()
def mock_item_response() -> dict[str, Any]:
    """Стандартный mock предмет DMarket.

    Returns:
        Dict в формате DMarket API
    """
    return {
        "itemId": "test_item_123",
        "title": "AK-47 | Redline (Field-Tested)",
        "price": {"USD": "1500"},  # $15.00
        "suggestedPrice": {"USD": "1800"},  # $18.00
        "gameId": "a8db",
        "image": "https://example.com/item.png",
        "tradable": True,
        "extra": {
            "exterior": "Field-Tested",
            "rarity": "Classified",
        },
    }


@pytest.fixture()
def mock_items_list_response() -> dict[str, Any]:
    """Стандартный mock списка предметов DMarket.

    Returns:
        Dict с 5 предметами
    """
    items = []
    for i in range(5):
        price = 1000 + i * 200  # $10, $12, $14, $16, $18
        items.append({
            "itemId": f"item_{i}",
            "title": f"Test Item {i + 1}",
            "price": {"USD": str(price)},
            "suggestedPrice": {"USD": str(int(price * 1.2))},
            "gameId": "a8db",
            "tradable": True,
        })

    return {
        "objects": items,
        "total": {"items": 5},
    }


@pytest.fixture()
def mock_target_response() -> dict[str, Any]:
    """Стандартный mock таргета DMarket.

    Returns:
        Dict в формате DMarket API
    """
    return {
        "targetId": "target_123",
        "title": "AK-47 | Redline (Field-Tested)",
        "price": {"USD": "1400"},  # $14.00
        "gameId": "a8db",
        "status": "active",
        "createdAt": "2026-01-01T00:00:00Z",
    }
