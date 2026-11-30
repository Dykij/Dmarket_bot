---
name: dmarket_fetch_orderbook_schema
description: 'Use when the user asks to fetch or validate the DMarket JSON schema
  for offers and items. Trigger keywords: "схема ответов", "json schema", "pydantic",
  "orderbook schema".'
---
# dmarket_fetch_orderbook_schema

Предназначен для получения структуры стакана из актуальной API-схемы.
Помогает ИИ писать точные Pydantic-модели в Python без угадывания названий полей (Rust-часть бота удалена в `7f2bc37`).
