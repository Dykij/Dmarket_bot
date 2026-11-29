# AGENTS.md - Cross-Instrument Truth

## Stack & Architecture
- **Language Stack:** Python 3.14 (`.venv/`, Docker runtime: `python:3.13-slim`, `Dockerfile:44`).
- **Core Integration:** DMarket API is the sole trading platform (`src/api/dmarket_api_client/core.py:133`). External marketplaces removed (`2b8dcc0`, `cb70b75`).
- **Context Maps:** See `docs/ARCHITECTURE.md` (`Current State`) and `CHANGELOG.md`.
- **Architectural Borders:**
  - `main` branch is strictly for the infra-perimeter.
  - Trading logic lives exclusively in `src/core/target_sniping/`.
  - Any formula changes require a full backtest before deployment.

## Key Invariants
- `DRY_RUN=True` by default (`src/config.py:236`); never disable without explicit confirmation.
- Price units differ by endpoint; convert via `cents_to_usd` / `usd_to_cents` (`src/utils/units.py:11,16`).
- `exclusive` items are never auto-sold by stop-loss, take-profit, auto-listing, or `/sell` (`src/core/target_sniping/position_guard.py:94`, `resale.py:108`, `resale_pipeline.py:61`).
- Per-endpoint rate limits live in `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py:80`); limiter keys must match request paths.
- Request signing uses PyNaCl Ed25519 (`src/api/dmarket_api_client/core.py:342`) on the exact transmitted URL (`yarl.URL(..., encoded=True)`, no `params=`, parentheses preserved, `080bc78`).
- Trading fee decisions use 5% (`src/config.py:42`, `src/utils/fee_utils.py:28`); do not wire `src/utils/fee_schedule.py` into decisions before backtesting (`26f4843`).
- Trading thresholds and formulas must not change without a full backtest.

## Execution Commands
- **Tests:** `.venv/bin/pytest tests/` (full suite); targeted: `.venv/bin/pytest tests/<dir_or_file>`
- **Linters:** `.venv/bin/ruff check src/` and `basedpyright`.

## Permanent Constraints & Rules
- Do NOT remove `DRY_RUN` without explicit confirmation.
- `git push` requires manual user review (raw push is forbidden).
- Do NOT seed `virtual_inventory`.
- **Check Call Sites First:** Verify code is called in prod before auditing/refactoring to avoid fixing dead code.
- **OS-level Protection:** Wrappers (`rm`/`git`/`docker` + pre-push hook) provide 2-step confirmation (accepted residual risk).
- **Tooling Directives:** See `.agents/rules/tooling.md` (`ast-grep`, `libcst`, `difftastic`, `tgrep`).
- **Otsebyatina Registry:** See `.agents/rules/otsebyatina-registry.md` (`H1`–`H17`).

*Last updated: 2026-11-29 (HEAD 913346c). Keep under ~150 lines; details belong in `.agents/skills/` and subsystem `AGENTS.md`.*
