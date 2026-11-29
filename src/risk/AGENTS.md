# src/risk/

## Назначение
Контроль торговых рисков до и после сделки: лимиты капитала, просадки и позиций, детектор пампов, валидация цен, концентрация портфеля, circuit breakers и менеджмент инцидентов.

## Ключевые файлы
- `src/risk/risk_manager.py:PreTradeCheck` (строка 83), `RiskManager` (строка 91): центральный pre-trade гейт и учёт дневного PnL/лимитов.
- `src/risk/pump_detector.py:PumpDetector` (строка 62): выявление аномальных всплесков цен/объёмов.
- `src/risk/price_validator.py:validate_price` (строка 37), `validate_arbitrage_profit` (строка 74): проверка корректности цен и спреда.
- `src/risk/liquidity_manager.py:LiquidityManager` (строка 7): лимиты ликвидности.
- `src/risk/concentration_risk.py:ConcentrationRiskManager` (строка 44): контроль концентрации по предметам и категориям.
- `src/risk/portfolio_optimizer.py:PortfolioOptimizer` (строка 44): оптимизация долей портфеля.
- `src/risk/dynamic_manager.py:DynamicRiskManager` (строка 7): динамические пороги риска.
- `src/risk/circuit_breaker_manager.py:CircuitBreakerManager` (строка 160): предохранители при сбоях и аномалиях.
- `src/risk/incident_manager.py:IncidentManager` (строка 74): жизненный цикл инцидентов.
- `src/risk/error_reporter.py:ErrorReporter` (строка 68): отчётность об ошибках.
- `src/risk/fatal_errors.py:FatalError` (строка 27): классификация фатальных ошибок.
- `src/risk/security_auditor.py:SecurityAuditor` (строка 5): проверка утечек секретов и ключей.

## Инварианты
- Soft-halt в `RiskManager` жёстко блокирует торговые операции до снятия ограничения (`9044d45`, `7ba42ef`).
- Модули `dynamic_fee.py` и `lock_tracker.py` удалены в `25aad53` — не импортировать их.

## Недавние изменения
- `d7de137` (2026-11-26): Ранее: проверка ключей внешних площадок в `security_auditor.py` → паттерн удалён при очистке под одну площадку.
- `25aad53` (2026-11-21): Ранее: `dynamic_fee.py` и `lock_tracker.py` → удалены как неиспользуемые модули.
- `9044d45` / `7ba42ef` (2026-08-24): soft-halt переведён в жёсткую блокировку сделок.

## Открытые задачи
- **B5**: `src/risk/risk_manager.py:115,231` (`MAX_DAILY_LOSS_USD`, `MAX_CONCURRENT_POSITIONS`) и `src/risk/pump_detector.py:90,95,100` читают конфигурацию через `os.getenv` напрямую вместо `src/config.py`.

## Тесты
- `tests/risk/test_risk_limits_and_drawdown.py`
- `tests/risk/test_risk_enhanced_controls.py`
- `tests/risk/test_security_auditor.py`
- `tests/unit/test_price_validator.py`

Последнее обновление: 2026-11-29 (HEAD 913346c)
