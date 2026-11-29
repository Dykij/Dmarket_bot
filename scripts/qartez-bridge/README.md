# qartez-bridge

Актуально на 2026-11-29 (HEAD `fbc8663`). Текущее состояние — `docs/ARCHITECTURE.md` (`Current State`), изменения — `CHANGELOG.md`.

> Примечание: в действующем регламенте `GEMINI.md` для анализа архитектуры и зависимостей используется MCP `archy`.

Нативная MCP-интеграция qartez-mcp с Antigravity не работает из-за протокольной
несовместимости (Antigravity отправляет server/discover перед initialize,
rmcp-реализация qartez обрывает соединение). Апстрим-фикса нет. Используй этот
скрипт как ручной мост к 43 инструментам qartez.

Использование: python3 query.py <tool_name> [path]
Пример: python3 query.py qartez_impact src/core/target_sniping/ranking.py
