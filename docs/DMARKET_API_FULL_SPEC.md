# DMarket API - Полная спецификация

> Копия внешней документации DMarket Trading API (`https://docs.dmarket.com/v1/swagger.html`), снята 2026-01-04 (git `2026-06-03`). Не обновляется. Как бот использует API — `src/api/dmarket_api_client/AGENTS.md` и `docs/ARCHITECTURE.md` (`Current State`).

**Версия API**: v1.1.0
**Базовый URL**: `https://api.dmarket.com`
**Дата документа**: 4 января 2026 г.
**Последнее обновление**: Актуализировано с [официальной документацией](https://docs.dmarket.com/v1/swagger.html)
**Swagger/OpenAPI**: https://docs.dmarket.com/v1/swagger.html
**GitHub примеры**: https://github.com/dmarket/dm-trading-tools

> **Важные изменения API v1.1.0 (ноябрь-декабрь 2025):**
> - 🚨 **DEPRECATED**: Эндпоинт `/price-aggregator/v1/aggregated-prices` устарел → используйте `/marketplace-api/v1/aggregated-prices`
> - ✅ `/user-offers/closed` и `/user-targets/closed` поддерживают новые статусы (`reverted`, `trade_protected`) и поле `FinalizationTime`
> - ✅ Пагинация через `Cursor` вместо `Offset` для улучшенной производительности
> - ✅ Расширенная фильтрация по множественным статусам, времени завершения и времени создания
> - ✅ Аутентификация через **Ed25519** подпись (NACL библиотека) вместо HMAC-SHA256

---

## 📋 Оглавление

1. [Аутентификация](#аутентификация)
2. [Основные эндпоинты](#основные-эндпоинты)
3. [Работа с балансом](#работа-с-балансом)
4. [Маркетплейс](#маркетплейс)
5. [Таргеты (Buy Orders)](#таргеты-buy-orders)
6. [Продажа предметов](#продажа-предметов)
7. [Инвентарь](#инвентарь)
8. [История и статистика](#история-и-статистика)
9. [Коды игр](#коды-игр)
10. [Обработка ошибок](#обработка-ошибок)
11. [🌐 Справочник API (Official Swagger Dump)](#🌐-справочник-api-official-swagger-dump)

---

## 🔐 Аутентификация

### Методы аутентификации

DMarket API поддерживает два метода аутентификации:

1. **Ed25519** (рекомендуется) - использует NACL библиотеку для подписи
2. **HMAC-SHA256** (legacy) - для обратной совместимости

### Необходимые заголовки

```
X-Api-Key: <публичный ключ>
X-Sign-Date: <timestamp в секундах>
X-Request-Sign: <подпись>
```

### Генерация подписи (Ed25519 - рекомендуется)

```python
import nacl.signing
import nacl.encoding

def generate_ed25519_signature(
    secret_key: str,
    timestamp: str,
    method: str,
    path: str,
    body: str = ""
) -> str:
    """Генерация подписи с использованием Ed25519."""
    # Строка для подписи
    string_to_sign = f"{timestamp}{method}{path}{body}"

    # Декодирование секретного ключа (hex формат)
    signing_key = nacl.signing.SigningKey(
        bytes.fromhex(secret_key)
    )

    # Подпись
    signed = signing_key.sign(string_to_sign.encode('utf-8'))

    return signed.signature.hex()
```

### Генерация подписи (HMAC-SHA256 - legacy)

### Генерация подписи (HMAC-SHA256 - legacy)

1. Создать строку для подписи:
   ```
   string_to_sign = timestamp + HTTP_METHOD + PATH + BODY
   ```

   Пример:
   ```
   1605619994GET/account/v1/balance
   ```

2. Создать HMAC-SHA256 подпись с секретным ключом:
   ```python
   import hmac
   import hashlib

   signature = hmac.new(
       secret_key.encode('utf-8'),
       string_to_sign.encode('utf-8'),
       hashlib.sha256
   ).hexdigest()
   ```

3. Добавить заголовки к запросу

**Важно**: Timestamp не должен отличаться от текущего времени более чем на **2 минуты**.

---

## 🎯 Основные эндпоинты

### Аккаунт

#### Получить профиль пользователя
```http
GET /account/v1/user
```

**Ответ**:
```json
{
  "id": "string",
  "username": "string",
  "email": "string",
  "settings": {
    "targetsLimit": 0
  }
}
```

#### Получить баланс
```http
GET /account/v1/balance
```

**Ответ (новый формат - январь 2026)**:

> ⚠️ **Важно**: API теперь возвращает баланс в **долларах** в поле `balance`, а не в центах в поле `usd`.

```json
{
  "balance": 12.34,
  "Available_balance": 10.00,
  "total_balance": 12.34,
  "error": false,
  "has_funds": true,
  "usd": {"amount": 1234}
}
```

| Поле | Тип | Описание |
|------|-----|----------|
| `balance` | float | Баланс в долларах (основное поле) |
| `Available_balance` | float | Доступный баланс в долларах |
| `total_balance` | float | Общий баланс включая заблокированные средства |
| `has_funds` | boolean | Достаточно ли средств (balance >= $1.00) |
| `usd.amount` | integer | Legacy: баланс в центах для обратной совместимости |

**Пример использования**:
```python
# Новый формат (рекомендуется)
balance_data = await api.get_balance()
balance_usd = balance_data["balance"]  # Уже в долларах

# Legacy формат (deprecated)
balance_cents = balance_data["usd"]["amount"]
balance_usd = balance_cents / 100
```

**Legacy ответ** (deprecated, для обратной совместимости):
```json
{
  "usd": "1234",
  "usdAvailableToWithdraw": "1000",
  "dmc": "5000",
  "dmcAvailableToWithdraw": "4500"
}
```

---

## 💰 Работа с балансом

### Формат цен

**Важно**: Все цены в API указываются в **центах** для USD.

- `$1.00` = `100` (центов)
- `$10.50` = `1050` (центов)
- `$0.05` = `5` (центов)

### Конвертация цен

```python
# Доллары -> центы
price_cents = int(price_usd * 100)

# Центы -> доллары
price_usd = price_cents / 100
```

---

## 🛒 Маркетплейс

### Получить список предметов на маркете
```http
GET /exchange/v1/market/items
```

**Параметры**:
| Параметр    | Тип     | Описание                      | Обязательный           |
| ----------- | ------- | ----------------------------- | ---------------------- |
| `gameId`    | string  | Код игры                      | ✅ Да                   |
| `limit`     | integer | Лимит результатов (макс: 100) | Нет (по умолчанию: 50) |
| `offset`    | integer | Смещение для пагинации        | Нет (по умолчанию: 0)  |
| `currency`  | string  | Валюта                        | ✅ Да                   |
| `priceFrom` | integer | Минимальная цена (в центах)   | Нет                    |
| `priceTo`   | integer | Максимальная цена (в центах)  | Нет                    |
| `title`     | string  | Фильтр по названию            | Нет                    |
| `orderBy`   | string  | Сортировка                    | Нет                    |
| `orderDir`  | string  | Направление (asc/desc)        | Нет                    |
| `cursor`    | string  | Курсор для следующей страницы | Нет                    |

**Коды игр**:
- CS:GO (CS2): `a8db`
- Dota 2: `9a92`
- Team Fortress 2: `tf2`
- Rust: `rust`

**Пример запроса**:
```http
GET /exchange/v1/market/items?gameId=a8db&limit=100&currency=USD&priceFrom=100&priceTo=5000&orderBy=price&orderDir=asc
```

**Ответ**:
```json
{
  "cursor": "next_page_token",
  "objects": [
    {
      "itemId": "unique_item_id",
      "title": "AK-47 | Redline (Field-Tested)",
      "price": {
        "USD": "1250"
      },
      "suggestedPrice": {
        "USD": "1300"
      },
      "imageUrl": "https://...",
      "extra": {
        "category": "Rifle",
        "exterior": "Field-Tested",
        "rarity": "Classified",
        "popularity": 0.85
      }
    }
  ],
  "total": 1500
}
```

### Получить агрегированные цены
```http
POST /marketplace-api/v1/aggregated-prices
```

**Назначение**: Получить агрегированные данные о ценах для списка предметов, включая лучшие цены покупки (order) и продажи (offer), а также количество заявок.

**Тело запроса**:
```json
{
  "filter": {
    "game": "csgo",
    "titles": ["AK-47 | Redline (Field-Tested)", "AWP | Asiimov (Field-Tested)"]
  },
  "limit": "100",
  "cursor": ""
}
```

**Параметры запроса**:
| Параметр          | Тип    | Описание                                       |
| ----------------- | ------ | ---------------------------------------------- |
| `filter.game`     | string | Идентификатор игры (csgo, dota2, tf2, rust)    |
| `filter.titles[]` | array  | Список точных названий предметов для агрегации |
| `limit`           | string | Лимит результатов на странице                  |
| `cursor`          | string | Курсор для пагинации                           |

**Ответ**:
```json
{
  "aggregatedPrices": [
    {
      "title": "AK-47 | Redline (Field-Tested)",
      "orderBestPrice": "1200",
      "orderCount": 15,
      "offerBestPrice": "1250",
      "offerCount": 23
    }
  ],
  "nextCursor": "..."
}
```

**Описание полей ответа**:
- `orderBestPrice` - лучшая цена покупки (buy order)
- `orderCount` - количество активных заявок на покупку
- `offerBestPrice` - лучшая цена продажи
- `offerCount` - количество активных предложений

### Получить предложения по названию
```http
GET /exchange/v1/offers-by-title?Title={title}&Limit=100
```

**Ответ**:
```json
{
  "objects": [
    {
      "itemId": "...",
      "price": {"USD": "1250"},
      "title": "AK-47 | Redline (Field-Tested)"
    }
  ],
  "total": 45,
  "cursor": "..."
}
```

---

## 🎯 Таргеты (Buy Orders)

### Что такое таргеты?

**Таргеты** (targets) — это **заявки на покупку** предметов по указанной цене. Когда продавец выставляет предмет, который соответствует вашему таргету, происходит автоматическая покупка по вашей цене.

### Преимущества таргетов:
- ✅ Покупка по вашей цене (не переплачиваете)
- ✅ Автоматическое исполнение при появлении подходящего предмета
- ✅ Возможность указать специфические атрибуты (float, pattern, phase)
- ✅ Приоритет покупки перед обычными предложениями

### Создать таргеты
```http
POST /marketplace-api/v1/user-targets/create
```

**Тело запроса**:
```json
{
  "GameID": "a8db",
  "Targets": [
    {
      "Title": "AK-47 | Redline (Field-Tested)",
      "Amount": 5,
      "Price": {
        "Amount": 1200,
        "Currency": "USD"
      },
      "Attrs": {
        "floatPartValue": 0.25,
        "phase": "Phase 2",
        "paintSeed": 123
      }
    }
  ]
}
```

**Важные поля**:
- `Title` - Полное название предмета
- `Amount` - Количество предметов (макс: 100)
- `Price.Amount` - Цена в **центах**
- `Attrs` - Дополнительные атрибуты (опционально):
  - `floatPartValue` - Float значение (например, 0.15 для FN)
  - `phase` - Фаза допплера (для Doppler ножей)
  - `paintSeed` - Паттерн (для Case Hardened)

**Ограничения**:
- Максимум 100 таргетов в одном запросе
- Максимум `Amount` = 100 для одного таргета
- Лимит таргетов для каждой игры индивидуален (см. `settings.targetsLimit`)

**Ответ**:
```json
{
  "Result": [
    {
      "TargetID": "unique_target_id",
      "Title": "AK-47 | Redline (Field-Tested)",
      "Status": "Created"
    }
  ]
}
```

### Получить список таргетов
```http
GET /marketplace-api/v1/user-targets
```

**Параметры**:
| Параметр                 | Описание                                              |
| ------------------------ | ----------------------------------------------------- |
| `GameID`                 | Код игры                                              |
| `BasicFilters.Status`    | Статус: `TargetStatusActive` / `TargetStatusInactive` |
| `BasicFilters.Title`     | Фильтр по названию                                    |
| `BasicFilters.PriceFrom` | Минимальная цена                                      |
| `BasicFilters.PriceTo`   | Максимальная цена                                     |
| `Limit`                  | Лимит результатов                                     |
| `Offset`                 | Смещение                                              |
| `Cursor`                 | Курсор пагинации                                      |

**Ответ**:
```json
{
  "Items": [
    {
      "TargetID": "...",
      "Title": "AK-47 | Redline (Field-Tested)",
      "Amount": 5,
      "Price": {"Amount": 1200, "Currency": "USD"},
      "Status": "TargetStatusActive",
      "CreatedAt": 1699876543
    }
  ],
  "Total": "15",
  "Cursor": "..."
}
```

### Найти таргеты по названию предмета
```http
GET /marketplace-api/v1/targets-by-title/{game_id}/{title}
```

**Назначение**: Получить агрегированные заявки на покупку (buy orders/targets) для конкретной игры и названия предмета. Используется для оценки текущего спроса: сколько заявок существует и по каким ценам.

**Параметры пути**:
| Параметр  | Тип    | Описание                                      |
| --------- | ------ | --------------------------------------------- |
| `game_id` | string | Идентификатор игры (csgo, dota2, tf2, rust)   |
| `title`   | string | Точное название предмета в игре (URL-encoded) |

**Пример запроса**:
```http
GET /marketplace-api/v1/targets-by-title/csgo/AK-47%20%7C%20Redline%20(Field-Tested)
```

**Ответ**:
```json
{
  "orders": [
    {
      "amount": 10,
      "price": "1200",
      "title": "AK-47 | Redline (Field-Tested)",
      "attributes": {
        "exterior": "Field-Tested"
      }
    }
  ]
}
```

**Описание полей ответа**:
- `amount` - количество запрашиваемых предметов
- `price` - лучшая цена для этого названия и атрибутов (в центах)
- `title` - название предмета
- `attributes` - параметры качества/редкости (зависит от игры)

### Удалить таргеты
```http
POST /marketplace-api/v1/user-targets/delete
```

**Тело запроса**:
```json
{
  "Targets": [
    {
      "TargetID": "target_id_1"
    },
    {
      "TargetID": "target_id_2"
    }
  ]
}
```

**Ответ**:
```json
{
  "Result": [
    {
      "TargetID": "target_id_1",
      "Status": "Deleted"
    }
  ]
}
```

### Получить историю закрытых таргетов
```http
GET /marketplace-api/v1/user-targets/closed
```

**Параметры**:
| Параметр             | Описание                                      |
| -------------------- | --------------------------------------------- |
| `Limit`              | Лимит результатов                             |
| `OrderDir`           | `asc` / `desc`                                |
| `TargetCreated.From` | Фильтр по дате создания (timestamp)           |
| `TargetCreated.To`   | Фильтр по дате создания (timestamp)           |
| `TargetClosed.From`  | Фильтр по дате закрытия                       |
| `TargetClosed.To`    | Фильтр по дате закрытия                       |
| `Status`             | `successful` / `reverted` / `trade_protected` |
| `Cursor`             | Курсор пагинации                              |

**Ответ**:
```json
{
  "Trades": [
    {
      "TargetID": "...",
      "Title": "AK-47 | Redline (Field-Tested)",
      "Price": {"Amount": 1200, "Currency": "USD"},
      "Status": "successful",
      "ClosedAt": 1699876543,
      "CreatedAt": 1699870000
    }
  ],
  "Total": "50",
  "Cursor": "..."
}
```

---

## 📦 Продажа предметов

### Получить инвентарь пользователя
```http
GET /marketplace-api/v1/user-inventory
```

**Параметры**:
| Параметр                    | Описание                                |
| --------------------------- | --------------------------------------- |
| `GameID`                    | Код игры                                |
| `BasicFilters.Title`        | Фильтр по названию                      |
| `BasicFilters.InMarket`     | Только предметы на маркете (true/false) |
| `BasicFilters.HasSteamLock` | Фильтр по Steam trade-lock              |
| `Limit`                     | Лимит результатов                       |
| `Offset`                    | Смещение                                |

**Ответ**:
```json
{
  "Items": [
    {
      "ItemID": "...",
      "Title": "AK-47 | Redline (Field-Tested)",
      "Image": "https://...",
      "Price": {"USD": "1300"},
      "InMarket": false,
      "Attributes": {
        "exterior": "Field-Tested",
        "floatValue": "0.25"
      }
    }
  ],
  "Total": "45",
  "Cursor": "..."
}
```

### Создать предложения (выставить на продажу)
```http
POST /marketplace-api/v1/user-offers/create
```

**Тело запроса**:
```json
{
  "Offers": [
    {
      "AssetID": "asset_id_from_inventory",
      "Price": {
        "Amount": 1300,
        "Currency": "USD"
      }
    }
  ]
}
```

**Ответ**:
```json
{
  "Result": [
    {
      "OfferID": "offer_id",
      "AssetID": "asset_id",
      "Status": "Created"
    }
  ]
}
```

### Получить список предложений пользователя
```http
GET /marketplace-api/v1/user-offers
```

**Параметры**:
| Параметр                 | Описание                                                        |
| ------------------------ | --------------------------------------------------------------- |
| `GameID`                 | Код игры                                                        |
| `Status`                 | `OfferStatusActive` / `OfferStatusSold` / `OfferStatusInactive` |
| `BasicFilters.PriceFrom` | Мин. цена                                                       |
| `BasicFilters.PriceTo`   | Макс. цена                                                      |
| `Limit`                  | Лимит                                                           |
| `Offset`                 | Смещение                                                        |

**Ответ**:
```json
{
  "Items": [
    {
      "OfferID": "...",
      "AssetID": "...",
      "Title": "AK-47 | Redline (Field-Tested)",
      "Price": {"Amount": 1300, "Currency": "USD"},
      "Status": "OfferStatusActive",
      "CreatedDate": 1699876543
    }
  ],
  "Total": "10"
}
```

### Изменить цену предложения
```http
POST /marketplace-api/v1/user-offers/edit
```

**Тело запроса**:
```json
{
  "Offers": [
    {
      "OfferID": "offer_id",
      "Price": {
        "Amount": 1400,
        "Currency": "USD"
      }
    }
  ]
}
```

### Удалить предложения
```http
DELETE /exchange/v1/offers
```

**Тело запроса**:
```json
{
  "force": true,
  "objects": [
    {
      "offerId": "offer_id_1"
    },
    {
      "offerId": "offer_id_2"
    }
  ]
}
```

---

## 🛍️ Покупка предметов

### Купить предметы
```http
PATCH /exchange/v1/offers-buy
```

**Тело запроса**:
```json
{
  "offers": [
    {
      "offerId": "offer_id_to_buy",
      "price": {
        "amount": 1250,
        "currency": "USD"
      }
    }
  ]
}
```

**Ответ**:
```json
{
  "orderId": "order_id",
  "status": "TxPending",
  "txId": "transaction_id",
  "dmOffersStatus": {
    "offer_id": {
      "status": "Success"
    }
  }
}
```

**Статусы транзакции**:
- `TxPending` - В обработке
- `TxSuccess` - Успешно
- `Txfailed` - Ошибка

---

## 📊 История и статистика

### Получить историю продаж предмета
```http
GET /trade-aggregator/v1/last-sales
```

**Параметры**:
| Параметр          | Описание                         |
| ----------------- | -------------------------------- |
| `gameId`          | Код игры (обязательно)           |
| `title`           | Название предмета (обязательно)  |
| `filters`         | Фильтры (exterior, phase, float) |
| `txOperationType` | Тип операции: `Target` / `Offer` |
| `limit`           | Лимит (1-20)                     |
| `offset`          | Смещение                         |

**Пример**:
```http
GET /trade-aggregator/v1/last-sales?gameId=a8db&title=AK-47%20%7C%20Redline%20(Field-Tested)&limit=10
```

**Ответ**:
```json
{
  "sales": [
    {
      "price": "1250",
      "date": 1699876543,
      "txOperationType": "Offer"
    }
  ]
}
```

### Получить агрегированные продажи (Batch Last Sales)
```http
POST /trade-aggregator/v1/batch-last-sales
```

**Назначение**: Получение истории продаж для нескольких предметов одним запросом.

**Тело запроса**:
```json
{
  "GameID": "a8db",
  "Titles": [
    "AK-47 | Redline (Field-Tested)",
    "AWP | Asiimov (Field-Tested)"
  ],
  "Limit": 10
}
```

**Ответ**:
```json
{
  "Result": [
    {
      "Title": "AK-47 | Redline (Field-Tested)",
      "Sales": [...]
    }
  ]
}
```

### Получить историю закрытых предложений
```http
GET /marketplace-api/v1/user-offers/closed
```

**Параметры** (аналогично `/user-targets/closed`):
- `Limit`, `OrderDir`, `OfferCreated.From/To`, `OfferClosed.From/To`, `Status`, `Cursor`

---

## 🎮 Коды игр

| Игра            | gameId | Описание                        |
| --------------- | ------ | ------------------------------- |
| CS:GO / CS2     | `a8db` | Counter-Strike (основной рынок) |
| Dota 2          | `9a92` | Dota 2                          |
| Team Fortress 2 | `tf2`  | TF2                             |
| Rust            | `rust` | Rust                            |

---

## ⚠️ Обработка ошибок

### Коды ошибок HTTP

| Код | Описание               | Действие                             |
| --- | ---------------------- | ------------------------------------ |
| 200 | Успех                  | -                                    |
| 400 | Неверный запрос        | Проверить параметры                  |
| 401 | Не авторизован         | Проверить API ключи и подпись        |
| 404 | Не найдено             | Проверить эндпоинт и параметры       |
| 429 | Слишком много запросов | Подождать (см. `Retry-After` header) |
| 500 | Ошибка сервера         | Повторить запрос позже               |
| 502 | Bad Gateway            | Повторить запрос                     |
| 503 | Сервис недоступен      | Повторить запрос позже               |

### Формат ошибки

```json
{
  "error": {
    "code": "ErrorCode",
    "message": "Описание ошибки"
  }
}
```

### Rate Limiting

DMarket применяет ограничение частоты запросов:
- **~30 запросов в минуту** для большинства эндпоинтов
- При превышении возвращается HTTP 429
- Рекомендуется использовать exponential backoff

**Пример обработки**:
```python
if response.status_code == 429:
    retry_after = int(response.headers.get('Retry-After', 60))
    await asyncio.sleep(retry_after)
    # Повторить запрос
```

---

## 🔄 Лучшие практики

### 1. Используйте пагинацию
Для больших списков используйте `cursor` вместо `offset`:
```python
cursor = None
while True:
    response = await api.get_market_items(cursor=cursor)
    items = response.get('objects', [])
    if not items:
        break
    cursor = response.get('cursor')
    if not cursor:
        break
```

### 2. Кэшируйте данные
Кэшируйте метаданные маркета и редко меняющиеся данные:
- Список игр
- Категории предметов
- Редкости и экстерьеры

### 3. Обрабатывайте ошибки
Всегда обрабатывайте ошибки и используйте retry логику:
```python
@retry(stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=10))
async def api_call():
    # API запрос
    pass
```

### 4. Используйте WebSocket для реалтайм данных
Для мониторинга цен в реальном времени используйте WebSocket вместо polling.

### 5. Валидируйте входные данные
Проверяйте данные перед отправкой:
- Цены должны быть > 0
- `gameId` должен быть корректным
- `Title` должен точно совпадать с названием предмета

---

## 📝 Примеры использования

### Пример 1: Поиск арбитражных возможностей

```python
async def find_arbitrage(api_client, game='a8db', min_profit_percent=5.0):
    # Получаем предметы с рынка
    items = await api_client.get_market_items(
        game=game,
        limit=100,
        price_from=100,  # От $1
        price_to=10000,  # До $100
        sort='price'
    )

    opportunities = []
    for item in items.get('objects', []):
        buy_price = item['price']['USD'] / 100
        suggested_price = item.get('suggestedPrice', {}).get('USD', 0) / 100

        if suggested_price > buy_price:
            profit = suggested_price * 0.93 - buy_price  # С учетом 7% комиссии
            profit_percent = (profit / buy_price) * 100

            if profit_percent >= min_profit_percent:
                opportunities.append({
                    'title': item['title'],
                    'buy_price': buy_price,
                    'sell_price': suggested_price,
                    'profit': profit,
                    'profit_percent': profit_percent
                })

    return sorted(opportunities, key=lambda x: x['profit_percent'], reverse=True)
```

### Пример 2: Создание таргетов для популярных скинов

```python
async def create_smart_targets(api_client, game='a8db'):
    # Популярные скины CS:GO
    popular_skins = [
        "AK-47 | Redline (Field-Tested)",
        "AWP | Asiimov (Field-Tested)",
        "M4A4 | Howl (Field-Tested)"
    ]

    targets = []
    for skin in popular_skins:
        # Получаем среднюю цену
        aggregated = await api_client.get_aggregated_prices(
            game=game,
            titles=[skin]
        )

        if aggregated.get('aggregatedPrices'):
            best_offer = int(aggregated['aggregatedPrices'][0]['offerBestPrice'])
            target_price = int(best_offer * 0.95)  # На 5% ниже лучшего предложения

            targets.append({
                'Title': skin,
                'Amount': 1,
                'Price': {
                    'Amount': target_price,
                    'Currency': 'USD'
                }
            })

    # Создаем таргеты
    result = await api_client.create_targets(game=game, targets=targets)
    return result
```

### Пример 3: Автоматическая торговля

```python
async def auto_trade(api_client, game='a8db', balance_limit=50.0):
    # Проверяем баланс
    balance_data = await api_client.get_balance()
    balance = float(balance_data['usd']) / 100

    if balance < balance_limit:
        return {'error': 'Insufficient balance'}

    # Ищем выгодные предложения
    opportunities = await find_arbitrage(api_client, game=game, min_profit_percent=10.0)

    results = []
    for opp in opportunities[:5]:  # Берем топ-5
        # Покупаем
        buy_result = await api_client.buy_item(
            item_id=opp['item_id'],
            price=opp['buy_price']
        )

        if buy_result.get('success'):
            # Выставляем на продажу
            sell_result = await api_client.sell_item(
                item_id=buy_result['new_item_id'],
                price=opp['sell_price']
            )

            results.append({
                'item': opp['title'],
                'bought': buy_result.get('success'),
                'listed': sell_result.get('success'),
                'expected_profit': opp['profit']
            })

        # Задержка между сделками
        await asyncio.sleep(2)

    return results
```

---

## 📚 Дополнительные ресурсы

- **Официальная документация**: https://docs.dmarket.com/v1/swagger.html
- **FAQ**: https://dmarket.com/faq#tradingAPI
- **GitHub примеры**: https://github.com/dmarket/dm-trading-tools
- **Поддержка**: support@dmarket.com

---

## 🆕 Новые возможности API v1.1.0

### 1. Aggregated Prices API

Новый эндпоинт для получения агрегированных данных о ценах:
- **POST** `/marketplace-api/v1/aggregated-prices`
- Позволяет получить лучшие цены покупки и продажи для списка предметов
- Включает количество активных заявок (orderCount, offerCount)
- Поддерживает пагинацию для больших запросов

**Преимущества**:
- Быстрая оценка глубины рынка
- Массовая проверка цен (до 100+ предметов за запрос)
- Оптимизировано для арбитражных стратегий

### 2. Targets by Title API

Новый эндпоинт для поиска таргетов по названию:
- **GET** `/marketplace-api/v1/targets-by-title/{game_id}/{title}`
- Показывает все активные заявки на покупку для конкретного предмета
- Полезно для анализа спроса и конкуренции

**Применение**:
- Оценка текущего спроса на предмет
- Определение оптимальной цены для таргета
- Анализ конкуренции среди покупателей

### 3. Enhanced Filtering & Pagination

Улучшенная система фильтрации для всех списковых эндпоинтов:
- Поддержка cursor-based пагинации (более эффективно для больших наборов данных)
- Расширенные фильтры для инвентаря (SteamLockDays, AssetID arrays)
- Улучшенная сортировка (SortType параметры)

### 4. Deposit & Withdraw Operations

Новые эндпоинты для управления переводами:
- **POST** `/marketplace-api/v1/deposit-assets` - перевод предметов из Steam
- **GET** `/marketplace-api/v1/deposit-status/{DepositID}` - статус депозита
- **POST** `/exchange/v1/withdraw-assets` - вывод предметов в Steam

**Статусы операций**:
- `TransferStatusPending` - в обработке
- `TransferStatusCompleted` - завершено
- `TransferStatusfailed` - ошибка

### 5. Inventory Sync

Синхронизация инвентаря с внешними платформами:
- **POST** `/marketplace-api/v1/user-inventory/sync`
- Обновление данных инвентаря из Steam
- Поддержка различных типов синхронизации

---

## 📊 Новые примеры использования API v1.1.0

### Пример 1: Массовая проверка цен для арбитража

```python
async def check_arbitrage_opportunities(api_client, items_to_check):
    """Проверить несколько предметов на арбитражные возможности."""

    # Получить агрегированные цены
    result = await api_client.get_aggregated_prices(
        game='csgo',
        titles=[item['title'] for item in items_to_check],
        limit=100
    )

    opportunities = []
    for price_data in result.get('aggregatedPrices', []):
        offer_price = int(price_data['offerBestPrice']) / 100  # в USD
        order_price = int(price_data['orderBestPrice']) / 100  # в USD

        # Рассчитать потенциальную прибыль (с учетом 7% комиссии)
        potential_profit = (offer_price * 0.93) - order_price

        if potential_profit > 0:
            opportunities.append({
                'title': price_data['title'],
                'buy_price': order_price,
                'sell_price': offer_price,
                'profit': potential_profit,
                'profit_percent': (potential_profit / order_price) * 100,
                'liquidity': {
                    'buy_orders': price_data['orderCount'],
                    'sell_offers': price_data['offerCount']
                }
            })

    return sorted(opportunities, key=lambda x: x['profit_percent'], reverse=True)
```

### Пример 2: Умное создание таргетов на основе рыночных данных

```python
async def create_smart_targets(api_client, game='csgo'):
    """Создать таргеты на основе анализа конкуренции."""

    popular_items = [
        "AK-47 | Redline (Field-Tested)",
        "AWP | Asiimov (Field-Tested)",
        "M4A4 | Howl (Field-Tested)"
    ]

    targets_to_create = []

    for item_title in popular_items:
        # Проверить существующие таргеты
        existing_targets = await api_client.get_targets_by_title(
            game_id=game,
            title=item_title
        )

        # Получить текущие цены
        prices = await api_client.get_aggregated_prices(
            game=game,
            titles=[item_title]
        )

        if prices.get('aggregatedPrices'):
            price_info = prices['aggregatedPrices'][0]
            best_order = int(price_info['orderBestPrice'])
            best_offer = int(price_info['offerBestPrice'])

            # Установить цену чуть выше лучшего текущего order
            # но ниже лучшего offer для арбитража
            target_price = min(best_order + 10, best_offer - 50)  # +$0.10, но -$0.50 от offer

            if target_price > best_order:
                targets_to_create.append({
                    'Title': item_title,
                    'Amount': 1,
                    'Price': {
                        'Amount': target_price,
                        'Currency': 'USD'
                    }
                })

    # Создать все таргеты одним запросом
    if targets_to_create:
        result = await api_client.create_targets(
            game=game,
            targets=targets_to_create
        )
        return result
```

### Пример 3: Мониторинг депозита предметов

```python
async def deposit_and_monitor(api_client, asset_ids):
    """Перевести предметы из Steam и отслеживать статус."""

    # Инициировать депозит
    deposit_result = await api_client.deposit_assets(
        asset_ids=asset_ids
    )

    deposit_id = deposit_result.get('DepositID')

    if not deposit_id:
        raise ValueError("failed to initiate deposit")

    # Мониторинг статуса
    max_attempts = 30
    attempt = 0

    while attempt < max_attempts:
        status = await api_client.get_deposit_status(deposit_id)

        if status['Status'] == 'TransferStatusCompleted':
            return {
                'success': True,
                'deposit_id': deposit_id,
                'assets': status.get('Assets', [])
            }
        elif status['Status'] == 'TransferStatusfailed':
            return {
                'success': False,
                'error': status.get('Error'),
                'deposit_id': deposit_id
            }

        # Ожидание перед следующей проверкой
        await asyncio.sleep(10)
        attempt += 1

    return {
        'success': False,
        'error': 'Timeout waiting for deposit completion',
        'deposit_id': deposit_id
    }
```

---

## 🔄 Изменения и миграция с предыдущих версий

### Изменения в v1.1.0

1. **Cursor-based пагинация**:
   - Старый метод: `offset` + `limit`
   - Новый метод: `cursor` + `limit`
   - Преимущество: более стабильная пагинация для больших данных

2. **Расширенные фильтры**:
   - Добавлены новые параметры фильтрации
   - Улучшена поддержка атрибутов предметов
   - Поддержка массовых операций

3. **Новые статусы**:
   - Добавлены `TransferStatus` для депозитов
   - Расширены статусы для targets и offers

### Миграция с v1.0

**Изменение пагинации** (рекомендуется):
```python
# Старый метод (v1.0)
offset = 0
while True:
    items = await api.get_market_items(game='csgo', offset=offset, limit=100)
    if not items['objects']:
        break
    offset += 100

# Новый метод (v1.1.0) - рекомендуется
cursor = None
while True:
    items = await api.get_market_items(game='csgo', cursor=cursor, limit=100)
    if not items['objects']:
        break
    cursor = items.get('cursor')
    if not cursor:
        break
```

**Использование aggregated prices**:
```python
# Старый метод - множественные запросы
for item_title in items:
    offers = await api.get_offers_by_title(title=item_title)
    targets = await api.get_targets_by_title(game, item_title)
    # Обработка...

# Новый метод - один запрос
prices = await api.get_aggregated_prices(
    game='csgo',
    titles=items
)
# Вся информация в одном ответе
```

---

## 📝 Best Practices для API v1.1.0

### 1. Эффективное использование aggregated prices

✅ **Правильно** - пакетные запросы:
```python
# Проверить до 100 предметов за раз
titles = get_items_to_check()[:100]
prices = await api.get_aggregated_prices(game='csgo', titles=titles)
```

❌ **Неправильно** - много отдельных запросов:
```python
for title in titles:
    price = await api.get_aggregated_prices(game='csgo', titles=[title])
```

### 2. Использование cursor для больших данных

✅ **Правильно**:
```python
all_items = []
cursor = None
while True:
    response = await api.get_user_inventory(game='csgo', cursor=cursor, limit=100)
    all_items.extend(response['Items'])
    cursor = response.get('Cursor')
    if not cursor:
        break
```

### 3. Оптимизация запросов на таргеты

✅ **Правильно** - проверить перед созданием:
```python
# Сначала проверить существующие
existing = await api.get_targets_by_title(game='csgo', title=item_title)
if not existing['orders']:
    # Только тогда создавать новый
    await api.create_targets(...)
```

### 4. Мониторинг статусов операций

✅ **Правильно** - с таймаутом и экспоненциальной задержкой:
```python
async def wait_for_deposit(deposit_id, max_wait=300):
    start_time = time.time()
    delay = 5

    while time.time() - start_time < max_wait:
        status = await api.get_deposit_status(deposit_id)
        if status['Status'] != 'TransferStatusPending':
            return status

        await asyncio.sleep(delay)
        delay = min(delay * 1.5, 30)  # Экспоненциальная задержка до 30 сек
```

---

## 📚 Дополнительные ресурсы

- **Официальная документация (Swagger)**: https://docs.dmarket.com/v1/swagger.html
- **OpenAPI JSON спецификация**: https://docs.dmarket.com/v1/trading.swagger.json
- **GitHub примеры**: https://github.com/dmarket/dm-trading-tools
- **FAQ**: https://dmarket.com/faq#tradingAPI
- **Help Center - Trading API**: https://support.dmarket.com/hc/en-us/sections/25122832532241-Trading-API
- **Блог с обновлениями**: https://dmarket.com/blog/product-updates/
- **Поддержка**: support@dmarket.com

---

**Документация актуальна на 28 декабря 2025 г. Всегда проверяйте официальную документацию DMarket для получения последних обновлений API.**


## 🌐 Справочник API (Official Swagger Dump)

- AccountgetGet user profilegetGet account balance
- getGet user profile
- getGet account balance
- Sell ItemspostDeposit assetsgetGet deposit statusgetList user offerspostBatch create offerspostBatch update offerspostBatch delete offersgetList market items
- postDeposit assets
- getGet deposit status
- getList user offers
- postBatch create offers
- postBatch update offers
- postBatch delete offers
- getList market items
- Inventory/itemsgetList user inventorypostSync inventory with SteampostWithdraw assetsgetList user items by gamegetList low-fee items
- getList user inventory
- postSync inventory with Steam
- postWithdraw assets
- getList user items by game
- getList low-fee items
- Sold user itemsgetList user closed offers
- getList user closed offers
- Buy itemsgetList offers by titlegetFind buy orders (targets) by item titlepostGet aggregated market prices for item titlesgetList user targetsgetList user closed targetspostCreate targetspostRemove targetspatchBuy offers
- getList offers by title
- getFind buy orders (targets) by item title
- postGet aggregated market prices for item titles
- getList user targets
- getList user closed targets
- postCreate targets
- postRemove targets
- patchBuy offers
- AggregatorgetGet item sales history
- getGet item sales history
- getGet user profile
- getGet account balance
- postDeposit assets
- getGet deposit status
- getList user offers
- postBatch create offers
- postBatch update offers
- postBatch delete offers
- getList market items
- getList user inventory
- postSync inventory with Steam
- postWithdraw assets
- getList user items by game
- getList low-fee items
- getList user closed offers
- getList offers by title
- getFind buy orders (targets) by item title
- postGet aggregated market prices for item titles
- getList user targets
- getList user closed targets
- postCreate targets
- postRemove targets
- patchBuy offers
- getGet item sales history
[API docs by Redocly](https://redocly.com/redoc/)

Download OpenAPI specification:
Welcome to the DMarket Trading API section. Our JSON-based API enables you to manage your DMarket inventory through the methods featured below. In order to use the API, please generate your personal API keys in the account settings.
Request signature instructions
A valid HTTP request to the trading API must include 3 request headers:
1. X-Api-Key: public key (must be a hex string in lowercase)
To get you your own public key, use [https://dmarket.com/](https://dmarket.com/) (details : [https://dmarket.com/faq#tradingAPI](https://dmarket.com/faq#tradingAPI))

2. X-Sign-Date: timestamp or current time
Example: 1605619994. Must not be older than 2 minutes from the request time.

3. X-Request-Sign: signature

X-Api-Key: public key (must be a hex string in lowercase) To get you your own public key, use [https://dmarket.com/](https://dmarket.com/) (details : [https://dmarket.com/faq#tradingAPI](https://dmarket.com/faq#tradingAPI))
X-Sign-Date: timestamp or current time Example: 1605619994. Must not be older than 2 minutes from the request time.
X-Request-Sign: signature
The SHA256 signature scheme is used for signing requests and proving items’ origin and ownership through public-private key pairs. Private and public keys diversification is aimed to provide secure back-to-back communication and the ability to rotate keys in case of security breaches on any side of the integration.
To make a signature, take the following steps:
1. Build non-signed string formula (HTTP Method) + (Route path + HTTP query params) + (body string) + (timestamp) ). Example:  POST/get-item?Amount=%220.25%22&Limit=%22100%22&Offset=%22150%22&Order=%22desc%22&1605619994)

2. After you’ve created a non-signed string with a default concatenation method, sign it with NACL [https://en.wikipedia.org/wiki/NaCl_(software)](https://en.wikipedia.org/wiki/NaCl_(software)) using you secret key.

3. Encode the result string with hex

4. Add your signature string to HTTP request headers X-Request-Sign (dmar ed25519 signature)

Build non-signed string formula (HTTP Method) + (Route path + HTTP query params) + (body string) + (timestamp) ). Example: POST/get-item?Amount=%220.25%22&Limit=%22100%22&Offset=%22150%22&Order=%22desc%22&1605619994)
After you’ve created a non-signed string with a default concatenation method, sign it with NACL [https://en.wikipedia.org/wiki/NaCl_(software)](https://en.wikipedia.org/wiki/NaCl_(software)) using you secret key.
Encode the result string with hex
Add your signature string to HTTP request headers X-Request-Sign (dmar ed25519 signature)
You can check out examples on [https://github.com/dmarket/dm-trading-tools](https://github.com/dmarket/dm-trading-tools).
DMarket uses rate limiting to control the rate of API requests. Please read FAQ for details [https://dmarket.com/faq#startUsingTradingAPI](https://dmarket.com/faq#startUsingTradingAPI).

Getting general user profile information.

### Responses
OK
Unauthorized
Not Found
Internal Server Error
OK

### Response samples
- 200
- 401
- 404
- 500
- default

```
{"agreementsInfo": {"isConfirmed": true,"updated": 0},"countryCode": "string","countryCodeFromIP": "string","email": "string","features": [{"enabled": true,"name": "P2P"}],"ga_client_id": "string","hasActiveSubscriptions": true,"hasHistoryEvents": true,"id": "string","imageUrl": "string","isEmailVerified": true,"isPasswordSet": true,"level": 0,"linkedGames": [{"gameId": "string","gameUserId": "string","username": "string"}],"migrated": true,"publicKey": "string","regType": "steam","restrictions": [{"expirationTime": 0,"name": "P2POfferCreation"}],"settings": {"enabledDeviceConfirmation": true,"isSubscribedToNewsletters": true,"targetsLimit": 0,"tradingApiToken": "string"},"steamAccount": {"apiKey": "string","apiKeyStatus": "New","icon": "string","isProfilePrivate": true,"level": 0,"steamId": "string","tradeUrl": "string","username": "string"},"twitchAccount": {"icon": "string","userId": "string","username": "string"},"username": "string"}
```

- "agreementsInfo": {"isConfirmed": true,"updated": 0},
- "isConfirmed": true,
- "updated": 0
- "countryCode": "string",
- "countryCodeFromIP": "string",
- "email": "string",
- "features": [{"enabled": true,"name": "P2P"}],
- {"enabled": true,"name": "P2P"}
- "enabled": true,
- "name": "P2P"
- "ga_client_id": "string",
- "hasActiveSubscriptions": true,
- "hasHistoryEvents": true,
- "id": "string",
- "imageUrl": "string",
- "isEmailVerified": true,
- "isPasswordSet": true,
- "level": 0,
- "linkedGames": [{"gameId": "string","gameUserId": "string","username": "string"}],
- {"gameId": "string","gameUserId": "string","username": "string"}
- "gameId": "string",
- "gameUserId": "string",
- "username": "string"
- "migrated": true,
- "publicKey": "string",
- "regType": "steam",
- "restrictions": [{"expirationTime": 0,"name": "P2POfferCreation"}],
- {"expirationTime": 0,"name": "P2POfferCreation"}
- "expirationTime": 0,
- "name": "P2POfferCreation"
- "settings": {"enabledDeviceConfirmation": true,"isSubscribedToNewsletters": true,"targetsLimit": 0,"tradingApiToken": "string"},
- "enabledDeviceConfirmation": true,
- "isSubscribedToNewsletters": true,
- "targetsLimit": 0,
- "tradingApiToken": "string"
- "steamAccount": {"apiKey": "string","apiKeyStatus": "New","icon": "string","isProfilePrivate": true,"level": 0,"steamId": "string","tradeUrl": "string","username": "string"},
- "apiKey": "string",
- "apiKeyStatus": "New",
- "icon": "string",
- "isProfilePrivate": true,
- "level": 0,
- "steamId": "string",
- "tradeUrl": "string",
- "username": "string"
- "twitchAccount": {"icon": "string","userId": "string","username": "string"},
- "icon": "string",
- "userId": "string",
- "username": "string"
- "username": "string"
- "isConfirmed": true,
- "updated": 0
- {"enabled": true,"name": "P2P"}
- "enabled": true,
- "name": "P2P"
- "enabled": true,
- "name": "P2P"
- {"gameId": "string","gameUserId": "string","username": "string"}
- "gameId": "string",
- "gameUserId": "string",
- "username": "string"
- "gameId": "string",
- "gameUserId": "string",
- "username": "string"
- {"expirationTime": 0,"name": "P2POfferCreation"}
- "expirationTime": 0,
- "name": "P2POfferCreation"
- "expirationTime": 0,
- "name": "P2POfferCreation"
- "enabledDeviceConfirmation": true,
- "isSubscribedToNewsletters": true,
- "targetsLimit": 0,
- "tradingApiToken": "string"
- "apiKey": "string",
- "apiKeyStatus": "New",
- "icon": "string",
- "isProfilePrivate": true,
- "level": 0,
- "steamId": "string",
- "tradeUrl": "string",
- "username": "string"
- "icon": "string",
- "userId": "string",
- "username": "string"

Getting the current USD & DMC balance that is available for trading items / buying subscriptions. The response format is in coins (cents for USD, dimoshi for DMC).

### Responses
OK
Not found
Conflict
Internal Server Error
OK

### Response samples
- 200
- 404
- 409
- 500
- default

```
{"dmc": "string","dmcAvailableToWithdraw": "string","usd": "string","usdAvailableToWithdraw": "string"}
```

- "dmc": "string",
- "dmcAvailableToWithdraw": "string",
- "usd": "string",
- "usdAvailableToWithdraw": "string"

Transferring items from a 3rd party inventory (e.g. a Steam game) to a Dmarket inventory.

##### Request Body schema: application/jsonrequired
List of asset id to deposit.

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"AssetID": ["string"]}
```

- "AssetID": ["string"]
- "string"
- "string"

### Response samples
- 200
- default

```
{"DepositID": "string"}
```

- "DepositID": "string"

Get information about current deposit transfers.

##### path Parameters
Deposit operation unique identifier.

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"DepositID": "string","AssetID": ["string"],"Status": "TransferStatusPending","Error": "string","Assets": [{"InGameAssetID": "string","DmarketAssetID": "string"}],"SteamDepositInfo": {"TradeOfferID": "string","Message": "string"}}
```

- "DepositID": "string",
- "AssetID": ["string"],
- "string"
- "Status": "TransferStatusPending",
- "Error": "string",
- "Assets": [{"InGameAssetID": "string","DmarketAssetID": "string"}],
- {"InGameAssetID": "string","DmarketAssetID": "string"}
- "InGameAssetID": "string",
- "DmarketAssetID": "string"
- "SteamDepositInfo": {"TradeOfferID": "string","Message": "string"}
- "TradeOfferID": "string",
- "Message": "string"
- "string"
- {"InGameAssetID": "string","DmarketAssetID": "string"}
- "InGameAssetID": "string",
- "DmarketAssetID": "string"
- "InGameAssetID": "string",
- "DmarketAssetID": "string"
- "TradeOfferID": "string",
- "Message": "string"

Get the list of offers of the current user for further management (remove from sale/change price, etc.). The price amount format is in USD i.e. 0.5 is 50 cents. 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust.

##### query Parameters
Game identifier on market.
On sale offer current status.
Sort user offers by one of predefined sort types.
- UserOffersSortTypeDefault: Default sort type for user offers.
- UserOffersSortTypeDateNewestFirst: Sort user offers by date showing newest first.
Price range filtering.
Price range filtering.
Currency code to use with price range filter.
Offsets items in response.
Limits number or returned items in response.
Cursor is a next page identifier.

A successful response.
An unexpected error response

- 200
- default

```
{"Items": [{"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}],"Total": "string","Cursor": "string"}
```

- "Items": [{"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}],
- {"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,
- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- "Total": "string",
- "Cursor": "string"
- {"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,
- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,

- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Name": "string",
- "Value": "string"
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1

Create multiple offers in a single request.

##### Request Body schema: application/jsonrequired

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"requests": [{"assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8","priceCents": 0}]}
```

- "requests": [{"assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8","priceCents": 0}]
- {"assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8","priceCents": 0}
- "assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8",
- "priceCents": 0
- {"assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8","priceCents": 0}
- "assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8",
- "priceCents": 0
- "assetId": "9179b887-04ef-4ce5-ab3a-b5bbd39ea3c8",
- "priceCents": 0

### Response samples
- 200
- default

```
{"offers": [{"id": "string","assetId": "string"}],"failed": [{"assetId": "string","code": "string","message": "string"}]}
```

- "offers": [{"id": "string","assetId": "string"}],
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "failed": [{"assetId": "string","code": "string","message": "string"}]
- {"assetId": "string","code": "string","message": "string"}
- "assetId": "string",
- "code": "string",
- "message": "string"
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "id": "string",
- "assetId": "string"
- {"assetId": "string","code": "string","message": "string"}
- "assetId": "string",
- "code": "string",
- "message": "string"
- "assetId": "string",
- "code": "string",
- "message": "string"

Update multiple offers in a single request.

##### Request Body schema: application/jsonrequired

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"requests": [{"offerId": "string","priceCents": 0}]}
```

- "requests": [{"offerId": "string","priceCents": 0}]
- {"offerId": "string","priceCents": 0}
- "offerId": "string",
- "priceCents": 0
- {"offerId": "string","priceCents": 0}
- "offerId": "string",
- "priceCents": 0
- "offerId": "string",
- "priceCents": 0

### Response samples
- 200
- default

```
{"offers": [{"id": "string","assetId": "string"}],"failed": [{"offerId": "string","code": "string","message": "string"}]}
```

- "offers": [{"id": "string","assetId": "string"}],
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "failed": [{"offerId": "string","code": "string","message": "string"}]
- {"offerId": "string","code": "string","message": "string"}
- "offerId": "string",
- "code": "string",
- "message": "string"
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "id": "string",
- "assetId": "string"
- {"offerId": "string","code": "string","message": "string"}
- "offerId": "string",
- "code": "string",
- "message": "string"
- "offerId": "string",
- "code": "string",
- "message": "string"

Delete multiple offers in a single request.

##### Request Body schema: application/jsonrequired

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"requests": [{"offerId": "string"}]}
```

- "requests": [{"offerId": "string"}]
- {"offerId": "string"}
- "offerId": "string"
- {"offerId": "string"}
- "offerId": "string"
- "offerId": "string"

### Response samples
- 200
- default

```
{"offers": [{"id": "string","assetId": "string"}],"failed": [{"offerId": "string","code": "string","message": "string"}]}
```

- "offers": [{"id": "string","assetId": "string"}],
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "failed": [{"offerId": "string","code": "string","message": "string"}]
- {"offerId": "string","code": "string","message": "string"}
- "offerId": "string",
- "code": "string",
- "message": "string"
- {"id": "string","assetId": "string"}
- "id": "string",
- "assetId": "string"
- "id": "string",
- "assetId": "string"
- {"offerId": "string","code": "string","message": "string"}
- "offerId": "string",
- "code": "string",
- "message": "string"
- "offerId": "string",
- "code": "string",
- "message": "string"

Get the list of items that are available for purchase on DMarket. The response format is in coins (cents for USD). 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust.

##### query Parameters
gameId
title
limit
offset
orderBy
orderDir
treeFilters
currency
priceFrom
priceTo
comma separated offer types to filter
next page identifier

### Responses
OK
Internal Server Error
OK

### Response samples
- 200
- 500
- default

```
{"cursor": "string","objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],"total": null}
```

- "cursor": "string",
- "objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],

- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",

- "USD": "string"
- "title": "string",
- "type": "item"
- "total": null
- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",

- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "string"
- "string"
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "image": "string",
- "name": "string",
- "type": "string"
- {"image": "string","name": "string"}
- "image": "string",

- "name": "string"
- "image": "string",
- "name": "string"
- "DMC": "string",
- "USD": "string"
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "DMC": "string",
- "USD": "string"
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"

Get user inventory details. Both 3rd party (e.g. Steam) and DMarket inventories are merged into one list. The price amount format is in USD i.e. 0.5 is 50 cents. 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust.

##### query Parameters
Game identifier on market.
Filter assets in inventory by asset's title.
Show only deposited on market assets.
Filter assets only with Steam trade-lock. Can be applied only for Steam-based games.
Filter assets only with Steam trade-lock lock not more than specified number of days. Can be applied only for Steam-based games.
Filter inventory by specified asset ID list.
Sort inventory by one of predefined sort types.
- UserInventorySortTypeDefault: Default sort type for user inventory.
Inventory asset presentation type.
Offsets items in response.
Limits number or returned items in response.
Cursor is a next page identifier.

A successful response.
An unexpected error response

- 200
- default

```
{"Items": [{"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}],"Total": "string","Cursor": "string"}
```

- "Items": [{"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}],
- {"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,
- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- "Total": "string",
- "Cursor": "string"
- {"AssetID": "string","VariantID": "string","Title": "string","ImageURL": "string","GameID": "string","GameType": "GameTypeBlockchain","Location": "AssetLocationInGame","Withdrawable": true,"Depositable": true,"Tradable": true,"Attributes": [{"Name": "string","Value": "string"}],"Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},"MarketPrice": {"Currency": "string","Amount": 0.1},"InstantPrice": {"Currency": "string","Amount": 0.1},"ClassID": "string"}
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,
- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- "AssetID": "string",
- "VariantID": "string",
- "Title": "string",
- "ImageURL": "string",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Location": "AssetLocationInGame",
- "Withdrawable": true,

- "Depositable": true,
- "Tradable": true,
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Offer": {"OfferID": "string","Price": {"Currency": "string","Amount": 0.1},"Fee": {"Currency": "string","Amount": 0.1},"CreatedDate": "string"},
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "MarketPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "InstantPrice": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "ClassID": "string"
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Name": "string",
- "Value": "string"
- "OfferID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Fee": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CreatedDate": "string"
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1
- "Currency": "string",
- "Amount": 0.1

Updating DMarket inventory details to sync them with data from Steam.

##### Request Body schema: application/jsonrequired

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"Type": "UnknownSyncType","GameID": "UnknownGame"}
```

- "Type": "UnknownSyncType",
- "GameID": "UnknownGame"

### Response samples
- 200
- default

```
{ }
```

Withdraw assets. 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust

##### Request Body schema: application/jsonrequired

### Responses
OK
Bad body request
Internal Server Error
OK

### Request samples
- Payload

```
{"assets": [{"classId": "string","gameId": "string","id": "string"}],"requestId": "string"}
```

- "assets": [{"classId": "string","gameId": "string","id": "string"}],
- {"classId": "string","gameId": "string","id": "string"}
- "classId": "string",
- "gameId": "string",
- "id": "string"
- "requestId": "string"
- {"classId": "string","gameId": "string","id": "string"}
- "classId": "string",
- "gameId": "string",
- "id": "string"
- "classId": "string",
- "gameId": "string",
- "id": "string"

### Response samples
- 200
- 400
- 500
- default

```
{"transferId": "string"}
```

- "transferId": "string"

Getting user inventory details filtered by a certain game, including DMarket-stored and Steam-stored items. Items for sale are not included. gameId param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust

##### query Parameters
gameId
title
limit
offset
orderBy
orderDir
treeFilters
currency
priceFrom
priceTo
classIds
next page identifier

### Responses
OK
Internal Server Error
OK

### Response samples
- 200
- 500
- default

```
{"cursor": "string","objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],"total": null}
```

- "cursor": "string",
- "objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],

- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",

- "USD": "string"
- "title": "string",
- "type": "item"
- "total": null
- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",

- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "string"
- "string"
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "image": "string",
- "name": "string",
- "type": "string"
- {"image": "string","name": "string"}
- "image": "string",

- "name": "string"
- "image": "string",
- "name": "string"
- "DMC": "string",
- "USD": "string"
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "DMC": "string",
- "USD": "string"
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"

Get the list of items with lower fees. The new list of items every day. 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust. 'offerType' param values are: 'dmarket', 'p2p'.

##### query Parameters
enums: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust
enums: "dmarket", "p2p"
limit
offset

### Responses
OK
Internal Server Error
OK

### Response samples
- 200
- 500
- default

```
{"defaultFee": {"fraction": "string","minAmount": 0},"reducedFees": [{"expiresAt": 0,"fraction": "string","maxPrice": 0,"minPrice": 0,"title": "string"}]}
```

- "defaultFee": {"fraction": "string","minAmount": 0},
- "fraction": "string",
- "minAmount": 0
- "reducedFees": [{"expiresAt": 0,"fraction": "string","maxPrice": 0,"minPrice": 0,"title": "string"}]
- {"expiresAt": 0,"fraction": "string","maxPrice": 0,"minPrice": 0,"title": "string"}
- "expiresAt": 0,
- "fraction": "string",
- "maxPrice": 0,
- "minPrice": 0,
- "title": "string"
- "fraction": "string",
- "minAmount": 0
- {"expiresAt": 0,"fraction": "string","maxPrice": 0,"minPrice": 0,"title": "string"}
- "expiresAt": 0,
- "fraction": "string",
- "maxPrice": 0,
- "minPrice": 0,
- "title": "string"
- "expiresAt": 0,
- "fraction": "string",
- "maxPrice": 0,
- "minPrice": 0,
- "title": "string"

Get the list of the user’s closed sell offers. The price amount format is in USD, i.e. 0.5 is 50 cents.

##### query Parameters
Limits number of returned closed offers in response.
Cursor is next page identifier.

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"Trades": [{"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},"OfferCreatedAt": "string","OfferClosedAt": "string","Status": "successful","FinalizationTime": "string"}],"Total": "string","Cursor": "string"}
```

- "Trades": [{"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},"OfferCreatedAt": "string","OfferClosedAt": "string","Status": "successful","FinalizationTime": "string"}],
- {"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},"OfferCreatedAt": "string","OfferClosedAt": "string","Status": "successful","FinalizationTime": "string"}
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},
- "Amount": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Percent": "string",
- "IsPersonal": true
- "OfferCreatedAt": "string",
- "OfferClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "Total": "string",
- "Cursor": "string"
- {"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},"OfferCreatedAt": "string","OfferClosedAt": "string","Status": "successful","FinalizationTime": "string"}
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},
- "Amount": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Percent": "string",
- "IsPersonal": true
- "OfferCreatedAt": "string",
- "OfferClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "Fee": {"Amount": {"Currency": "string","Amount": 0.1},"Percent": "string","IsPersonal": true},
- "Amount": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Percent": "string",
- "IsPersonal": true
- "OfferCreatedAt": "string",
- "OfferClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "Currency": "string",
- "Amount": 0.1
- "Amount": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Percent": "string",
- "IsPersonal": true
- "Currency": "string",
- "Amount": 0.1

Get the list of all offers for a single item title. The price amount format is in USD, i.e. 0.5 is 50 cents.

##### query Parameters
Item name on market.
Limit.
Cursor is next page identifier.

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],"total": null,"cursor": "string"}
```

- "objects": [{"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}],

- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",

- "USD": "string"
- "title": "string",
- "type": "item"
- "total": null,
- "cursor": "string"
- {"amount": 0,"classId": "string","createdAt": 0,"description": "string","discount": 0,"extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},"extraDoc": "viewAtSteam","gameId": "string","gameType": "blockchain","image": "string","inMarket": true,"instantPrice": {"DMC": "string","USD": "string"},"instantTargetId": "string","itemId": "string","lockStatus": true,"owner": "string","ownerDetails": {"avatar": "string","id": "string","wallet": "string"},"ownersBlockchainId": "string","price": {"DMC": "string","USD": "string"},"recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},"slug": "string","status": "default","suggestedPrice": {"DMC": "string","USD": "string"},"title": "string","type": "item"}
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",

- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "amount": 0,
- "classId": "string",
- "createdAt": 0,
- "description": "string",
- "discount": 0,
- "extra": {"ability": "string","backgroundColor": "string","category": "string","categoryPath": "string","class": ["string"],"collection": ["string"],"exterior": "field-tested","floatValue": 0,"gameId": "string","gems": [{"image": "string","name": "string","type": "string"}],"grade": "string","groupId": "string","growth": 0,"hero": "string","inspectInGame": "string","isNew": true,"itemType": "string","linkId": "string","name": "string","nameColor": "string","offerId": "string","quality": "string","rarity": "string","serialNumber": 0,"stickers": [{"image": "string","name": "string"}],"subscribers": 0,"tagName": "string","tradable": true,"tradeLock": 0,"tradeLockDuration": 0,"type": "string","videos": 0,"viewAtSteam": "string","withdrawable": true},
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "extraDoc": "viewAtSteam",
- "gameId": "string",
- "gameType": "blockchain",
- "image": "string",
- "inMarket": true,
- "instantPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "instantTargetId": "string",
- "itemId": "string",
- "lockStatus": true,
- "owner": "string",
- "ownerDetails": {"avatar": "string","id": "string","wallet": "string"},
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "ownersBlockchainId": "string",
- "price": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "recommendedPrice": {"d3": {"DMC": "string","USD": "string"},"d7": {"DMC": "string","USD": "string"},"d7Plus": {"DMC": "string","USD": "string"}},
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "slug": "string",
- "status": "default",
- "suggestedPrice": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "title": "string",
- "type": "item"
- "ability": "string",
- "backgroundColor": "string",
- "category": "string",
- "categoryPath": "string",
- "class": ["string"],
- "string"
- "collection": ["string"],
- "string"
- "exterior": "field-tested",
- "floatValue": 0,
- "gameId": "string",
- "gems": [{"image": "string","name": "string","type": "string"}],
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "grade": "string",
- "groupId": "string",
- "growth": 0,
- "hero": "string",
- "inspectInGame": "string",
- "isNew": true,
- "itemType": "string",
- "linkId": "string",
- "name": "string",
- "nameColor": "string",
- "offerId": "string",
- "quality": "string",
- "rarity": "string",
- "serialNumber": 0,
- "stickers": [{"image": "string","name": "string"}],
- {"image": "string","name": "string"}
- "image": "string",
- "name": "string"
- "subscribers": 0,
- "tagName": "string",
- "tradable": true,
- "tradeLock": 0,
- "tradeLockDuration": 0,
- "type": "string",
- "videos": 0,
- "viewAtSteam": "string",
- "withdrawable": true
- "string"
- "string"
- {"image": "string","name": "string","type": "string"}
- "image": "string",
- "name": "string",
- "type": "string"
- "image": "string",
- "name": "string",
- "type": "string"
- {"image": "string","name": "string"}

- "image": "string",
- "name": "string"
- "image": "string",
- "name": "string"
- "DMC": "string",
- "USD": "string"
- "avatar": "string",
- "id": "string",
- "wallet": "string"
- "DMC": "string",
- "USD": "string"
- "d3": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7": {"DMC": "string","USD": "string"},
- "DMC": "string",
- "USD": "string"
- "d7Plus": {"DMC": "string","USD": "string"}
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"
- "DMC": "string",
- "USD": "string"

Returns aggregated buy orders (targets) for a specific game and item title. Use this endpoint to see current demand: how many buy orders exist and at what prices.
Path parameters:
- game_id: Game identifier (e.g., csgo, dota2, rust).
- title: Exact in-game item title.
Response contains a list of orders with fields: amount (number of items requested), price (best price for that title and attributes), title, and attributes (quality/rarity/skin parameters, depending on the game).

##### path Parameters

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"orders": [{"amount": "string","price": "string","title": "string","attributes": { }}]}
```

- "orders": [{"amount": "string","price": "string","title": "string","attributes": { }}]
- {"amount": "string","price": "string","title": "string","attributes": { }}
- "amount": "string",
- "price": "string",
- "title": "string",
- "attributes": { }
- {"amount": "string","price": "string","title": "string","attributes": { }}
- "amount": "string",
- "price": "string",
- "title": "string",
- "attributes": { }
- "amount": "string",
- "price": "string",
- "title": "string",
- "attributes": { }

Returns aggregated pricing for specified item titles, including best buy (order) and best sell (offer) prices and the total number of orders/offers per title. Use this to quickly assess market depth and price levels.
Request body:
- filter.game: Game identifier.
- filter.titles[]: List of exact item titles to aggregate.
- limit, cursor: Pagination controls.
Response:
- aggregatedPrices[]: For each title: orderBestPrice, orderCount, offerBestPrice, offerCount.
- nextCursor: Use to fetch the next page.

##### Request Body schema: application/jsonrequired

### Responses
A successful response.
An unexpected error response.

### Request samples
- Payload

```
{"cursor": "string","limit": "string","filter": {"game": "string","titles": ["string"]}}
```

- "cursor": "string",
- "limit": "string",
- "filter": {"game": "string","titles": ["string"]}
- "game": "string",
- "titles": ["string"]
- "string"
- "game": "string",
- "titles": ["string"]
- "string"
- "string"

### Response samples
- 200
- default

```
{"aggregatedPrices": [{"title": "string","orderBestPrice": {"Currency": "string","Amount": "string"},"orderCount": "string","offerBestPrice": {"Currency": "string","Amount": "string"},"offerCount": "string"}],"nextCursor": "string"}
```

- "aggregatedPrices": [{"title": "string","orderBestPrice": {"Currency": "string","Amount": "string"},"orderCount": "string","offerBestPrice": {"Currency": "string","Amount": "string"},"offerCount": "string"}],
- {"title": "string","orderBestPrice": {"Currency": "string","Amount": "string"},"orderCount": "string","offerBestPrice": {"Currency": "string","Amount": "string"},"offerCount": "string"}
- "title": "string",
- "orderBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "orderCount": "string",
- "offerBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "offerCount": "string"
- "nextCursor": "string"
- {"title": "string","orderBestPrice": {"Currency": "string","Amount": "string"},"orderCount": "string","offerBestPrice": {"Currency": "string","Amount": "string"},"offerCount": "string"}
- "title": "string",
- "orderBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "orderCount": "string",
- "offerBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "offerCount": "string"
- "title": "string",
- "orderBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "orderCount": "string",
- "offerBestPrice": {"Currency": "string","Amount": "string"},
- "Currency": "string",
- "Amount": "string"
- "offerCount": "string"
- "Currency": "string",
- "Amount": "string"
- "Currency": "string",
- "Amount": "string"

Get the list of user's targets. 'gameId' param values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust. The price amount format is in USD, i.e. 0.5 is 50 cents.

##### query Parameters
Game identifier on market.
Price range filtering.
Price range filtering.
Currency code to use with price range filter.
Filter user targets by asset's title.
Filter by unique target identifier.
Target current status.
- TargetStatusInactive: Target currently inactive.
- TargetStatusActive: Target currently active and can be matched with complaint offers.
Sort user targets by one of predefined sort types.
- UserTargetsSortTypeDefault: Default sort type for user targets.
Offsets items in response.
Limits number or returned items in response.
Cursor is next page identifier.

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"Items": [{"TargetID": "string","Title": "string","Amount": "string","Status": "TargetStatusInactive","GameID": "string","GameType": "GameTypeBlockchain","Attributes": [{"Name": "string","Value": "string"}],"Price": {"Currency": "string","Amount": 0.1}}],"Total": "string","Cursor": "string"}
```

- "Items": [{"TargetID": "string","Title": "string","Amount": "string","Status": "TargetStatusInactive","GameID": "string","GameType": "GameTypeBlockchain","Attributes": [{"Name": "string","Value": "string"}],"Price": {"Currency": "string","Amount": 0.1}}],
- {"TargetID": "string","Title": "string","Amount": "string","Status": "TargetStatusInactive","GameID": "string","GameType": "GameTypeBlockchain","Attributes": [{"Name": "string","Value": "string"}],"Price": {"Currency": "string","Amount": 0.1}}
- "TargetID": "string",
- "Title": "string",
- "Amount": "string",
- "Status": "TargetStatusInactive",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Price": {"Currency": "string","Amount": 0.1}
- "Currency": "string",
- "Amount": 0.1
- "Total": "string",
- "Cursor": "string"
- {"TargetID": "string","Title": "string","Amount": "string","Status": "TargetStatusInactive","GameID": "string","GameType": "GameTypeBlockchain","Attributes": [{"Name": "string","Value": "string"}],"Price": {"Currency": "string","Amount": 0.1}}
- "TargetID": "string",
- "Title": "string",
- "Amount": "string",
- "Status": "TargetStatusInactive",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Price": {"Currency": "string","Amount": 0.1}
- "Currency": "string",
- "Amount": 0.1
- "TargetID": "string",
- "Title": "string",
- "Amount": "string",
- "Status": "TargetStatusInactive",
- "GameID": "string",
- "GameType": "GameTypeBlockchain",
- "Attributes": [{"Name": "string","Value": "string"}],
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Price": {"Currency": "string","Amount": 0.1}
- "Currency": "string",
- "Amount": 0.1
- {"Name": "string","Value": "string"}
- "Name": "string",
- "Value": "string"
- "Name": "string",
- "Value": "string"
- "Currency": "string",
- "Amount": 0.1

Get the list of the user’s closed targets. The price amount format is in USD, i.e. 0.5 is 50 cents.

##### query Parameters
Limits number of returned closed targets in response.
Cursor is next page identifier.

### Responses
A successful response.
An unexpected error response

### Response samples
- 200
- default

```
{"Trades": [{"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","ClosedAt": "string","Status": "successful","FinalizationTime": "string"}],"Total": "string","Cursor": "string"}
```

- "Trades": [{"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","ClosedAt": "string","Status": "successful","FinalizationTime": "string"}],
- {"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","ClosedAt": "string","Status": "successful","FinalizationTime": "string"}
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "ClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "Total": "string",
- "Cursor": "string"
- {"OfferID": "string","TargetID": "string","AssetID": "string","Price": {"Currency": "string","Amount": 0.1},"CurrencyCode": "string","Amount": "string","Title": "string","ClosedAt": "string","Status": "successful","FinalizationTime": "string"}
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "ClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "OfferID": "string",
- "TargetID": "string",
- "AssetID": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "CurrencyCode": "string",
- "Amount": "string",
- "Title": "string",
- "ClosedAt": "string",
- "Status": "successful",
- "FinalizationTime": "string"
- "Currency": "string",
- "Amount": 0.1

The request for target creation requires the following fields: "GameID" param (values are: CS:GO - a8db, Team Fortress 2 - tf2, Dota 2 - 9a92, Rust - rust) and array of "Targets". The price amount format is in USD, i.e. 0.5 is 50 cents, "Title" - full item name. Also, additional attributes ("Attrs" field in #/components/schemas/marketplaceCreateTargetRequest) for each item such as "phase", "floatPartValue" and "paintSeed" are available. You can check possible values of additional attributes here. Limitations: maximum "Amount" value is 100; maximum quantity of targets in one request is 100; maximum number of created targets for one game is individual for each user and can be different for each game. You can contact our customer support team to find out your Target's limit.

##### Request Body schema: application/jsonrequired
GameID of same assets in one single target entity.
List of targets to create.

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"GameID": "string","Targets": [{"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}}]}
```

- "GameID": "string",
- "Targets": [{"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}}]
- {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}}
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}}
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "Currency": "string",
- "Amount": 0.1
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""

- 200
- default

```
{"Result": [{"CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},"TargetID": "string","Successful": true,"Error": {"Code": "Internal","Message": "string"}}]}
```

- "Result": [{"CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},"TargetID": "string","Successful": true,"Error": {"Code": "Internal","Message": "string"}}]
- {"CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},"TargetID": "string","Successful": true,"Error": {"Code": "Internal","Message": "string"}}
- "CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "TargetID": "string",
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- {"CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},"TargetID": "string","Successful": true,"Error": {"Code": "Internal","Message": "string"}}
- "CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "TargetID": "string",
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- "CreateTarget": {"Amount": "string","Price": {"Currency": "string","Amount": 0.1},"Title": "string","Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}},
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "TargetID": "string",
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- "Amount": "string",
- "Price": {"Currency": "string","Amount": 0.1},
- "Currency": "string",
- "Amount": 0.1
- "Title": "string",
- "Attrs": {"paintSeed": 0,"phase": "","floatPartValue": ""}
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "Currency": "string",
- "Amount": 0.1
- "paintSeed": 0,
- "phase": "",
- "floatPartValue": ""
- "Code": "Internal",
- "Message": "string"

Remove targets.

##### Request Body schema: application/jsonrequired
Targets list to delete.

### Responses
A successful response.
An unexpected error response

### Request samples
- Payload

```
{"Targets": [{"TargetID": "string"}]}
```

- "Targets": [{"TargetID": "string"}]
- {"TargetID": "string"}
- "TargetID": "string"
- {"TargetID": "string"}
- "TargetID": "string"
- "TargetID": "string"

### Response samples
- 200
- default

```
{"Result": [{"DeleteTarget": {"TargetID": "string"},"Successful": true,"Error": {"Code": "Internal","Message": "string"}}]}
```

- "Result": [{"DeleteTarget": {"TargetID": "string"},"Successful": true,"Error": {"Code": "Internal","Message": "string"}}]
- {"DeleteTarget": {"TargetID": "string"},"Successful": true,"Error": {"Code": "Internal","Message": "string"}}
- "DeleteTarget": {"TargetID": "string"},
- "TargetID": "string"
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- {"DeleteTarget": {"TargetID": "string"},"Successful": true,"Error": {"Code": "Internal","Message": "string"}}
- "DeleteTarget": {"TargetID": "string"},
- "TargetID": "string"
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- "DeleteTarget": {"TargetID": "string"},
- "TargetID": "string"
- "Successful": true,
- "Error": {"Code": "Internal","Message": "string"}
- "Code": "Internal",
- "Message": "string"
- "TargetID": "string"
- "Code": "Internal",
- "Message": "string"

Buy the selected offers from the market. As the result of the operation: the offer is removed, the items are transferred to the buyer, the purchase amount is transferred to the seller, the fee is transferred to DMarket. The price amount format is in coins (cents for USD).

##### Request Body schema: application/jsonrequired

### Responses
No content
Bad request
Unauthorized
Internal Server Error
No content

### Request samples
- Payload

```
{"offers": [{"offerId": "string","price": {"amount": "string","currency": "USD"},"type": "dmarket"}]}
```

- "offers": [{"offerId": "string","price": {"amount": "string","currency": "USD"},"type": "dmarket"}]
- {"offerId": "string","price": {"amount": "string","currency": "USD"},"type": "dmarket"}
- "offerId": "string",
- "price": {"amount": "string","currency": "USD"},
- "amount": "string",
- "currency": "USD"
- "type": "dmarket"
- {"offerId": "string","price": {"amount": "string","currency": "USD"},"type": "dmarket"}
- "offerId": "string",
- "price": {"amount": "string","currency": "USD"},
- "amount": "string",
- "currency": "USD"
- "type": "dmarket"
- "offerId": "string",
- "price": {"amount": "string","currency": "USD"},
- "amount": "string",
- "currency": "USD"
- "type": "dmarket"
- "amount": "string",
- "currency": "USD"

### Response samples
- 200
- 400
- 401
- 500
- default

```
{"dmOffersFailReason": {"code": "string"},"dmOffersStatus": {"property1": {"started": true},"property2": {"started": true}},"orderId": "string","p2pOffersStatus": {"property1": {"started": true},"property2": {"started": true}},"status": "TxPending","txId": "string"}
```

- "dmOffersFailReason": {"code": "string"},
- "code": "string"
- "dmOffersStatus": {"property1": {"started": true},"property2": {"started": true}},
- "property1": {"started": true},
- "started": true
- "property2": {"started": true}
- "started": true
- "orderId": "string",
- "p2pOffersStatus": {"property1": {"started": true},"property2": {"started": true}},
- "property1": {"started": true},
- "started": true
- "property2": {"started": true}
- "started": true
- "status": "TxPending",
- "txId": "string"
- "code": "string"
- "property1": {"started": true},
- "started": true
- "property2": {"started": true}
- "started": true
- "started": true
- "started": true
- "property1": {"started": true},
- "started": true
- "property2": {"started": true}
- "started": true
- "started": true
- "started": true

Get the item sales history. Up to 12 last months.

##### query Parameters
filters is a list of filters. For example: exterior[]=factory new,phase[]=phase-1,phase[]=phase-2,float[]=2,float[]=133.
tx_operation_type is a type of transaction to return. Values: "", "Target", "Offer".
limit is a maximum number of sales to return. min: 1 max: 20

### Responses
A successful response.
An unexpected error response.

### Response samples
- 200
- default

```
{"sales": [{"price": "string","date": "string","txOperationType": "Offer","offerAttributes": { },"orderAttributes": { }}]}
```

- "sales": [{"price": "string","date": "string","txOperationType": "Offer","offerAttributes": { },"orderAttributes": { }}]
- {"price": "string","date": "string","txOperationType": "Offer","offerAttributes": { },"orderAttributes": { }}
- "price": "string",
- "date": "string",
- "txOperationType": "Offer",
- "offerAttributes": { },
- "orderAttributes": { }
- {"price": "string","date": "string","txOperationType": "Offer","offerAttributes": { },"orderAttributes": { }}
- "price": "string",
- "date": "string",
- "txOperationType": "Offer",
- "offerAttributes": { },
- "orderAttributes": { }
- "price": "string",
- "date": "string",
- "txOperationType": "Offer",
- "offerAttributes": { },
- "orderAttributes": { }



---
🦅 *DMarket Quantitative engine | v7.0 | 2026*

----- 
🦅 *DMarket Quantitative Engine | v7.0 | 2026*