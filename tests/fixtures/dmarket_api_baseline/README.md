# DMarket API Baseline Responses

Current as of 2026-11-29 (HEAD `fbc8663`). Current state — `docs/ARCHITECTURE.md` (`Current State`), changes — `CHANGELOG.md`.

This directory contains baseline API responses for automated compatibility checking.

## Purpose

Baseline files are used to detect:
- Breaking changes in API structure
- New/removed fields
- Type changes
- Unexpected API evolution

## Files

Actual files in this directory:
- `balance.json` — Baseline for `/account/v1/balance`
- `balance_new.json` — Updated balance baseline
- `offers.json` — Baseline for marketplace offers

*(Note: `buy_offers.json`, `inventory.json`, separate `contracts/` tests, `CONTRACT_TESTING` doc, and daily workflow YAML are not present in the repository; contract tests live in `tests/unit/test_client_contract.py`.)*

## Manual Testing

Run contract tests locally:

```bash
.venv/bin/pytest tests/unit/test_client_contract.py tests/unit/test_sel5_inventory_v2.py -v
```

## Related Documentation

- [DMarket API Spec](../../../docs/DMARKET_API_FULL_SPEC.md)
- Client architecture: `src/api/dmarket_api_client/` (module notes are kept locally, not in the repo)

---

**Note:** Baseline files are committed to git for version control and team visibility.
