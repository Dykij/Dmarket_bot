# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased] - 2026-11-28

### 2027-01-01 — Docs: SYSTEM_FLOW.md is merged into docs/ARCHITECTURE.md (merge-flow) (`c5de427f`)
- **Before:** `SYSTEM_FLOW.md` (192 lines) and `docs/ARCHITECTURE.md` (472) described the same cycle and the same order of checks. A change of the code had to be written in both, and they differed from each other and from the code.
- **After:** one document, `docs/ARCHITECTURE.md` (512 lines). Its new section "Trading Cycle" has the scheme of the cycle, the order of the checks of a candidate (described once), the entry condition and the demand score. `SYSTEM_FLOW.md` is deleted, without a stub.
- **Moved:** the scheme of the cycle with its periods and limits, the OFI formula, the exact conditions of the lock-aware cap and the take-profit, the files of the safety controls, the image architectures, the notes about the removed `FairPriceCalculator` and `rustup`/`maturin`. The sections "System Architecture" and "Filter Pipeline" repeated the cycle and are gone.
- **Left out:** the price algorithm of `FairPriceCalculator` (its code was deleted in `25aad53`), the image size of 250 MB (never measured), "cycle counters reset" (the code increments them).
- **Contradictions, settled by the code:**
  - the spread gate runs after the value detection, the minimum margin and the fee checks, not before them (`filter.py:392-428`, `buy_decision.py:48-94`);
  - a positive smoothed OBI raises the Kelly limit, not OFI (`buy_decision.py:239-248`);
  - the entry condition uses the dynamic margin, there is no `MIN_MARGIN` (`validations.py:351`);
  - the pre-trade risk check does not count fees; the price check and the inventory cap are in `execution_prepare.py`;
  - the price-range scan takes up to 100 titles, not 500 (`scanner.py:124`);
  - Avellaneda-Stoikov changes the sell price only, not the evaluation of a candidate (`resale_pricing.py:30`);
  - in DRY_RUN the soft halt starts at 1.5% of drawdown, not at 5% (`dynamic_manager.py:14`), and the state reconciliation does nothing (`inventory.py:47`).
- **Links:** `ALGORITHMS.md` points to the section "Trading Cycle". In `docs/STRATEGY_ROADMAP.md` the phrase about the Kelly price limit is corrected: a positive smoothed OBI raises it, not OFI. Historical documents and older entries of this file keep the old name.
- **Why:** owner's decision, one place for each fact. Part 7 of the audit of the infrastructure, Proceed-merge-flow, 2027-01-01.
- **Verification:** each of the 111 statements of `SYSTEM_FLOW.md` has its place: 29 moved, 73 were there already, 9 left out. The moved ones were compared with the code on `ee409ebd`; an independent read-only check of the table confirmed the order of the checks and found three inaccuracies, which are corrected. The local script `check_docs.py`: 17 documents, WRONG=0. No code, tests or settings are changed, so the test suite was not run.
- **Known limitations:** the 1.5% soft halt of DRY_RUN also works in the backtest, because the backtest runs with `DRY_RUN=True` (`backtest/engine.py:197`): it stops buying from 1.5% of drawdown, the live bot from 5%.

### 2027-01-01 — Docs: old reports are out of the root, one old list is deleted, CONTRIBUTING names the working branch (old-files) (`4728b513`)
- **Before:** three old reports and an old `MEMORY.md` were in the root of the repository, an old analysis of the database was next to the current documents in `docs/`. `docs/VULTURE_EXCEPTIONS.txt` was a list from 2026-08-03 that no script and no test reads. `CONTRIBUTING.md` told to start a branch from `main`, where the code is old.
- **After:** moved, the text is not changed:
  - `MEMORY.md` → `docs/reports/MEMORY_2026-11-28.md` (the date in the name keeps it apart from `docs/MEMORY.md`)
  - `DEAD_CODE_INTEGRATION_PLAN.md` → `docs/reports/DEAD_CODE_INTEGRATION_PLAN.md`
  - `ORACLE_REMOVAL_AND_FORMULA_AUDIT_REPORT.md` → `docs/reports/ORACLE_REMOVAL_AND_FORMULA_AUDIT_REPORT.md`
  - `ORACLE_REMOVAL_FIXES_APPLIED_REPORT.md` → `docs/reports/ORACLE_REMOVAL_FIXES_APPLIED_REPORT.md`
  - `docs/DATABASE_ANALYSIS.md` → `docs/reports/DATABASE_ANALYSIS.md`

  Deleted: `docs/VULTURE_EXCEPTIONS.txt`. `CONTRIBUTING.md`: a branch starts from `test/intramarket-audit` and is updated from it; a merge into `main` needs the owner's separate consent.
- **Not in git:** `auditor_output.md`, `draft_report.md`, `final_report.md` and `final_report_D.md` were local files in the root and never were in the history. The owner deleted them from the root; the copies are in `claude-workspace/archive/2027-01-01-root-reports/`, outside the repository.
- **How:** the owner deleted and moved the files. The five documents have no relative links, so nothing in them had to be corrected. Older entries of this file keep the old names: they describe the files as they were then.
- **Why:** old reports in the root and next to the current documents were easy to take for current ones. Owner's task, part 6 of the audit of the infrastructure, Proceed-old-files, 2027-01-01.
- **Verification:** a search in the instructions, `docs/`, `src/`, `tests/`, `scripts/`, `backtest/` and `.github/` finds no reference to an old place, except the local map `docs/AGENTS.md`, which is not in git and gets its own patch. `check_docs.py` on the 18 current documents: WRONG=0. The code and the tests are not changed, so the test suite was not run.
- **Known limitations:** `CONTRIBUTING.md` does not name the base branch of a pull request. GitHub offers `main`, and `ci.yml` checks only pull requests into `main`.

### 2027-01-01 — Docs: the signature and the date of SECURITY.md (docs-audit-5) (`0a2d9654`)
- **Before:** `SECURITY.md` ended with the same signature twice, "v14.9 | June 2026", and with "Last Updated: December 28, 2025". The bot is v16.2 (`src/config.py:150`). The audit of the documents (docs-audit, entry below) missed it.
- **After:** one signature, "v16.2 | January 2027", and "Last Updated: January 1, 2027".
- **How:** only `SECURITY.md` is changed. The lines were found by a new local script, `check_docs.py`: it compares the file names, the `file:line` references, the settings with their defaults and the version of the bot in the 18 current documents with the code. The script is in `.claude/`, which is not in git.
- **Addition to the entry below:** `9021f4bb` also contains two lines that were corrected after the report of the audit had been checked. `docs/CS2_FINANCIAL_INSTRUMENTS.md:252`: the multipliers of the `opportunity` events are 1.2-1.5 in the calendar, so they raise the required margin too; the report said "below 1". `docs/ARCHITECTURE.md:282`: besides the entry condition, the spread has to be at least 1.3 of the fee (`src/core/target_sniping/validations.py:376`).
- **Why:** owner's task, part 5 of the audit of the infrastructure, Proceed-docs-audit-5, 2027-01-01.
- **Verification:** `check_docs.py` on the 18 documents: WRONG=2 before, these two signatures only, WRONG=0 after. The code, the tests and the settings are not changed and no test reads the file, so the test suite was not run.
- **Known limitations:** the 48 historical documents were not compared with the code. The script does not check the meaning of a text.

### 2027-01-01 — Docs: the documents describe the bot as the code works today (docs-audit) (`9021f4bb`)
- **Before:** `README.md`, `ALGORITHMS.md`, `SYSTEM_FLOW.md`, `docs/ARCHITECTURE.md` and `docs/STRATEGY_ROADMAP.md` called Order Book Imbalance (OBI) the signal that starts a buy, and showed checks that are switched off as working. `REAL_MODE_GUIDE.md` had a check by a real `PATCH` buy, the command `gh secret set DRY_RUN` and a schedule with real deals from the third week. The documents named different versions of the bot, removed modules, `make` targets that do not exist and the wrong address of the repository. `docs/README.md` and `docs/SECURITY.md` pointed to the old description of the database. Five old reports had no mark that they are old.
- **After:** the documents say that a buy has one entry condition: the best bid is above the best ask by the sell fee plus the margin. OBI neither starts nor stops a buy; positive OFI only raises the Kelly price limit. Steps that are off by default are marked as off. Real trading is enabled only by the owner, after the collection of `data-v2` (until 2027-02-17 00:00 UTC), the approval of the criteria and one backtest. The five old reports begin with a line with their date.
- **How:** 230 corrections in 13 documents and one line at the top of 5 more; only wrong lines were changed. No errors were found in `docs/DATABASE.md`, `docs/DMARKET_API_FULL_SPEC.md`, `docs/VPS.md`, `docs/deployment.md` and `docs/MODULE_MANIFEST.yaml`. The code, the tests and the settings are not changed.
- **Why:** owner's task, the last part of the audit of the infrastructure, Proceed-docs-audit, 2027-01-01.
- **Verification:** 732 statements of 18 documents compared with the code, 230 of them wrong; the lists are in `claude-workspace/tmp/infra-audit/p4/out/`. The example test of `CONTRIBUTING.md` passes (3 passed). `check_refs.py` WRONG=0, `skill_ref_check.py` FLAGGED=0, `agent_config_check.py` ERROR=0. No test reads these documents, so the full suite was not run.
- **Known limitations:** 38 statements are not checked: external pages, old measurements, the work on a real server. General facts about the CS2 market in `docs/CS2_FINANCIAL_INSTRUMENTS.md` have no source in the repository.

### 2026-12-31 — Telegram, risk: an answer of the panel arrives, a second copy of the panel is reported (telegram-reliability) (`8e728eec`)
- **Before:** when Telegram refused the Markdown of a message ("can't parse entities"), the command ended with «Внутренняя ошибка»; after a sale that did go through the panel wrote «Продажа не удалась». The panel did not check the length of a message. Two processes with one token got a 409 on `getUpdates`: aiogram repeated the request and wrote to the log only, the owner was not told. `/analyze` was silent while it counted. `ErrorReporter.send_telegram` failed with a `NameError` when aiohttp could not be imported.
- **After:** a message with refused markup is sent once more as plain text with the same buttons; only the request is repeated, not the action of the button. A text over 4096 characters and a photo caption over 1024 are cut and end with «… обрезано». `/errors` leaves out whole the oldest entries that do not fit and says how many it shows. A 409 that lasts 60 s gives one warning; one more message comes when `getUpdates` answers after 60 s without a 409. The panel goes on polling, the error still goes to aiogram. `/analyze` first answers «⏳ Считаю…».
- **How:** new `src/telegram/control_bot/outgoing.py` with `OutgoingTextMiddleware` and `PollingConflictMiddleware`, two layers of the aiogram session, registered in `bot.py`; `commands/errors.py`, `commands/views.py`, `src/risk/error_reporter.py`. +47 tests: the new `test_telegram_outgoing.py`, `test_telegram_errors_command.py`, `test_telegram_alerts.py`, and 2 in `test_fee_utils.py` for the fee list (entry of `df27b352`). The Bot API stub of the tests also checks the caption of a photo. PANIC, selling, liquidation, thresholds and formulas are not changed. README and `docs/` are corrected separately, in the commit that adds this entry.
- **Why:** owner's task, Proceed-telegram-reliability, 2026-12-31. The owner decided that the panel does not stop on a 409.
- **Verification:** 31 of the 47 new tests fail on `7374d6d5` (`red-final.txt`: 31 failed, 138 passed); the other 16 check what had to stay the same. Full suite (`full.txt`): 3109 passed, and 1 passed for the test that runs alone. Both files are in `claude-workspace/tmp/telegram-reliability/`.
- **Known limitations:** the 409 was checked on stubs only, the live Telegram was not called. A 409 caused by a webhook gives the same text about a second copy, the real reason is in the log. The warning goes to `TELEGRAM_CHAT_ID` only. An emoji counts as two characters, so a text with emoji can be cut a little early.

### 2026-12-31 — Tests, docs: `.env.example` is compared with the settings that `src` reads (analysis-types) (`7374d6d5`)
- **Before:** nothing checked that a setting read by the code is described in `.env.example`, or that a name in the example is known to the code. The test about an extra column in an old database read a table without the extra column. `docs/DATABASE.md` said that the version of the state schema is 3, `docs/VPS.md` named the old date of the check on data.
- **After:** a test fails when `src` reads a setting that is not in `.env.example`, or when the example has a name that `src` does not know. The schema test adds the column and runs the old SELECT and INSERT on that table. `docs/DATABASE.md` says version 5 and what versions 4 and 5 added; `docs/VPS.md` says after 17 February 2027.
- **How:** new `tests/unit/test_env_example_sync.py`, `tests/db/test_legacy_schema_migration.py`, two documents. The test does not open `.env`. The code of the bot is not changed.
- **Why:** owner's task, 2026-12-31.
- **Verification:** in a temporary copy a new read of the environment, a dead name in the example and a read by a variable each give 1 failed, 2 passed (`claude-workspace/tmp/analysis-types/mutations.txt`). Full suite (`full-suite-part2.txt` in the same folder): 3062 passed, and 1 passed for the test that runs alone.
- **Known limitations:** 19 settings that `src` reads are still not described in `.env.example`. They are listed in the test, the list may only get shorter.

### 2026-12-30 — API, fees: the list of reduced fees is read to its end (fees-pages) (`df27b352`)
- **Before:** the bot read at most 2000 titles with a reduced fee (100 pages of 20) and counted the rest at 10%. The list is longer: on 2026-12-30 a request with `offset=2000` returned 100 more titles. A failed page lost everything that had been read.
- **After:** pages of 100, up to 1000 pages, 90 s for the whole reading. A failure or the end of the time on a later page keeps what was read and marks the list as incomplete. An incomplete list adds to the old one: entries that have not expired stay, the default fee comes from the new answer, and the next reading is in 10 minutes instead of 6 hours. A whole list without a single usable title ends the discounts, as before; if it ended live ones, the next reading is also in 10 minutes. A failure of the first page is still an error.
- **How:** `get_customized_fees_all` in `src/api/dmarket_api_client/fees.py`, `refresh_fee_schedule` and `_merge_partial` in `src/utils/fee_utils.py`; new tests in `test_f12_fee_schedule.py` and `test_fee_utils.py`. Trading thresholds, formulas and `UNKNOWN_FEE_RATE` are not changed.
- **Why:** owner's decisions of 2026-12-30.
- **Verification:** full suite: 3060 passed (`claude-workspace/tmp/fees-pages4-full.txt`). Two changes made on purpose in a copy were not caught by the tests of this commit: every whole list read again in 10 minutes, and only the first entry of a title checked (`fees-pages4-probe.txt`). `8e728eec` adds a test for each.
- **Known limitations:** the collector and the maker backtest take an incomplete list for a whole one; to be closed before the tag `collect-v2` is moved. An item already on sale does not get a higher price when the reduced fee of its title ends: repricing only lowers a price. The full length of the list is not known.

### 2026-12-30 — Core, DB: a buy is written before its request and linked by the id of the offer (buy-intents) (`65598fe8`, `bf087c95`)
- **Before:** a buy was written to the database only after DMarket answered, so a process stopped during the request lost it. On the buying path a 3xx, an answer that could not be read and a `UnicodeDecodeError` counted as a refusal, and any error with the word "circuit" in its text counted as not sent. A buy without an answer whose item did not come in 24 hours was closed with a line in the log only. An item in the inventory was linked to a buy by its title: with two buys of one title, to the oldest.
- **After:** with real money a row in `buy_intents` is written before the request; if it cannot be written, nothing is bought. After the answer the row is closed as `answered`, `refused` or `unknown`. A row left open by a stopped process is settled at the start and before each buy, and only what is missing is recorded. Only a 4xx that DMarket itself answered, except 429, is a refusal. The owner gets a message when a buy without an answer is closed as failed, and another if an item of that title comes later: it is recorded as the owner's copy and is not sold. A buy keeps `attributes.id` of the offer; the inventory check links an item by this id first and by the title when no buy has it. A link by title with several candidates gives a warning in the log.
- **How:** new `src/db/price_history/buy_intents.py`; `execution.py`, `scheduler.py`, `resale_prod.py`, `resale_results.py`, `filter.py`, `item_utils.py`, `schema.py`. The state schema goes from 3 to 5: version 4 is the table `buy_intents`, version 5 the column `virtual_inventory.offer_attr_id`. Both only add, old rows are not changed. Tests: `test_buy_intents.py`, `test_expired_buys_are_reported.py`, `test_link_by_offer_id.py`.
- **Why:** closes the limitation of the buying path named in the entry redirect-unknown (2026-12-26).
- **Verification:** one run for all eight commits of 2026-12-30 together (`847307dc`..`bf087c95`, this entry and telegram-panel), not for each of them. Installation on the Deck, 2026-12-30, Python 3.14.8: the tree `1b32ca0a6785715fd57ce0cb92e4843cfc3aaed7` matches, 3020 passed in 210.44s, exit code of pytest 0 (source: raw output of the owner). CI for `bf087c95`: run 52804999994, Success, 4m 49s.
- **Known limitations:** that the bought item keeps the id of the offer is not confirmed live; if it does not, the link goes by the title, as before. In DRY_RUN no intent is written, so this path has not run in simulation.

### 2026-12-30 — Telegram: `/errors`, `/notify`, the panel in Russian, alerts survive a restart (telegram-panel) (`847307dc`, `f0e61e71`, `4a308c34`, `51e93827`, `4cff9169`, `9d617c2a`)
- **Before:** to see an error the owner had to open the log on the server. Scheduled reports could not be switched off. The texts of the panel, the alerts and the reports were partly in English. Alerts that waited to be sent were kept in memory and were lost at a restart.
- **After:** `/errors` shows up to 10 last records of the level ERROR and above, with the Telegram token masked; nothing is written to disk. `/notify` switches each scheduled report (`hourly`, `cron`, `daily`, `weekly`) and sets quiet hours and the time zone. In quiet hours information messages come without a sound; warnings and crashes keep theirs. The texts are in Russian; the names of the commands and the main buttons (START, STOP, PANIC, SELL-TOP) are the same. Waiting alerts are written to `data/notifier_queue_<role>.json` and are sent first after a restart; a queue older than 6 hours is dropped.
- **How:** new `error_log.py`, `commands/errors.py` and `commands/notify.py` in `src/telegram/control_bot/`, `src/telegram/notify_settings.py` (settings in `data/notify_settings.json`); `notifier.py`, `telegram_reporter.py`, the texts of the panel. New tests: `test_telegram_errors_command.py`, `test_telegram_notify_settings.py`, `test_telegram_notifier_restart.py`; tests that compared English texts now compare the Russian ones.
- **Why:** to see the errors in Telegram without opening the server (docstring of `error_log.py`), and to have one language in the panel, the alerts and the reports (`4a308c34`).
- **Verification:** one run for all eight commits of 2026-12-30 together (`847307dc`..`bf087c95`, this entry and buy-intents), not for each of them. Installation on the Deck, 2026-12-30, Python 3.14.8: the tree `1b32ca0a6785715fd57ce0cb92e4843cfc3aaed7` matches, 3020 passed in 210.44s, exit code of pytest 0 (source: raw output of the owner). CI for `bf087c95`: run 52804999994, Success, 4m 49s.
- **Known limitations:** `/errors` shows only the errors of the process of the panel since its start; a trading loop started as `python -m src` is a separate process. The keys of the PANIC report are left in English on purpose. The answer to `/start_bot` still names the mode in English (`SIMULATION`, `LIVE`). A process stopped right after a send can send that alert twice.

### 2026-12-27 — Backtest: one market rule for all variants, a separate rho for M2, three reference lines (report-patches) (`f7223fc9`, `6146a62a`, `efe8cf39`, `daa23281`, `f59db1cd`)
- **Before:** in `signal_metrics` the market of the variants of the bot took only quotes of the exact tick of the buy and of the sale, variant C also took older ones, up to an hour. The interval of M2 used the rho of excess returns, from which the common market move is already subtracted. Variant C printed an empty line for the 100 cheapest titles. Its loader dropped quotes with ask equal to bid, which the bot keeps.
- **After:** all variants use the last valid quote at or before each edge, at most 3600 s old. `price_dispersion` also writes `rho_raw`, the rho of raw returns; `signal_metrics` takes it as `--rho-raw` for the interval of M2, in the reference line of the 100 cheapest titles too, and gives no verdict without it. Variant C marks the line of the 100 cheapest as not computed. Its loader drops only quotes with ask below bid. The report has three new lines: the market return beside M2, the Holm correction over the main cells, and variant C with the counter reset at each re-pricing (`maker_run --fill careful-reset`, then `--reset-run`). They are for reference only and are not among the 36 checks (12 for each of three variants).
- **How:** `backtest/signal_metrics.py`, `price_dispersion.py`, `maker_run.py`, `maker_scheme.py`. The market of the variants of the bot is read in one sweep that keeps one number per title and trade edge. +12 tests: 11 in the new `test_report_fixes.py`, 1 in `test_signal_metrics.py`; three tests of the market have new expected numbers because of the new rule. The docstrings of `signal_metrics.py`, `price_dispersion.py` and `maker_run.py` now state these rules. Buying rules, thresholds and `src/` are not changed. `docs/ARCHITECTURE.md` names the two rho.
- **Why:** owner's patches, applied with `git am` on `5a7e3452`, 2026-12-27. The first installation, four commits (the last one `e07ec4fc`), is replaced by these five.
- **Verification:** on `f59db1cd`: full suite 2971 passed, and 1 passed for the test that runs alone; ruff clean; basedpyright 169 errors, as before; `archy_check` passed. No backtest was run on real data.

### 2026-12-27 — Backtest, analysis, core: reports name the past attempts, descriptions match the code (report-lines) (`a6ee756d`, `f5f80c8b`)
- **Before:** docstrings promised more than the code does: `normalized_obi` cited Cont et al. as the source of its formula, `ofi` carried over the result of their paper, `demand_strategy.py` called OFI the primary signal. The backtest reports showed the correction for multiple checks, but not that other runs on real data came before, nor that the intervals of the matrix have no correction. `docs/ARCHITECTURE.md` said that no backtest had run on the dataset.
- **After:** the docstrings say what is counted: all buy orders and all non-P2P offers of a title, not the queues at the best prices; OFI is the change of OBI between scans and only halves the score below -0.1; the careful mode of scheme C is not a lower bound. The matrix report and `signal_metrics` list the past attempts, 22 confirmed and 6 not. The matrix report counts its intervals (64 now) and marks them as uncorrected. The JSON of `maker_run` and `signal_metrics` has the shares of unfilled orders, unsold items and sales at the loss limit. `docs/ARCHITECTURE.md` names the runs on the old snapshots and says that nothing has run on `data-v2`.
- **How:** `a6ee756d`: docstrings in `obi.py`, `demand_strategy.py` and `maker_scheme.py`. `f5f80c8b`: new `backtest/past_attempts.py`; `matrix_report.py`, `signal_metrics.py`, `maker_run.py`, and the flag `Deal.at_loss_limit` in `maker_scheme.py`; +8 tests in four files of `tests/backtest/`. Deals, M1, M2 and the verdicts are not changed.
- **Why:** owner's tasks after the review of the literature, 2026-12-26 and 2026-12-27.
- **Verification:** `a6ee756d`: `ast.dump` without docstrings equals the one before; full suite 2951 passed, and 1 passed for the test that runs alone. `f5f80c8b`: on the same synthetic data before and after, all 14 JSON files are equal without the new keys; full suite 2959 passed, and 1 passed for the test that runs alone; basedpyright 169 errors, as before. No backtest was run on real data.
- **Known limitations:** four past attempts are confirmed by the owner's documents, their reports are not on the Deck. The numbers 22 and 6 are written in `tests/backtest/test_signal_metrics.py` and have to be changed together with the list.

### 2026-12-26 — API, selling, panel log: a redirect does not take the key, a lost answer is not a refusal (redirect-unknown, panel-log) (`76fa2656`, `b79eb071`)
- **Before:** aiohttp followed redirects and sent `X-Api-Key` and the signature to the new address. An answer it could not read came as a plain `ClientResponseError` with status 400: liquidation took it for a refusal and listed the items again one by one. In the Telegram panel the text of an error inside a structlog traceback went past the `SecurityAuditor` filter; when the event itself held a key, the line was lost and the original error was printed to stderr.
- **After:** any 3xx is a `DMarketResponseError` with its own status, and no second request is sent. When selling, only a 4xx that DMarket itself answered, except 429, is a refusal. After an unreadable answer or a 3xx, liquidation reports the outcome as unknown and does not list again; ordinary listing leaves the item `idle` until the next cycle instead of writing `list_error` and waiting an hour. An error before the request is sent, such as `ValueError`, still writes `list_error`. The panel log keeps the traceback and cleans every field of the event, in plain and in JSON format.
- **How:** `allow_redirects=False` in `_send` (`core.py`); `_is_definite_rejection` in `resale_results.py`, used by `position_guard.py` and `resale_prod.py`; `_scrub_event` and `_wrap_scrubbed_event` in `src/utils/logging_setup.py`. +26 tests in `tests/contract/test_redirects_and_lost_answers.py` on local servers, +12 in `tests/unit/test_panel_log.py`, all with fake keys; one of them checks that importing the API client keeps the log settings of the panel. Two tests of the old redirect behaviour are replaced by one. Thresholds, formulas and the code of the buying path are not changed.
- **Why:** owner's task, Proceed-redirect-unknown and Proceed-panel-log, 2026-12-26.
- **Verification:** 34 of the 38 new tests fail on `00e654d9`; the other 4 check what had to stay the same. Full suite: 2951 passed, and 1 passed for the test that runs alone. No backtest was run.
- **Known limitations:** on the buying path (`execution.py:94`) an unreadable answer, a 3xx and a `UnicodeDecodeError` still count as a refusal, so a purchase that did go through would not be recorded. To be fixed after the backtest and before `DRY_RUN=false`. Ordinary listing also takes a `UnicodeDecodeError` for a refusal and waits an hour. Whether the live DMarket sends redirects was not checked; gitleaks was not run.

### 2026-12-26 — API: a DMarket error no longer holds the key and the signature (error-headers) (`281d661e`)
- **Before:** aiohttp keeps the headers of the request in every `ClientResponseError`, so `repr(e)` and `e.args` showed `X-Api-Key` and `X-Request-Sign`. The answers in `history` held them again. `str(e)` and a plain traceback did not show them.
- **After:** the request headers are removed and `history` is emptied, also in the errors that the circuit breakers receive and in those that aiohttp raises itself (`TooManyRedirects`). The type, address, method, status, text, answer headers and `dm_*` fields are the same.
- **How:** `drop_request_headers` in `exceptions.py`, called in `_send` (`core.py`) and twice in `response_handler.py`. +13 tests in `tests/contract/test_client_error_secrets.py`, on a local server with a fake key. Retries, breakers, thresholds, formulas and the buying path are not changed.
- **Why:** owner's task F1, Proceed-error-headers, 2026-12-26.
- **Verification:** 9 of the 13 tests fail on `526dd3b7`, the other 4 check that the rest of the error is kept. Full suite: 2914 passed, and 1 passed for the test that runs alone.
- **Not done:** a traceback with local variables still shows the key; the log of the bot does not print them. On a redirect to another host aiohttp sends the key and the signature there. gitleaks was not run.

### 2026-12-26 — API, logs: keys and the request signature stay out of the log (log-secrets) (`2fc30e7a`)
- **Before:** `python -m src` left structlog without settings, so the API client printed to stdout by itself, past the `SecurityAuditor` filter and `LOG_LEVEL`. With rich installed (`requirements-dev.txt`), a traceback showed the local variables of every frame: the public key and the signature, and the secret key when the signing itself failed. The Docker image has no rich.
- **After:** the API client package hands structlog events to the standard logging, unless the process has set up structlog itself, as the Telegram panel does. Tracebacks stay, without the values of variables. `account.py` logs only the type of the error and the HTTP status. A pump blacklist that cannot be read at the start is a warning with the type of the error, it was debug.
- **How:** `route_structlog_to_logging` in `src/utils/logging_setup.py`, called in `src/api/dmarket_api_client/__init__.py`; `error_brief` in `exceptions.py`; `account.py`, `src/risk/pump_detector.py`. +12 tests in `tests/unit/test_log_secrets.py`: 4 run the real logging setup of the bot in its own process with fake keys and rich, 8 check the messages of `account.py`; +1 in `tests/risk/test_pump_restore.py`. Thresholds, formulas and the buying path are not changed.
- **Why:** owner's task, Proceed-log-secrets, 2026-12-26.
- **Verification:** the 13 tests fail on `d6a2838d`. Full suite: 2901 passed, and 1 passed for the test that runs alone.
- **Not done:** `repr` of a DMarket error still holds the key and the signature, nothing in `src/` logs it now. In the Telegram panel the filter does not clean the error text inside a structlog traceback. No test checks that the panel keeps its own structlog settings. Old files in `logs/` with parts of the public key and of signatures are left as they are.

### 2026-12-26 — Docs: line numbers after the docstrings and two fixes (docs-refs-2)
- **Before:** the docstrings (`47cf1044`) and the two fixes below moved lines, so references in documents and in comments of tests pointed at other code. Some were wrong before that: `docs/MEMORY.md` named `inventory.py:95` for a call that is at `:118`.
- **After:** 12 references in `MEMORY.md`, `docs/ARCHITECTURE.md`, `docs/MEMORY.md`, `docs/STRATEGY_ROADMAP.md` and three test files show the code they describe. 47 more are corrected in the local skills, which are not in git.
- **How:** numbers only, no code changed. Dated reports are left as they were.
- **Why:** owner's task, 2026-12-26.
- **Verification:** every new line was opened and compared with the sentence. `skill_ref_check.py`: `FILES=65 FLAGGED=0`.

### 2026-12-26 — Core: a failed inventory check is visible in the log (sync-warning) (`bf4e95fd`)
- **Before:** `_sync_inventory_statuses` wrote its own failures at debug only, and a request that DMarket did not answer (the client returns None) ended the check without a word about the consequence. Reverted and missing items could go unnoticed.
- **After:** one warning per series of failures and one message when a check completes again. The warning names the type of the error; for a failed request it says "inventory not read", because the client returns None without the type. The text of the error is not written, it may hold the API response. The commented-out rollback check stays off.
- **How:** `src/core/target_sniping/inventory.py`; +5 tests in `tests/unit/test_inventory_sync_warning.py`, one of them with the real client.
- **Why:** owner's task, 2026-12-26.
- **Verification:** the 5 tests fail on `06bff1e1`. Full suite with both fixes: 2888 passed, and 1 passed for the test that runs alone.
- **Not done:** the client's own warning in `account.py:218` still comes with every failed request and carries the error text.

### 2026-12-26 — Risk: the block after a price spike survives a restart (pump-restore) (`0cd7bb33`)
- **Before:** `get_active_pump_blacklist` selected 3 of the 7 columns, `restore_from_disk` stopped with an IndexError, and after a restart the bot could buy a title blocked for 24 hours. The log had one line, "restore failed".
- **After:** all 7 columns are selected and the title stays blocked. An entry with unreadable numbers is skipped with a warning and does not stop the others. A restore sends no Telegram message.
- **How:** `src/db/price_history/pump_blacklist.py`, `src/risk/pump_detector.py`; +10 tests in `tests/risk/test_pump_restore.py` on real SQLite in a temp folder. Thresholds and buy conditions are not changed.
- **Why:** owner's task, 2026-12-26.
- **Verification:** the 10 tests fail on `06bff1e1`. The backtest runs with its own temp database and does not read the working list.

### 2026-12-25 — Src: docstrings where a mistake costs money (docstrings) (`47cf1044`)
- **Before:** units and failure values were not written down: `get_user_offers` returns cents under the key `USD`, `_get_current_price` returns 0.0 for an unknown price. Some docstrings contradicted the code: `rank_candidates_by_spread` named a formula without fees, `_sync_inventory_statuses` promised a check of the transaction history, `_prod_list_unlocked` cited the removed oracle.
- **After:** 30 docstrings say the unit, the meaning of None, 0.0, False and an empty list, and whether a balance includes `BALANCE_RESERVE_USD`. The contradicting texts are corrected.
- **How:** docstrings only, 25 files in `src/`. No code or comment changed, `src/collector/` is untouched, no tests added.
- **Why:** owner's decision, Proceed-docstrings, 2026-12-25.
- **Verification:** the AST and the comments of the 25 files without docstrings equal those of `85109c1b`. Full suite: 2873 passed, and 1 passed for the test that runs alone.
- **Not done:** 61 `file:line` references in skills and documents still point at the old lines. The code errors found on the way are not fixed. How DMarket answers in four cases was not checked against the live API.

### 2026-12-25 — Scripts: a check that could not start is removed (remove-sandbox-check) (`b973f214`)
- **Before:** `scripts/sandbox_filter_check.py` (282 lines) imported `src.api.oracle_factory` (line 23) and `src.core.limit_orders` (line 25). Neither module is in the repository, so the script stopped at the import.
- **After:** the script is deleted. `docs/reports/final_report.md` still names it: that report is a historical record.
- **How:** one file deleted, no other code or test changed.
- **Why:** owner's decision, Proceed-remove-sandbox-check, 2026-12-25.
- **Verification:** on `b973f214`, `git grep sandbox_filter_check` finds only the two lines of `docs/reports/final_report.md`. The test suite was not run for this entry.

### 2026-12-25 — Docs: line numbers and links follow the code (docs-refs) (`ffdf4937`)
- **Before:** Current State in `docs/ARCHITECTURE.md` pointed at old lines, for example `DMarketAPIClient` at `core.py:135` instead of `:56`. It named collector 1.2, the workflow `obi-data-collection.yml` and the branch `data`. `docs/README.md` linked to two files deleted on 2026-12-11.
- **After:** the line numbers match the code, the collector is 1.3 with `obi-collector.yml` and the branch `data-v2`. The two links in `docs/README.md` are plain names marked as deleted. `get_sell_fee_rate` is at `fee_utils.py:82` in all three documents.
- **How:** `docs/ARCHITECTURE.md`, `docs/README.md`, `docs/STRATEGY_ROADMAP.md`: 12 lines replaced, no code changed.
- **Why:** owner's decision, Proceed-docs-refs, 2026-12-25.
- **Verification:** every `file:line` in the changed lines was opened again on `b973f214` and shows the named code. The test suite was not run for this entry.

### 2026-12-25 — Infra: leftovers of the old agent tools are removed (infra-rebuild) (`5918cd4d`)
- **Before:** the repository kept hook scripts and settings of agent tools that are no longer used: `difftastic_gate.sh`, `pre_danger_gate.sh`, `quality_enforcer.sh`, `stop_gate.sh`, `qartez-bridge/` in `scripts/`, and `docs/settings.json`. Nothing in the repository called them.
- **After:** these seven files are deleted. The lines about the old tools are gone from `.gitignore`, `.dockerignore` and `docs/MEMORY.md`, and `start_telegram_bot.sh` no longer looks for the bot in `/tmp/opencode/Dmarket_bot`.
- **How:** 11 files, 212 lines deleted, none added. `src/` and `tests/` are untouched.
- **Why:** owner's decision, 2026-12-25.
- **Verification:** `git grep` on `b973f214` finds none of the deleted script names. The full suite on `66a3186f`, which includes this commit: 2873 passed, and 1 passed for the test that runs alone. CI on `66a3186f`: all six jobs passed.

### 2026-12-25 — Core, telegram: the rest of the unread bids and of the held money (four-questions-rest)
- **Before:** when the buy orders of a title could not be read, `/sell_item` offered to sell at the best offer as if it were a bid, and auto-listing in DRY_RUN listed at it, which the live bot does not do. When the bot had found out that held sale money is not in `usd`, Telegram still took it from the available money a second time and left it out of the equity.
- **After:** `/sell_item` shows no Sell button and answers «Список заявок не прочитан, попробуйте позже.», a confirmed sale stops with the same text. Auto-listing in DRY_RUN waits for the next cycle. With held money outside of `usd`, /balance, /portfolio, /status, /daily and the daily report show available = `usd` and an equity with the held money; the Frozen line stays.
- **How:** `bid_known` in `sell_item.py` and `resale_dry.py`; `account_equity` in `held_money.py`, used by `fetch_equity` and by the daily report. It takes the verdict from the DB and the held sum from the balance answer, or the last saved sum when the balance came from the cache. Tests: `test_sell_item_unread_bids.py`, `test_held_money_in_telegram.py`.
- **Why:** findings of the audit of four-questions, owner's request, 2026-12-25. The money for buys, the limits and the drawdown are as before. While the verdict is «inside» or unknown, and in DRY_RUN, Telegram shows the same numbers as before.
- **Not done:** the daily report compares the equity with the snapshot of the day before, so on the first day after the verdict «outside» the change includes the held money.

### 2026-12-24 — Risk, core: four open questions of the drawdown and the sale (four-questions)
- **Before:**
  - The price of a lost buy left the peak even when the money did not come back, so the profit of other deals hid the loss: $6.58 lost and $6.60 earned gave 0% instead of 13.03%.
  - A bid whose buy orders could not be read was replaced by the best offer, and a sale took that for a real bid.
  - `get_user_inventory_detailed` answered `[]` both to a failure and to an empty inventory, so the only item of the account, once cancelled, stayed open.
  - Nobody knows whether `usd` of the balance holds the money DMarket keeps after a sale. If not, every sale looks like a drawdown.
- **After:**
  - Only what came back leaves the peak: the smaller of the price and the growth of the money that the bot's own trades do not explain (cash + all buys - net sales). The growth of a buy is a segment from the lowest value since it opened (`low`) to `low + rise`. The refund of a lost buy takes the lower part of its segment, and the other open buys lose only what their segments share with it. So one refund is not counted for two buys, and a buy made after a refund keeps its own.
  - `/sell` answers «список заявок не прочитан, попробуйте позже», auto-listing waits for the next cycle.
  - A failure is `None` and changes nothing; an empty inventory is believed after three empty answers in a row.
  - The bot compares `usd` and `usdTradeProtected` of its own balance answers and finds out itself. Money outside of `usd` is added to the equity for the drawdown only, never to the cash for buys, and `frozen` is not taken from the cash a second time. While it is unknown, held money keeps the peak from rising. A new answer goes to the log and once to Telegram. A balance from the cache does not raise the peak.
- **How:** `settle_equity` and `_take_refunds` in `risk_manager.py`, `get_trade_totals` in the DB, `bid_known` in `crossed_bids.py`, `_EMPTY_ANSWERS` in `inventory.py`, new `src/core/held_money.py`, `last_balance` of the client. Tests: `test_spurious_growth.py`, `test_held_money.py`, `test_sell_without_price.py`.
- **Why:** owner's request, 2026-12-24. No new requests to DMarket, no threshold changes, buys are priced as before. In DRY_RUN the equity is as before, the bot only remembers the answer about the held money.
- **Not done:** if the owner tops up the account while a buy is on its way, the deposit looks like a refund, and a loss up to that sum is not seen. The same happens to a refund that comes after its row was written off while another buy is open, to an unanswered buy that never went through, and to a sale that is in the closed list a cycle before its money. A buy open at the update to this version loses its whole price from the peak, as before, until the inventory confirms it. `usdTradeProtected` is not in the documentation; the saved live answers have it as "0", a real sum was never seen. If it fell without a change of `usd`, a known "outside" stays: a reverted sale looks the same. Stop-loss, take-profit and repricing still use the best offer when the buy orders are not read.

### 2026-12-24 — Risk: one reading of the equity is not a peak (peak-on-sale)
- **Before:** the equity is the money plus the price of the open rows. DMarket moves the money, the bot closes the rows, and in between a sold item was counted twice. Any reading could become the peak, also the one of `pre_trade_check` before the sales were checked: an item bought for $3.00 and sold for $3.60 on a $43.91 account left a peak of $47.15 instead of $44.15, a drawdown of 6.36% and halted buys. Money taken late for a buy would do the same.
- **After:** with real money the peak rises only to what two checked readings in a row agree on. A reading is checked when it is taken at the end of a cycle that has read the whole list of closed offers, or had no sale to look for. All other readings update the equity and the drawdown only. The drawdown is never below zero.
- **How:** `settle_equity` in `risk_manager.py`, the last checked reading is saved with the risk state; `_sales_checked` is set by `_check_external_sales` and cleared at the start of a cycle. Tests: `tests/risk/test_sale_drawdown.py`.
- **Why:** finding of the audit of sell-and-lost-buy, owner's request, 2026-12-24. No threshold changes. DRY_RUN and the backtest are as before: there the money and the rows change together.
- **Not done:** a peak already saved is not corrected. The bot reads at most 500 closed offers; while a listed item is not among them and the list is longer, no reading is checked and the peak does not rise.

### 2026-12-24 — Core, risk: /sell without a price, false drawdown after a cancelled buy (sell-and-lost-buy)
- **Before:** `/sell` made up a price from the cost when there was no buy order to list at or the price request failed: an item bought for $10 went on sale for $11.78 with the cheapest offer at $20. Since real-bid the same happened to a title with special buy orders only. A buy that never arrived and was refunded before its row was closed was counted twice in the equity; the peak kept that sum, so closing a $3 buy on a $43.91 account showed a drawdown of 6.40% and stopped the buys for good. An item cancelled after delivery (`phantom`) did the same.
- **After:** `/sell` does not list such an item, in DRY_RUN too, and names it with the reason (no ordinary buy order, or no prices from DMarket) in the log and in the Telegram answer. The limit of 5 counts listed items, so items without a bid do not keep the others from being listed. The price of a buy written off (`failed`, `phantom`) leaves only the peaks seen since the item was last known to be there. If the money did not come back, the earlier peak stays: a loss of $3 is seen as 6.83% and stops the buys.
- **How:** `resale_pipeline.py`, `sell_top` in `views.py`. `RiskManager` keeps the highest equity per set of open buys (`track_open_buys`), saved with the risk state; the comparison with the real inventory, every 20 cycles, confirms the peaks of the items it sees (`confirm_buys`), except those DMarket marks as reverted or sold. The outcome of a buy is read from the DB at the start and end of a cycle, so a restart in between loses nothing. Tests: `tests/unit/test_sell_without_price.py`, `tests/risk/test_lost_buy_drawdown.py`.
- **Why:** two findings of the audit of the day's patches, owner's request, 2026-12-24. No threshold or formula changes.
- **Not done:** a false peak saved before this change is not corrected. A sold item counted twice until its row was closed: fixed in peak-on-sale. A loss hidden by profits, a sale at the best offer when the buy orders are not read, the only item of the account cancelled: fixed in four-questions.

### 2026-12-24 — Core, docs: final review of the patches of the day (final-review)
- **Before:** a buy closed as not delivered (entry below) stayed an open position in the trade history. The next copy of the title took its price: bought for $10, sold for $9, the history showed a profit of $1.50 instead of a loss of $1. `docs/MODULE_MANIFEST.yaml` did not list `buy_orders.py`, `user_targets.py` and `crossed_bids.py`, and the file tree in ARCHITECTURE.md described `market.py` and `fees.py` as they were before the split.
- **After:** the position of an undelivered buy is removed (`forget_buy` in `profit_tracker.py`). The manifest and the tree match the code.
- **How:** all eight patches were read again as one diff; mypy compared with the code before them (one new message, a missing declaration, is gone).
- **Why:** owner's request to check the patches after so many corrections, 2026-12-24. No threshold or formula changes.

### 2026-12-24 — API, core: no P2P anywhere, second check against the documentation (no-p2p-doc-check)
- **Before:** `buy_items` passed on `type: "p2p"` if a caller asked for it, and a test kept it so; no code of the bot did. The fee and listing requests relied on the default offer type. The limiter let through up to 13 market requests, 8 `last-sales` and 40 other requests in one second, the documented limits are 10, 6 and 20: at the 0.7 margin the bucket plus its refill exceed the limit, and `aggregated-prices` had a bucket of its own although DMarket counts all other methods together. `offers:batchCreate` waited in the queue of the market scan. A buy accepted as `TxPending` whose item never came stayed in the inventory for good: counted in the equity, never sold, nobody told.
- **After:** `offers-buy`, `customized-fees` and `offers:batchCreate` always say `dmarket`, and an offer marked `p2p` is not usable. At most 9, 5 and 19 requests in one second at every margin. An accepted buy without an item 24 hours after the end of its lock (8 days after the buy) is closed as failed, with one Telegram message.
- **How:** `targets.py`, `fees.py`, `offers.py`, `item_utils.py`; `_rate_and_capacity` in `rate_limiter.py`, exact paths instead of prefixes; `close_undelivered_buys` in `inventory.py`, called only after the whole inventory was read. The reference has one row about P2P instead of four.
- **Why:** the owner does not use P2P; second check of every item of the documentation asked for by the owner, 2026-12-24. No threshold or formula changes.
- **Not done:** the collector is frozen and not touched. When a buy is closed, the equity falls by its price, as with a phantom item. `last-sales` returns the last 20 sales of any age, the filters that ask for 7 days get them all: a change of the signals, only after a backtest.

### 2026-12-24 — API, docs: the client and the reference follow the whole DMarket documentation (api-docs)
- **Before:** a buy order for one float range, pattern or phase was recognised only by the names of the create request. The list of own targets and `last-sales` write the same demands as a nested `cs2` group, `floatPart`, `phaseTitle` or `isAdvanced: true`; an order written so counted as ordinary, and the bot bought because of it. A title encoded twice in the path is answered with 200 and the orders of another item, which nothing checked. The client could not list, create or delete own targets. `docs/DMARKET_API_FULL_SPEC.md` was a copy of v1.1.0 of January 2026 with a wrong signature order and removed endpoints.
- **After:** `buy_orders.py` reads nested groups and unset enum values, counts an attribute it does not know as a demand and logs it, and refuses orders of another title. `user_targets.py` has the four target endpoints of spec v2.0.0; no trading code calls them. The reference is rewritten: all 30 operations, the unit of every price, limits, what the bot uses and why the rest is left out.
- **How:** new `buy_orders.py`, `user_targets.py`, `tests/fixtures/dmarket_spec_v2_targets.json` (the hand-written entry in `tests/contract/spec.py` is gone), `tests/contract/test_user_targets.py`; breaker groups for the new paths; endpoint table of ARCHITECTURE.md.
- **Why:** full reading of the DMarket documentation asked for by the owner, 2026-12-24. No threshold or formula changes; the stricter reading of buy orders can only refuse a buy.
- **Correction of the entry below:** the unit of `targets-by-title` is not a guess. The live spec page says "Target price in USD cents, as a decimal string". The names inside `attributes` are still not described there.
- **Not done:** the new methods were never called live. `last-sales` marks sales to orders with conditions (`orderAttributes.isAdvanced`), but the collected data has no such column, so the backtest of buying with own targets counts them as fills of an ordinary target. DMarket lets a protected item be listed at once, the bot waits 168 hours: a change of the strategy, only after a backtest.

### 2026-12-24 — Core, API: the bid that makes the bot buy must be real for the item it buys (real-bid)
- **Before:** a buy needs a best bid above the best ask. `orderBestPrice` is the best of all buy orders, also of those that accept one float range, pattern or phase only, and the bot took it for the price of any copy. The price-range scan asks for no order, so its "cheapest" offer could cost more than the best ask, and the bot bought that one. A premium for the float or stickers counted as profit, but selling lists at the best bid and never asks for it: an item for $1.20 was bought at a bid that returns $1.16.
- **After:** for a bid above the ask the bot reads the buy orders of the title and counts only those that any copy fits. If they cannot be read, the bid counts as the ask and nothing is bought. The same bid is used for listing, take-profit, `/liquidate` and the sell buttons. A dear offer of the price-range scan gives way to the cheapest one. An item is not bought if the bid alone, after the fee, does not return its price; rare items, which the bot keeps for the owner, are judged as before.
- **How:** `get_ordinary_bid` in `market.py`, `crossed_bids.py`, `_replace_dear_offers` in `cycle_orchestrator.py`, one check in `buy_decision.py`. A title with a normal book costs no extra request. Tests: `tests/unit/test_real_bid.py`.
- **Why:** check of the API and the algorithms asked for by the owner, 2026-12-24. No threshold changes; the three changes can only refuse a buy or make it cheaper.
- **Not done:** the answer of `targets-by-title` was not read live: the names of the attributes come from the spec of creating targets, the unit (cents) from the project's unit map. The collected data does not tell special buy orders from ordinary ones, so the backtest counts every bid and its result for this rule is an upper bound.

### 2026-12-24 — Telegram: review of the four patches of the day (review-fixes)
- **Before:** when DMarket refused the API keys, the owner was told "сбой связи", and TROUBLESHOOTING.md said that it passes by itself. A cycle that hung after a failed one was reported with the reason of the failed one. Failed first cycles showed "первый проход ещё не закончен". `/profits` counted listed items at a 10% fee until START loads the fee list and did not say so. `/analyze` showed zeros when only the owner's own items had been sold.
- **After:** "DMarket отказал в доступе (HTTP 401), проверьте ключи API", also while the client pauses its requests after the refusals; a hanging cycle is named; the failure is shown in `/status` before the 10 minutes are over; `/profits` marks the assumed fee; `/analyze` says that there is not enough data.
- **How:** `ConnectionProblem` and `CycleWatch` in `cycle_watch.py`, `fees_loaded` in `fee_utils.py`, `formatters.py`.
- **Why:** deep check of the patches asked for by the owner, 2026-12-24. Buys, sales and the profit figures of closed sales do not change.

### 2026-12-24 — Telegram and backtest: reports of the profit (profit-reports)
- **Before:** `/profits` and `/daily` counted the owner's own items and reverted sales as trades, so the win rate was too low (1 win of 2 showed as 25%). `/analyze` took the whole price of such an item for a profit of the bot. `/profits` left out locked and listed items. The backtest charged 10% on every held item, also on titles that pay 2%.
- **After:** a trade is an item the bot bought and really sold. Held items include locked and listed ones; a listed item is valued at its own list price after the fee, so a stop-loss offer shows its loss. The backtest marks a held item with the fee of its title.
- **How:** `trades_of_the_bot` and `_unrealized` in `formatters.py`; `self_reflection.py` counts bought items only, the confidence that moves `MIN_SPREAD_PCT` is unchanged; equity mark in `backtest/engine.py`. Tests: `tests/unit/test_profit_reports.py`, `test_run_matrix_collected.py`.
- **Why:** check of the profit calculation asked for by the owner, 2026-12-24. The profit of one sale and the sums were right before and stay the same.
- **Not done, because it changes the size of buys:** money on hold is counted before the fee; the Kelly statistics skip the history if a sale is found before the first buy after a start, keep reverted sales, and take the oldest buy price when two copies are held.

### 2026-12-24 — Backtest: the scheme "buy with a target, sell from the showcase" goes through the signal test (maker-signal)
- **Before:** `backtest/maker_run.py` used one flat fee, compared nothing with the market, accepted orders until the last day and had no command line. Its result could only be a description.
- **After:** `signal_run` takes the fee of the title from the list known at that moment, adds the market return and writes the form that `signal_metrics.py` reads. No orders in the last 24 days: deals closed by the end of the data would be the quick, better ones. The command line refuses collected data without the approved criteria document and its sha256, and prints no returns.
- **How:** `Rules.fee` in `maker_scheme.py` is a number or a function of title, price and time; the expected return an order needs is 6%, the `MIN_SPREAD_PCT` of the bot. 9 tests in `tests/backtest/test_maker_signal_run.py`, numbers computed by hand.
- **Why:** owner's decision, 2026-12-24: test this scheme as its own hypothesis. The bot still cannot place targets; no file of the bot in `src/` changes.
- **Not done:** not run on collected data (waits for the approved criteria). The fill of our order is a model: the place in the queue is unknown.

### 2026-12-24 — Core: `src/__main__.py` has tests and is split into steps (main-split)
- **Before:** `run_bot` (126 lines) held the start of the services, the restarts and the shutdown, `main` (85) the lock file and the start. Two tests of the signals ran them in another process, nothing tested the restarts, the order of the shutdown or the lock.
- **After:** `run_bot` (15) calls `_start_services`, `_restart_until_stopped` and `_stop_services`; `main` (18) calls `_exit_if_already_running`, `_write_lock` and `_remove_own_lock`. The behaviour is the same; only the log lines "Graceful shutdown" come once, not twice.
- **How:** 23 tests in `tests/unit/test_main_entry_point.py` were written against the old code and pass on the old and on the new code. Ten errors put into the new code on purpose were all caught.
- **Why:** step 1 of the refactoring plan, owner's request, 2026-12-24. This file keeps the bot running. Trading code is not touched.
- **Not done:** two oddities are kept and described by tests: the first pause after a crash is 10 s while the log says 5 s, and a startup error that `main` logs as critical ends with exit code 0.

### 2026-12-24 — Core, Telegram: a trading cycle that does not work is reported (panel-liveness)
- **Before:** an error of `run_cycle` was only in the log. `/status` said RUNNING and the plain reports went on. A server that was off or a panel that hung gave no signal. After a restart the panel said "Bot Online!" and not that trading had stopped.
- **After:** after 10 minutes without a successful cycle (error, no prices, a hung cycle) one Telegram message with the reason, and one when it works again. `/status` shows the time of the last successful cycle. The greeting says that trading was on before the restart and is off now; it is not switched on by itself. With `EXTERNAL_PING_URL` the panel calls an outside service every minute, which tells the owner when the calls stop.
- **How:** new `cycle_watch.py` and `external_ping.py`; `scheduler.py`, `core.py` (only notes why a cycle did no work), `state.py`, `lifecycle.py`, `control.py`, `formatters.py`. The last START/STOP is the key `trading_switched_on` in `scanning_state`.
- **Why:** owner's request, 2026-12-24. Thresholds, formulas and buying decisions do not change.
- **Not done:** not tried with real Telegram, a real server or a real outside service. The heartbeat file and `/healthz` still count a failed cycle as a cycle.

### 2026-12-23 — Core, Telegram: halted buys are visible (halt-visibility) (`636f8b10`)
- **Before:** the health page always showed equity $0 and no halts, `/readyz` answered 200 while every buy was refused. `/status` said RUNNING. The briefing at 00:00 UTC showed the zeros of the new day and "size halved" for a stop that blocks all buys; "vs yesterday" could compare with the day before.
- **After:** the page gets the real equity, drawdown, daily profit and halts after every cycle, `/readyz` is 503 during any halt. `/status` has the line «Покупки остановлены: причина». One Telegram message when a risk halt starts and one when it is over, not repeated after a restart. The briefing reports the finished day and its halts.
- **How:** the reason comes from `SnipingLoop.buy_halt` (`scheduler.py`): `RiskManager.buy_halt` plus the limits outside of it (1.5% drawdown in dry-run, low cash, daily spend, inventory caps). Used-up limits are shown but not sent to Telegram. New `tests/risk/test_buy_halt.py` and `tests/unit/test_halt_visibility.py`.
- **Why:** owner's request, 2026-12-23. Thresholds, formulas and buying decisions do not change. No backtest, by the owner's decision ("Proceed-halt-visibility без бэктеста").
- **Verification:** `2634 passed` + `1 passed`; ruff `All checks passed!`; no new type errors; three passes of `code-auditor`, the last one PASS.
- **Not done:** not tried with a running bot or real Telegram. After a restart right after midnight the finished day may not be reported. A message still waiting in the queue is lost when the process stops.

### 2026-12-23 — Core, API, Telegram, server: findings of the day's review (audit-fixes) (`150fdbbb`)
- **Before:** a buy simulated in dry-run could be linked to a real item of the owner. A sale of an item with an unknown buy price counted as profit. A page of the inventory with a cursor could be taken for the last one. After a buy the balance came from the cache. A 401/403 on public data stopped every request group. Items found outside the 40 `TRACKED_TITLES` had no price and were dropped, bought ones were neither listed nor watched by the stop-loss. The panel did not check `ENVIRONMENT`, and an empty value allowed live trading. Tracebacks in the text log printed local variables, a token or a key among them.
- **After:** all of these are fixed. Live trading needs exactly `ENVIRONMENT=production` in both entry points. Prices of held items are used for selling only, not to look for more copies. New files for a server: `docker-compose.vps.yml` (simulation only, price history recorded) and `docs/VPS.md`; `scripts/setup_server.sh` is rewritten.
- **Database:** new column `virtual_inventory.simulated`, state schema version 3, a copy is made before the migration.
- **Why:** review by subagents at the owner's request, 2026-12-23. Thresholds and formulas do not change, but the bot can now buy items outside the 40 titles. No backtest, by the owner's decision ("Proceed-audit-fixes без бэктеста").
- **Verification:** `2596 passed` + `1 passed`; ruff `All checks passed!`; no new type errors; shellcheck clean.
- **Not done:** Docker, a real server and the live DMarket API were not tried. Rows simulated before this version have no mark: live trading needs an empty database. Whether DMarket shows the money held for 7 days after a sale is unknown.

### 2026-12-23 — Telegram: errors of the panel start are in the log (panel-start-log) (`8dbced07`)
- **Before:** `python -m src.telegram.control_bot` imported the whole package, with the database, before it set up logging. An error there (a read-only `data/`) was only in the terminal, while the launcher script pointed to `logs/telegram_bot.log`, which did not exist.
- **After:** `scripts/start_telegram_bot.sh` runs the new `src/telegram/__main__.py`: logging first, then the panel. An import error is logged with its traceback, exit code 1.
- **Why:** owner's request, 2026-12-23.
- **Verification:** `2563 passed` + `1 passed`; the two new tests fail with the old start; ruff `All checks passed!`; shellcheck clean.
- **Not done:** Docker still starts `src.telegram.control_bot`; there the error is in `docker logs`.

### 2026-12-23 — Config: 82 settings removed from `.env.example`, `run_dry.sh` deleted (env-cleanup) (`49899c3a`)
- **Before:** 81 settings had no effect, and some looked like working limits: `AUTO_BUY_ENABLED=false` did not stop buying, `DAILY_LIMIT` limited nothing. `BOT_VERSION=1.0.0` replaced the real version in messages. `run_dry.sh` started `tests/sandbox/dry_run_8h.py`, deleted in `6a8991c9`.
- **After:** they are gone. A dry run is started with `DRY_RUN=true ./scripts/start.sh --bot-only`. `docs/QUICK_START.md` says what really limits buying.
- **Why:** owner's decision, 2026-12-23. The code of the bot does not change.
- **Verification:** `2561 passed` + `1 passed`.
- **Not done:** `OFI_ENABLED`, `PRICE_RANGE_MAX_TITLES` and `PRICE_RANGE_MAX_PAGES` are still in the file, but the bot does not use them. Seven price-range and scan settings differ from the defaults in `src/config.py`, to be decided after the backtest.

### 2026-12-23 — Core: a DMarket outage is a pause, failures are visible (core-hardening) (`4f5d6b92`)
- **Before:** three failed attempts (`RetryError`), an HTML page instead of JSON or a cut-off answer were an unknown error, and the bot stopped. If the balance after sales was not read, the cash counted as $0: a false drawdown. `/sell_item` could run together with `/sell` or `/liquidate`. Failures of resale, repricing, prices, equity and the saved risk state were logged at debug or not at all. Price-range bounds lost a cent (19.99 was sent as 1998).
- **After:** `classify` looks inside `RetryError` and `ExceptionGroup`; an outage is `TRANSIENT`, a bug still stops the bot. A cut-off answer is read again and counts for the breaker; a cut-off sale is not repeated. Without a balance the equity is not updated. `/sell_item` takes `SALE_LOCK`. The failures are warnings, an unsaved risk state is an error.
- **How:** `fatal_errors.py`, `retry_policy.py`, `core.py` (API client), `cycle_orchestrator.py`, `scanner.py`, `resale.py` (database calls in a thread), `risk_state_store.py`, `sell_item.py`; `.env.example` describes the risk and selling limits; ruff targets Python 3.13. New `tests/contract/test_dmarket_outage.py` and `tests/unit/test_failures_are_visible.py`.
- **Why:** audit with the MCP servers at the owner's request, 2026-12-23. Trading formulas and thresholds do not change; the price-range request can differ by one cent.
- **Verification:** `2561 passed` + `1 passed`; the new tests on the old code: `13 failed`; ruff `All checks passed!`; no new type errors. No backtest, by the owner's decision. Not run against the live DMarket API.
- **Not done:** `.env.example` still has settings that no code reads; `run_dry.sh` starts a file that was deleted.

### 2026-12-23 — Selling: only the bot's own purchases, `/liquidate` with two buttons (wip-fixes, part 2) (`7c2db159`)
- **Before:** an item the bot did not buy got the average price of earlier deals with that title and could be sold; `/sell` could take the owner's copy by title; `/liquidate` sent a second offer for items already on sale and sold `exclusive` items with the rest; a buy without an answer stayed `pending` forever.
- **After:** such an item has price 0 and is skipped by auto-listing, repricing, `/sell` and `/liquidate`; `/sell` lists only the asset of its own row; items on sale are repriced. `/liquidate` offers «Продать обычные» and, if there are any, «Продать всё, включая ⭐». A `pending` buy becomes `failed` after 24 hours, once the whole inventory was read.
- **How:** `position_guard.py`, `resale.py`, `resale_prod.py`, `resale_constants.py`, `resale_pipeline.py`, `inventory.py` (db), `control.py`; new `tests/unit/test_sell_path_ownership.py`; `README.md` and `docs/SECURITY.md`, which wrongly said that `/liquidate` leaves out `exclusive`.
- **Why:** ported from `wip/pre-patch-2026-12-22`; owner decisions of 2026-12-23 on personal and `exclusive` items. Trading formulas and thresholds do not change.
- **Verification:** `2548 passed` + `1 passed`; ruff `All checks passed!`; no new type errors. No backtest, by the owner's decision. Not run against live DMarket or Telegram: DMarket's answer to a repricing request is not confirmed.
- **Not done:** rows that already hold an averaged price cannot be told apart from purchases; a `pending` buy is not closed if the inventory is longer than the sync reads.

### 2026-12-23 — API client: three circuit breakers and four breaker fixes (wip-fixes, part 1) (`7a5ef0dd`)
- **Before:** one breaker for all endpoints. A probe that ended with 404 or was cancelled blocked every request until `half_open_timeout`; an unanswered request was not a failure; status 200 without JSON was a success; the wait after 429 held a request slot, and a request was signed before the wait for a slot.
- **After:** breakers `trade`, `account` and `market` (`breaker_group` in `backoff.py`): broken sales statistics do not stop selling, a rejected key (401/403) counts for all three. The four cases above are fixed.
- **How:** `backoff.py`, `core.py`, `response_handler.py`; new `tests/contract/test_client_breaker.py` and `test_client_breaker_groups.py`; `test_api_error_body.py` and `test_retry_wait_429.py` follow the new wait.
- **Why:** ported from `wip/pre-patch-2026-12-22` at the owner's request, 2026-12-23. Trading formulas and thresholds do not change.
- **Verification:** the committed state in a separate copy: `1 failed, 2526 passed`; the failure is `test_o_no_files_outside_temp_dir_and_data_readonly`, which has to run alone in the repository and passes there. Not run against the live DMarket API.
- **Not done:** the shared 20 RPS limit for aggregated-prices and customized-fees.

### 2026-12-23 — CI: blocking ruff, Docker build, secret and dependency scans (ci-hardening) (`d7e78960`)
- **Before:** `ci.yml` ran pytest on Python 3.13 and 3.14; ruff findings did not fail the run. The Docker image was not built, and nothing looked for secrets or vulnerable packages.
- **After:** ruff fails the run. New jobs: `docker build` (the image is not published), gitleaks on commits after `ce1e0236`, pip-audit on `backtest/requirements-bt.lock`. CVE-2026-137940 (Pillow `ImageMath`) is ignored: no fixed release, and the bot does not call it.
- **Why:** owner request, 2026-12-23. Trading code does not change.
- **Verification:** GitHub Actions run 51256494003, all 6 jobs passed: `2513 passed` on Python 3.13 and on 3.14; ruff `All checks passed!`; image built; gitleaks `1 commits scanned`, `no leaks found`; pip-audit `No known vulnerabilities found, 1 ignored`.
- **Not done:** `main` still has the old `python-tests.yml`, and pytest is not a required check there.

### 2026-12-22 — Dependencies without known vulnerabilities (deps-security)
- **Before:** 4 known vulnerabilities in `requirements.txt` (3 of them in orjson, which has no fixed release) and 155 in `backtest/requirements-bt.lock`, almost all in development packages that nothing imports.
- **After:** 1 in each file: Pillow 13.0.0, `ImageMath` (moderate, no fixed release). Pillow is needed by matplotlib; the bot does not call `ImageMath`.
- **How:** orjson is out of the code: msgspec encodes and decodes as before, the standard library is the fallback. 97 unused packages leave the lock and `requirements-dev.txt`; packaging, pyjwt, virtualenv, filelock, platformdirs, python-discovery and distlib are newer; all other versions stay. `test_bt_lock.py` now requires the lock and the requirement files to name the same packages. `make safety` runs pip-audit; `make docs` is removed (`docs/source` does not exist). Trading rules and thresholds do not change.

### 2026-12-22 — Telegram: START and STOP under STATUS log who pressed them (telegram-admin-id)
- **Before:** the log had the id of the bot itself: under a button `callback.message` is the bot's own message.
- **After:** the id of the person who pressed. `control.start_bot` and `control.stop_bot` take it from the caller; answers do not change.

### 2026-12-22 — Telegram: ➕ ЕЩЁ and a confirmation for SELL-TOP (telegram-buttons)
- **After:** the ➕ ЕЩЁ button opens Chart, P&L, Shadow, Help and Liquidate…; SELL-TOP, `/sell` and the old `menu:sell_top` button list items only after ✅. Tests: `test_telegram_more_buttons.py`.

### 2026-12-22 — `python -m src` stops on Ctrl+C and SIGTERM (graceful-stop)
- **Before:** both signals were only written to the log. The handler asked for `asyncio.current_task()`, which is None while the loop sleeps, so nothing was cancelled; `SnipingLoop.start()` also swallows a cancellation, and the scanner then began a new loop. The bot had to be killed, and `bot.lock` was already deleted, so a second bot could start next to it.
- **After:** the signal cancels the main task, the background tasks and the client are closed, the process ends with code 0, and `bot.lock` is deleted last. A repeated signal does not interrupt the shutdown.
- **How:** `__main__._stop_on_signals` (`loop.add_signal_handler`), a check after `bot.start()` in `autonomous_scanner.py`. `test_main_stop_signals.py` runs the real `main()` in a process and fails on the old code.
- **Not done:** a stop does not wait for the end of the cycle. In live mode a buy request interrupted on the way would have an unknown outcome, as with `/stop_bot`.

### 2026-12-22 — aiogram 3.29.0 → 3.29.1 (aiogram-3291)
- **Before:** `requirements.txt` pinned 3.29.0, which its authors withdrew from PyPI ("Severe slowdown on parsing nested RichBlock entities").
- **After:** 3.29.1, the next release; `requirements.in` excludes 3.29.0. `backtest/requirements-bt.lock` has the same version (`test_bt_lock.py` compares them). No other package changes.

### 2026-12-22 — Unused modules removed (dead-modules)
- **Before:** 39 files (4591 lines) that the bot never used: 24 could not be reached from `python -m src` or `python -m src.telegram.control_bot`, 15 were imported by package `__init__` files or by an uncalled method, but never called.
- **After:** removed, no replacement: `src/analytics/{price_analytics,backtester,historical_data}/`, `src/analysis/backtest/`, `src/models/`, `src/monitoring/`, `src/strategies/`, `src/api/{candle_builder,exceptions,health}.py`, `src/risk/incident_manager.py`, `src/utils/{database,query_profiler}.py`, `src/telegram/control_bot/error_handling.py`, `src/core/{application,app_initialization,app_lifecycle,app_notifications,app_recovery,app_signals}.py`, and `ResalePipeline._get_turnover_penalty`. The backtester in use is `backtest/`.
- **How:** Bogdan approved the list on 2026-12-22. Eight test files that tested only these modules are removed, single tests in five other files too. `docs/MODULE_MANIFEST.yaml` is rebuilt from the import graph (20 of its entries named files that did not exist). Trading rules and thresholds do not change.

### 2026-12-22 — Telegram: charts and database reads do not hold up the trading cycle (telegram-offloop)
- **Before:** `/chart` and `/pnl` loaded matplotlib and drew on the event loop of the trading cycle; `/inventory`, `/profits`, `/portfolio`, `/daily`, `/prices` and their buttons read the database there. The cycle stood still meanwhile.
- **After:** both run in threads, two charts one after the other. The answers are the same.
- **How:** `views._draw`, `resilience.read_db` (over the existing `price_db.run_in_thread`); the database modules are not changed. +15 tests in `test_telegram_control_reliability.py`.

### 2026-12-22 — Telegram: works when Telegram does not (telegram-reliability)
- **Before:** `/panic` sent a message first, so with Telegram unreachable the bot was not stopped and the offers were not cancelled; the STOP button failed the same way on a late press. Two `/liquidate` dialogs, or `/sell` pressed twice, sold in parallel. An alert was lost on a network error, a 5xx, or while the circuit breaker was open, and five 429 answers opened the breaker. The control bot exited when it started without network, lost an answer refused with 429, and answered in groups. `/shadow` showed zeros as if they were results.
- **After:** PANIC and STOP act whatever Telegram answers; one sale at a time (`SALE_LOCK`), and a sell press that Telegram calls too old is not executed; alerts wait in the queue and are sent again; the start waits for the network; 429 is waited for (up to 30 s); private chat only; unknown commands, outdated buttons and too long item names get an answer; `/shadow` says that it has no data and left the menu. The daily report no longer takes an unknown balance for the minimum. Trading rules, thresholds and DRY_RUN do not change.
- **How:** `src/telegram/notifier.py`, `src/telegram_reporter.py`, `src/telegram/control_bot/` (`resilience.py`: `tell`, `ack`, `press_is_fresh`, `show_result`, `SALE_LOCK`; `bot.py`: `RetryAfterMiddleware`, `_drop_old_updates`; `/sell` and SELL-TOP share `views.sell_top`). Tests: `test_telegram_control_reliability.py`, `test_telegram_notifier_reliability.py`; two old tests adjusted.
- **Not done:** `/shadow` is not connected to the trading loop; `error_handling.py` is not used by the bot.

### 2026-12-22 — Backtest: the signal without a capital limit, return against the market (bt-signal)
- **Before:** the only test was the wallet ($43 or $1000), its result the mean dollar profit with one flat fee. `run_matrix` did not pass the collected sales and fees, and its window ended on 2026-11-19, so the collection of 2026-12-19 gave no ticks.
- **After:** cell `M1_SIGNAL` lets every signal be bought; `backtest/signal_metrics.py` gives the excess over the market (M1) and the net return (M2) by title with a verdict; `--dataset data-v2` has its own window, warm-up and collected files; `backtest/price_dispersion.py` estimates sigma and rho from prices. Without the new options every run is as before.
- **How:** `engine.NO_CAPITAL_CONFIG`, `matrix_config.DATASETS`, `collected_data.load_collected_dir(visibility=)`; +55 tests in `tests/backtest/` (`test_no_capital_limit`, `test_signal_metrics`, `test_run_matrix_collected`, `test_price_dispersion`).
- **Why:** at $43 the wallet stops most trades, so it cannot tell a good signal from a bad one.
- **Not done:** no run on collected data; `.github/workflows/backtest-matrix.yml` still points to the first dataset.

### 2026-12-22 — Alerts about a wrong buy time and an unknown liquidation outcome (unknown-outcomes)
- **Before:** the stop-loss skipped an item with an unreadable buy time silently; a lost answer during emergency liquidation was reported as "Complete, $0".
- **After:** both are reported in Telegram. What is sold and when does not change.
- **How:** `src/core/target_sniping/position_guard.py`, `src/telegram/control_bot/commands/control.py`; +13 tests (`tests/unit/test_unknown_outcomes_are_reported.py`). Also: a junk entry in `customized-fees` no longer drops the whole list (`src/utils/fee_schedule.py`), `Retry-After: inf` is ignored (`backoff.py`).

### 2026-12-22 — TWAP and `check_price_drop` removed (dead-signals)
- **Before:** `src/strategies/twap.py` split a purchase of 5+ equal items into parts; `PumpDetector.check_price_drop` flagged a title when its lowest ask fell by 10% in an hour and advised to cancel buy orders. Nothing in the trading cycle called either of them.
- **After:** both are deleted together with their tests and the unused `is_dump_flagged`. Trading does not change.
- **How:** removed `src/strategies/twap.py`, `tests/unit/test_strategies_twap.py`, the drop part of `src/risk/pump_detector.py`, the import in `execution.py`; `tests/risk/test_pump_detector_dump.py` became `test_pump_detector_cleanup.py` (the 3 blacklist cleanup tests). Docs updated.
- **Why TWAP:** an offer on DMarket is one item and `offers-buy` has no quantity (it takes a list of `offerId`), so a purchase of several items is one request the bot already sends. TWAP bought the same offer again and again: of 10 items it bought 1 and reported 2. The limit is 3 equal items anyway (`MAX_SAME_ITEM_HOLDINGS`).
- **Why `check_price_drop`:** the bot places no buy orders to cancel, and a lower ask is mostly one cheap offer, not a falling market. In the collector data without P2P (branch `data-v2`, 19-22 December, 300 titles) 16 of 19 such events had the same best bid as an hour before. Falling prices are covered by `is_crashing`, held items by the stop-loss.
- **Verification:** the full suite passes.

### 2026-12-22 — Numbers of the cycle report and the price history switch (cycle-numbers)
- **Before:** `[BALANCE] Spent/Earned` counted every candidate, also the ones that were not bought; the liquidity cost line `[LVaR AUDIT]` was never printed because nothing set the prices it read; `.env.example` did not name `PRICE_HISTORY_RECORDING_ENABLED`, so nobody could know that PumpDetector, `is_crashing`, wash trading and volatility checks have no data by default.
- **After:** `Spent` is the money of the buys that went through; the audit line is printed with the bid and the ask of the item; both variables of the recording are described in `.env.example` with the old default (off).
- **How:** `_execute_instant_buys` returns the money spent; `pre_trade_check(best_bid=, best_ask=)`; `.env.example`; +3 tests (`tests/unit/test_cycle_report_numbers.py`), 1 test of the old sum corrected.
- **Why:** logs for later analysis. No buy or sell decision changes.
- **Verification:** the 3 tests and the corrected one fail on the old code and pass on the new one.

### 2026-12-22 — Telegram alerts and reports arrive once and whole (tg-alerts)
- **Before:** a report that waited in the queue counted as not sent and was queued again every 3 cycles; an alert with `<`, `>` or `&` (error text, stack, risk event) or cut in the middle of a tag was refused by Telegram and lost; the incident alert called the notifier with wrong arguments. One 429 of DMarket was counted in every cycle until its counter decayed. The weekly report showed negative numbers after a restart. The launcher required the old name `TELEGRAM_ADMIN_ID`, named a log file nobody wrote, and `kill <pid from the file>` did not stop the bot.
- **After:** a queued report is sent once; user text is escaped, long messages are cut with their tags closed, and a message whose markup is refused is sent again as plain text; counters and the weekly comparison are correct; the launcher accepts `TELEGRAM_ADMIN_IDS`, the log file is written, the PID file holds the PID of the bot.
- **How:** `src/telegram/notifier.py` (`accept`), `src/telegram_reporter.py`, `src/utils/telegram_html.py` (new), `src/risk/{error_reporter,pump_detector,incident_manager}.py`, `src/core/daily_briefing.py`, `src/core/target_sniping/scheduler.py`, `scripts/start_telegram_bot.sh`, `.env.example` (`TELEGRAM_ADMIN_IDS`); +80 tests (`tests/unit/test_telegram_alerts.py`, 70 of them are cut lengths).
- **Why:** https://core.telegram.org/bots/api/formatting.md (HTML style). Trading is not affected.
- **Verification:** 8 of the new tests fail on the old code, all pass on the new one. Not checked: a live chat.

### 2026-12-22 — Telegram control bot: every command and button works (tg-control)
- **Before:** `/status`, `/cancel` and the TEST button always answered "Internal error"; `/sell_item` and `/liquidate` did so while the bot was stopped. The second press of Refresh and the ANALYZE button failed. `/portfolio` and `/daily` counted the cash as $0, `/analyze` showed zeros, `/test` looked for the item among 100 random offers. PANIC pressed within 0.5 s after another command was dropped silently. A crashed sniping loop was shown as RUNNING and broke `/stop_bot`. Commands sent while the bot was offline ran after the start (up to 24 h later).
- **After:** all of this works; STATUS shows CRASHED and the admin gets an alert; STOP and PANIC are never throttled; old updates are dropped at the start; `/liquidate`, `/chart`, `/pnl`, `/shadow`, `/cancel` are in the menu; the shutdown message is sent once and a polling crash gives a non-zero exit code. In DRY_RUN the balance, status, portfolio and daily briefing count the simulated trades (as the cycle does since dry-cash).
- **How:** `src/telegram/control_bot/*`, `src/core/cash.py` (new, shared with `cycle_orchestrator.py`); +37 tests (`tests/unit/test_telegram_handlers.py`) that send updates through the real aiogram dispatcher to a double that refuses what Telegram refuses (`tests/unit/telegram_harness.py`).
- **Why:** aiogram passes the dialog context by the name `state`, the handlers asked for `state_fsm`. The bot uses legacy Markdown, where only `_ * [` and the backtick are escaped and an unclosed `_` refuses the message: https://core.telegram.org/bots/api/formatting.md
- **Verification:** 24 of the new tests fail on the old code, all pass on the new one. Not checked: a live chat.

### 2026-12-22 — Logged and reported metrics (metrics)
- **Before:** the first scan of a title after every start logged its whole OBI as `ofi`; `hold_days` mixed UTC with local time (+2..3 h in Kyiv); Sortino was NaN with one losing trade and huge with equal losses; the HMM audit line always printed `n_states=?`.
- **After:** the first `ofi` is 0 (as in `demand_strategy.py`); `hold_days` is counted in UTC; Sortino uses the target downside deviation over all trades; the audit line prints the number of states.
- **How:** `src/core/target_sniping/{cycle_orchestrator,microstructure_pipeline}.py`, `src/db/profit_tracker.py`, `src/analytics/self_reflection.py`; +5 tests (`tests/unit/test_reported_metrics.py`).
- **Why:** logs for later analysis and Telegram reports; none of these values is used in a buy or sell decision. Old rows of `decision_logs` keep the wrong first `ofi`. Sortino: https://rpc.cfainstitute.org/-/media/documents/code/gips/the-sortino-ratio.pdf
- **Verification:** the 5 tests fail on the old code and pass on the new one.

### 2026-12-22 — A reverted sale leaves the Kelly statistics (revert-stats)
- **Before:** a reverted sale took back the profit and the trade history row, but stayed a win in `RiskManager` (win rate, average win): the gap noted on 2026-12-17.
- **After:** `undo_sale_statistics` removes it from the wins or losses and from the averages. The daily PnL works as before; a reverted loss still does not widen the daily limit.
- **How:** `src/risk/risk_manager.py`, `src/core/target_sniping/resale_prod.py`; +4 tests (`tests/risk/test_revert_statistics.py`).
- **Why:** the position size was calculated from sales that did not happen.
- **Verification:** 3 of the 4 tests fail on the old code, all pass on the new one.

### 2026-12-22 — An unreadable risk state really blocks buys (risk-safe-mode)
- **Before:** when `risk_manager_state` could not be read, the bot logged "SAFE MODE", but the first `pre_trade_check` reset both flags and allowed the buy with an unknown drawdown peak and daily loss; at the end of the cycle zeros were saved over the state.
- **After:** buys stay blocked until the state is read. It is read again once per cycle and is never overwritten in the meantime.
- **How:** `src/risk/{risk_state_store,risk_manager}.py`; +3 tests (`tests/unit/test_unreadable_risk_state.py`).
- **Why:** the documented safe mode (P1-22) did nothing.
- **Verification:** 2 of the 3 tests fail on the old code, all pass on the new one.

### 2026-12-22 — DRY_RUN: simulated trades move the cash of the cycle (dry-cash)
- **Before:** in DRY_RUN the balance is the real one and never moves, but open items were added to it: a simulated $4 buy raised the equity from 43 to 47 and its profitable sale dropped it back to 43. The drop read as an 8.5% drawdown and the 5% soft halt blocked every later buy; the peak is saved, so a restart did not help.
- **After:** `CycleOrchestrator._cycle_balance` adds the simulated buys and sales to the real balance (`get_simulated_cash_delta`), so the equity changes only by the realized profit. PROD and the backtest (its client moves its own cash) are unchanged; limits and thresholds are unchanged.
- **How:** `src/core/target_sniping/cycle_orchestrator.py`, `src/db/price_history/inventory.py`, `src/api/dmarket_api_client/account.py`; +5 tests (`tests/core/test_dry_run_cash.py`).
- **Why:** a DRY_RUN test would stop buying after its first simulated sale. Open items of old DRY runs in `virtual_inventory` now take simulated cash: check the table before a new run.
- **Verification:** reproduced on the old code (43 → 47 → 43, `Soft-halt active (drawdown 8.5%)`), the tests pass on the new one. Not checked: a live DRY_RUN.

### 2026-12-19 — Collector records sales and fees; maker-scheme backtest; README matches the code (collector-13) (`ac2c0cf9`, `e579b3ab`, `3c490f9c`)
- **Before:** collector 1.3 stored only order-book snapshots, so neither the fills nor the fee of a past day could be replayed; the scheme "buy with a target, sell from the showcase" had no backtest; README promised a 1-3 day hold, a 5% fee and a win rate above 55%.
- **After:** every collector run also writes `sales_<TAG>.csv` (last 24 h of `last-sales`) and `fees_<TAG>.json` in a background task that cannot disturb the snapshots; `backtest/maker_scheme.py` fills orders from real trades, careful and optimistic; README describes the real fee, lock and stop-loss rules and the test results. Trading thresholds and formulas are unchanged.
- **How:** `src/collector/{obi_collector.py,export_data.sh}`, `backtest/maker_scheme.py`, `README.md`; +6 collector tests, +9 scheme tests.
- **Why:** owner decisions 2026-12-19 («схема: купить заявкой, продать с витрины», «Подкоректируй значит Readme.md»). On 300 titles and 62,345 trades with a 10% fee the README buying rule lost 22-27% per deal (16-21% without any filter), and the target scheme is not proven. Report: `claude-workspace/reports/2026-12-19-maker-scheme-backtest.md`.
- **Verification:** `2287 passed, 1 warning in 49.38s` and the isolation test alone `1 passed`; ruff `All checks passed!`; a full collector run on a fake API exited with 0. Not run: the new requests on the live API, the workflow on GitHub (`main` still uses `collect-v1`).

### 2026-12-19 — Self-reflection no longer accumulates its MIN_SPREAD_PCT adjustment (spread-runaway) (`69f495d1`) — NOT for deploy before a full backtest
- **Before:** `scheduler.py` added the cached adjustment to the already adjusted `Config.MIN_SPREAD_PCT` every cycle: thirty cycles after the first analysis of ten trades 1.5% became 63.5% (slightly losing) or -29.5% (winning). `get_min_profit_margin` (`core.py`) added the same adjustment once more.
- **After:** `SelfReflectionEngine.apply_spread_adjustment` sets the configured value plus the adjustment (-1..+2), at least 0; a value reloaded from `.env` becomes the new base; `get_min_profit_margin` does not add it again. The size of the adjustment (Sharpe × √252, minimum 10 rows) is unchanged.
- **How:** `src/analytics/self_reflection.py`, `src/core/target_sniping/{scheduler,core}.py`; +6 tests (`tests/unit/test_self_reflection_spread.py`).
- **Why:** owner decision 2026-12-19 («исправь разгон MIN_SPREAD_PCT, остальное отложи до сборщика 1.3»). Report: `claude-workspace/reports/2026-12-19-formulas-arxiv.md`.
- **Verification:** `2272 passed, 1 warning in 47.48s` and the isolation test alone `1 passed`; ruff `All checks passed!`; basedpyright on the changed files 0 errors. The backtest does not model self-reflection, so only the tests cover this change. Not checked: the live bot.

### 2026-12-19 — Backtest speed-up: batched decision log, no DB threads, HMM in Rust (backtest-speed) (`56d060ef`)
- **Before:** every `decision_logs` row was its own SQLite commit, every `price_db` call went through a thread pool, and M1-ALL trained the HMM in Python (448 s on a short synthetic run).
- **After:** one commit per tick (`decision_log_buffer.py`), DB calls run inline (`inline_db`), HMM calibration runs in Rust for M1-ALL/M1-ALLC (`hmm_native.py`, `hmm_rs/hmm.rs`) after a bit-exact comparison with Python; without the library Python is used with a warning. The same M1-ALL run takes 23 s. `validate_volatility` builds its labels only for a series with NaN/Inf. The bot does not use Rust. Docs: `docs/ARCHITECTURE.md`, `docs/MODULE_MANIFEST.yaml`.
- **How:** `backtest/`, `src/risk/price_validator.py`, `.github/workflows/backtest-matrix.yml`; +10 tests in three new files.
- **Why:** owner decisions 2026-12-18 and 2026-12-19 («начать с шагов 1 и 2», «начни шаг 3»). Reports: `claude-workspace/reports/2026-12-18-backtest-speed-audit.md`, `2026-12-19-hmm-rust.md`.
- **Verification:** M1 and M1-ALL result JSON identical to the old code on synthetic data; full suite on a clean export of this commit: `1 failed, 2284 passed`, the failure is the isolation test, which needs a git repository and also fails on the export of `aac8e2d3`. Not run: the new step on GitHub; a full M1-ALL still does not fit the 6 h limit (about 13 h estimated).

### 2026-12-17 — Reverted sales, unanswered buys, offer search, stop-loss against the ask (accounting-stoploss) — NOT for deploy before a full backtest
- **Before:** a sale reverted after `trade_protected` kept its profit; a buy without an answer left an item with price 0 that was never sold; a `phantom` item that came back was ignored; offers were read without price order and the pre-buy check looked at 5 of them; the stop-loss compared the buy price with the best bid, so the ordinary bid/ask gap fired it and the item was dumped at the bid.
- **After:** sold rows are watched for 14 days and a revert removes the profit and alerts the owner; an unanswered buy is stored as `pending` with its price and spend; returned items go back to `idle`; title searches ask for the cheapest first, match the exact title and skip locked or restricted offers; the stop-loss fires on a 5% drop of the ask (same threshold) and offers the item one cent under the ask, never below a 15% loss after the fee (`STOP_LOSS_MAX_LOSS_PCT`); repricing lowers such an offer only to that limit while the market is down. Ordinary offers keep the +1% floor.
- **How:** `execution.py`, `execution_prepare.py`, `item_utils.py`, `scanner.py`, `resale_prod.py`, `resale.py`, `resale_constants.py`, `position_guard.py`, `db/price_history/inventory.py`, `db/profit_tracker.py`; +33 tests (new `test_lost_answers_and_reverts.py`, `test_offer_search.py`; `test_sell_path_accounting.py` extended). `src/config.py` unchanged.
- **Why:** owner decisions 2026-12-17 («да, начинай первый этап», «Сначала делаем это» on the 15% loss limit). On 45 days of snapshots (300 titles, P2P asks included) the old stop fired for 89% of the items bought at the ask, and 85% were sold with a loss above 15%. Reports: `claude-workspace/reports/2026-12-17-accounting-search-fixes.md`, `2026-12-17-scheme-check-stoploss.md`.
- **Verification:** `2275 passed, 1 warning in 149.77s`; ruff `All checks passed!`; basedpyright `src`: 90 errors, same as before. New tests on the old code: 17 and 6 failures. Not run: full backtest, code-auditor, live DMarket (price order of offers is unconfirmed), real Telegram. Known gap: a reverted sale still counts as a win in the risk statistics.

### 2026-12-17 — Real DMarket fees, price and accounting fixes, file split (fees-and-fixes) — NOT for deploy before a full backtest
- **Before:** every decision used a flat 5% sell fee; the rarity premium was counted twice and profit was measured against the seller's price; listing, repricing and `/sell` could go below cost after the fee; a batch of buys could pass the daily limit; an item DMarket refused to list once was never listed again (`list_error` was never cleared); `phantom` rows counted as capital; with a 7-day lock the capital-velocity gate stopped buying after the first purchase; state DB reads could race; Telegram kept one info message per minute and lost the rest, ignored `retry_after`, and the daily briefing died on the last day of a month.
- **After:** the fee comes from `customized-fees` per title, price and sale date, 10% for unknown titles (`src/utils/fee_utils.py`); stop-loss still fires at a 5% price drop; floors hold after the fee; `TRADE_LOCK_HOURS` 0 → 168, `CAPITAL_VELOCITY_ENABLED` True → False; a refused listing is retried after 1 h; `phantom`/`failed` are not capital; every state/history DB method holds `_db_lock`; Telegram messages are queued and joined, 429 waits `retry_after`. Files over 500 lines are split into new modules (`buy_decision`, `value_layers`, `execution_prepare`, `execution_response`, `resale_results`, `cycle_context`, `response_handler`, `retry_policy`, `json_codec`, `price_history/schema`, `risk_state_store`, and others).
- **How:** `src/`, `backtest/`, `tests/`, `docs/`. Removed on the owner's list: `src/_archived`, `src/integration`, three unused `src/risk` modules, `tests/integration` and tests that did not call bot code. New: contract tests against the saved spec (`tests/contract/`), accounting, fee, queue and race tests.
- **Why:** owner decisions 2026-12-16 («да, исправь двойной учёт редкости и выполняй остальные пункты», «да, удали все файлы из списка и убери ссылки», «подключи реальные комиссии, для неизвестных считай 10%») and 2026-12-17 («поставь 168 часов», «отключи проверку оборота»). Reports: `claude-workspace/reports/2026-12-16-*.md`, `2026-12-17-finish-long-prompt.md`.
- **Verification:** `2242 passed, 1 warning in 138.36s`; ruff `All checks passed!`; live read of `customized-fees` 2026-12-17: default 0.1, first 100 reduced entries 0.02. Not run: full backtest, code-auditor, real Telegram. The fee and lock changes make backtest results before/after not comparable.

### 2026-12-14 — Kelly: no edge, no position (`b9713b70`) — NOT for deploy before a backtest
- **Before:** in `_calculate_position_sizing` (`filter.py`) a Kelly fraction <= 0 still got the `KELLY_FLOOR_PCT` stake (3% of balance), and the win/loss ratio was clamped with `max(1.0, wlr)`, which overstated the edge.
- **After:** Kelly <= 0 → 0% risk → the buy is rejected; the floor applies only to a positive Kelly, in both the Bayesian and the fallback path; no `max(1.0, wlr)` clamp; the fallback guards `wlr <= 0`. With no trade history (Beta(2,2), default wlr 1.5) Kelly ≈ 0.17 > 0, so buying starts as before; the change bites after a losing streak.
- **How:** `src/core/target_sniping/filter.py` (2 hunks), new `tests/unit/test_kelly_no_edge.py` (5 tests).
- **Why:** `research/dmarket-backtest-plan-2026-12-14.md` (Q3–Q4); owner decision 2026-12-14 «По Kelly A» — a separate commit so it can be reverted alone.
- **Verification:** full pytest on the tree after both commits: `1995 passed`; Kelly tests on the `9bd7f8df` tree: `4 failed, 1 passed` (the passing one is «positive edge still buys»). Trading formula: a backtest on collector 1.3 data is required before deploy (current data `ed8c5f6d` gives 0 buys, so it cannot measure this).

### 2026-12-14 — Dead algorithm code removed; composite score, adverse flag and sales-cache window fixed (`9bd7f8df`)
- **Before:** 4 `algo_pack` modules (`sell_optimizer`, `thompson_sampling`, `info_theory`, `sliding_window`) and 22 functions had no production callers; the pipeline ran an OFI block on `_prev_agg_prices` that was never written, a Slippage-at-Risk gate and multi-level OBI without bid depth; `composite_buy_score` scored missing signals as bad and passed `adverse_pass=True` without a check; the last-sales cache fallback had no time window and no order.
- **After:** the modules and functions are deleted (`ofi` in `obi.py` kept, documented as ΔOBI); composite averages only the signals that have data; `MicrostructureResult.adverse_pass` is `None` when the adverse check did not run (`checked`); `_cached_sales_in_window` keeps 30 days, oldest first (F3/F5); `resale.py` always reprices by `REPRICE_DROP_PCT`.
- **How:** 36 files (+281/−2406): `src/analysis/{algo_pack,microstructure}`, `src/analysis/orderbook.py`, `src/core/target_sniping/{core,cycle_orchestrator,filter,microstructure_pipeline,resale,validations}.py`, `backtest/{engine,run_one}.py`, `docs/ARCHITECTURE.md`, tests (42 tests of deleted code removed; new `tests/unit/test_research_plan_fixes.py`, 10 tests).
- **Why:** `research/dmarket-backtest-plan-2026-12-14.md`; owner decision 2026-12-14 «удаляй список без ofi и затем исправь все то что ты предложил обновив тесты». Config flags left without consumers (`OFI_ENABLED`, `MULTI_LEVEL_OBI_ENABLED`, `SLIPPAGE_GATE_ENABLED`, `SMART_REPRICE_ENABLED`) stay in `src/config.py` (owner-only). The SaR gate removal makes M1-ALL results before/after not comparable.
- **Verification:** tree of this commit alone (worktree from `b3d48366`): ruff `All checks passed!`, `1990 passed, 2 warnings in 136.88s`; code-auditor: FAIL on Kelly (split into `b9713b70`), adverse `checked` without data — fixed with a test. Known defect: the commit message has no blank line after the subject, so `git log --oneline` shows the whole first paragraph as the subject (not amended: history is not rewritten).

### 2026-12-13 — Algorithm audit stages 1–2 and stage-2 backtest on GitHub (`4339bc47` tag `bt-s2-before`, `fe823436` tag `bt-s2-after`)
- **Before:** price histories reached several call sites newest-first (`position_guard.py`, `filter.py` ×2); the trade window used insert time and kept no trade side; CVD/VPIN guessed the side; `find_gap_price` mixed cents and USD. Disabled algorithms were wrong: Hawkes compared a burst to the wrong base («frenzy 51x» on normal data), Kyle λ / Amihud / Parkinson / HMM / Hurst used incorrect formulas, the demand OBI z-score included the current value. Minor: gate errors logged at debug, `pctb or 0.5` turned 0.0 into 0.5, Roll spread compared to the full spread, `trend_strength` was not ≈0.5 on a random walk, Beta CDF lost monotonicity in the upper tail, Bollinger used ddof=1, the regime detector in ranking got per-item changes, POC was not used in the list price.
- **After (commit `bt-s2-before`, also contains the bt-v4/P2P entry below):** stage 1 E1–E4 (chronological order, trade window by trade time with side, side kept from `get_last_sales`, `find_gap_price` via `cents_to_usd`); stage 2 Hawkes `hawkes_burst_ratio`, Kyle λ on returns, Amihud per day, Parkinson per day, HMM scaled forward-backward + Baum–Welch, Hurst Anis–Lloyd, OBI z-score on prior values; S1 warnings, S2 pctb None-only, S3 Roll half-spread, S4 LIS/(LIS+LDS), S5 Beta CDF via symmetry. **(commit `bt-s2-after`):** S8 Bollinger ddof=0; S9 one market-wide regime update per `rank_candidates_by_spread` (median best-ask change, ≥5 items, pstdev of last 20) + `reset_regime_state()` and an autouse test fixture; S10 POC blend in `calculate_list_price` (prod path only), never below `target_sell` after the 3% discount. Backtest: `run_matrix` tags `bt-s2-before`/`bt-s2-after` and the extra single cell `M1-ALL_1000` (not part of the 8-cell matrix); workflow runs `M1_1000` + `M1-ALL_1000` on those tags, results encrypted to the owner's key as before.
- **How:** plan `claude-workspace/plans/2026-12-13-algo-audit.md`; findings `reports/2026-12-13-algo-audit-findings.md`.
- **Why:** owner decisions 2026-12-13 «Этап 1, потом этап 2», «исправь ddof, детектор режима и POC, потом бэктест», «перенеси полностью весь прогон на github». Stages 1 and 2 are committed together: stage 1 alone switches the old Hawkes gate into blocking every buy (audit F1).
- **Verification:** working tree (`bt-s2-after`): `2022 passed, 2 warnings in 132.01s`; tree of `bt-s2-before` exported from the index: `1 failed, 2003 passed` — the failure is `test_o_no_files_outside_temp_dir_and_data_readonly`, which needs a git repository (`fatal: не найден git репозиторий`) and the export was not one. ruff `All checks passed!`. Audits: stage 1 FAIL → fixed; S1–S5 FAIL (Beta recursion) → fixed; S8–S10 FAIL (POC floor, rounding) → fixed; S9 changes the default-path threshold multiplier ~0.8 → 1.2 (ordering only) — measured by this backtest. Not verified: S8 and S10 have no effect in the backtest (no trade tape; list price is prod-only). Open: VPIN calibration with the real side (F2), KYLE/AMIHUD thresholds changed meaning.

### 2026-12-13 — Backtest bt-v4 (O3b gate) and DMarket-only offers (`4339bc47`)
- **Before:** in the backtest the fake client listed a buyable offer on inverted ticks (ask < bid), which in pre-1.3 snapshots is a P2P ask the live bot never buys; the matrix manifest recorded the `BUY_INVERTED` constant, not what the run did. `GET /marketplace-api/v2/offers` relied on the server default for `offerType`. `get_targets_by_title` existed but was never called (since `4234f76a`); `docs/ARCHITECTURE.md` listed targets-by-title as ACTIVE.
- **After:** `FakeDMarketClient(buy_inverted=False)` lists no offer on inverted ticks (O3b); `run_one --no-buy-inverted`; `run_matrix`: `BUY_INVERTED = False`, `REQUIRED_TAG = "bt-v4"`, `buy_inverted` in the manifest identity keys; `execute_cell` and `aggregate_cells` fail if the run JSON's `buy_inverted` differs. Workflow on tags `bt-v4-synth`, `bt-v4-probe`, `bt-v4`. Bot sends `offerType=dmarket` explicitly; `get_targets_by_title` removed. ARCHITECTURE: O3b, dataset `ed8c5f6d` limitation, run_matrix refs renumbered, targets-by-title removed, customized-fees refs fixed.
- **How:** 12 files: `.github/workflows/backtest-matrix.yml`, `README.md`, `backtest/{engine,fake_client,run_matrix,run_one,synth_repo}.py`, `docs/ARCHITECTURE.md`, `src/api/dmarket_api_client/market.py`, tests `tests/backtest/test_backtest_v2.py`, `tests/backtest/test_run_matrix.py`, `tests/unit/test_aggregated_prices_dmarket_only.py`. A first variant O3c (ask 0 on inverted ticks in aggregated-prices) was dropped before the commit: the live response with `includeP2p=false` (`logs/api/20261211-132022_aggregated-prices.json`) shows DMarket offers above the bid on those titles (cents 282/182, 298/238, 143/91).
- **Why:** plans `2026-12-11-p2p-free-backtest`, `2026-12-13-p2p-removal`; owner decisions 2026-12-13 «Фильтр сейчас + новые данные», «Да, явно» (offerType), «Откатить O3c», «Удаляй get_targets_by_title». Spec `docs.dmarket.com/v1/swagger.html` v2.0.0 (checked 2026-12-13): `offerType` enum `dmarket|p2p|all`; «Send false for DMarket offers only» (aggregated-prices).
- **Verification:** `1933 passed, 2 warnings in 132.86s` (full pytest); ruff `All checks passed!`; basedpyright `market.py`, `fake_client.py`: `0 errors, 2 warnings`; code-auditor bt-v4: FAIL → fixed (manifest/run JSON gates, docs refs); code-auditor P2P: FAIL (O3c) → O3c dropped. Not verified: whether last-sales includes P2P sales (spec and blog silent). Limitation: dataset `ed8c5f6d` ask includes P2P and is understated on every tick (live sample: 86→120, 52→89 cents); bt-v4 results are preliminary until data from collector 1.3. Not fixed: synthetic matrix cells never buy (all ticks in warmup), so `bt-v4-synth` does not exercise O3b.

### 2026-12-11 — Deps: split requirements into runtime and dev, upgrade vulnerable runtime packages (`cc241660`)
- **Before:** `requirements.txt` was a 184-package freeze of the whole dev environment and went into the Docker image (`Dockerfile:38`); pip-audit on it: `Found 279 known vulnerabilities in 20 packages`, 33 unique in runtime packages. `ci.yml` installed only `requirements.txt`.
- **After:** `requirements.txt` holds the runtime set only — 46 packages (src/ imports by AST plus their transitive deps); `requirements-dev.txt` = `-r requirements.txt` + the old dev lines + 138 packages moved out of `requirements.txt`; `ci.yml` installs `requirements-dev.txt` and caches by both files. Upgraded: aiohttp 3.14.4, multidict 6.9.1, yarl 1.25.1, certifi 2026.10.18, urllib3 2.8.0, anyio 4.14.2, cryptography 50.0.0, pydantic-settings 2.14.2, pillow 13.0.0 (major; needed by matplotlib for `/chart`). `backtest/requirements-bt.lock` regenerated (210 pins), so backtest runs after this commit use a different environment than bt-v3.
- **How:** 4 files changed: `requirements.txt`, `requirements-dev.txt`, `backtest/requirements-bt.lock`, `.github/workflows/ci.yml`. No code or tests changed.
- **Why:** Dependabot triage (`claude-workspace/reports/2026-12-11-dependabot-triage.md`); owner decision 2026-12-11 «оба пункта».
- **Verification:** `1925 passed, 2 warnings` (full pytest after the split, same as before the upgrade); `tests/backtest/test_bt_lock.py` + `tests/unit/test_signing_parens.py`: `15 passed`; clean venv from the new `requirements.txt` imports all 172 non-test `src` modules without `ModuleNotFoundError`; live read-only `balance` request signed with the new aiohttp/yarl: `status=ok`. pip-audit on `requirements.txt`: `Found 3 known vulnerabilities in 1 package` (orjson 3.11.9, no fix released). Not done: dev tools still carry 146 known vulnerabilities (not in the image); Docker image not rebuilt; Dependabot counts `main` only.

### 2026-12-11 — Docs: remove 4 stale docs, rewrite QUICK_START, deployment, SECURITY, TROUBLESHOOTING (`c6cc9a1c`)
- **Before:** `API_COMPLETE_REFERENCE.md` described a bot REST API that does not exist (`/auth/login`, `/arbitrage/scan`, `/targets`: 0 matches in `src`); `TELEGRAM_BOT_API.md` was a 48 KB copy of Telegram Bot API 9.2; `API_ANALYSIS.md`/`ANALYSIS_TYPES.md` were generic methodology (external oracles removed in `2b8dcc0`). QUICK_START, deployment, SECURITY, TROUBLESHOOTING described v14.9: removed `multi_source_oracle`/`rust_core`, 6 non-existent settings (`STOP_LOSS_PERCENT`, `MAX_CONCURRENT_TRADES`…), `/health` instead of `/healthz`, outdated compose limits.
- **After:** the 4 docs are deleted; the 4 others are rewritten from code with `file:line` refs: DRY_RUN double lock (`src/__main__.py:134-140`), env vars the code reads, compose services, health server (`127.0.0.1`, Basic Auth), RiskManager block reasons and defaults (`src/core/target_sniping/core.py:103-109`), `/stop_bot`/`/panic`/`/liquidate`. `docs/README.md` lists current docs.
- **How:** 9 files in `docs/` (+197/−3606). Untracked September reports in `docs/` (11) removed separately, archive `claude-workspace/archive/docs-legacy-2026-12-11.tar.gz`.
- **Why:** owner request 2026-12-11 «проверь документацию… какие обновить, какие удалить» → «Да».
- **Verification:** script check that every referenced file exists and line numbers are in range (QUICK_START, deployment, SECURITY, TROUBLESHOOTING: refs ok). Not fixed: `.env.example` lacks `TELEGRAM_ADMIN_IDS`/`HEALTH_PORT` and lists many unused vars.

### 2026-12-11 — API v2, risk equity, backtest cash formula, matrix bt-v3 (T1–T9) (`6105aebf`)
- **Before:** `/marketplace-api/v2/offers` read as `objects` + `price.USD` (spec returns `items` + `priceCents`), so slippage rejected every live buy; TxFailed blacklist read a non-existent `dmOffersFailReason.offerId`; balance preferred non-spec `balance`; error body read only lower-case `code`/`message`; aggregated-prices included P2P (inverted book). `pre_trade_check` got reserve-reduced cash as equity → bt-v2 M0_43 blocked all 12315 buys at $43. Backtest `_compute_cash_balance` charged only `idle` rows (sold rows' cost vanished, realised losses raised equity). Matrix tag `bt-v2`, `EXPECTED_DATASET_SHA256 = 2207734d…` (matched neither hash).
- **After:** readers use `items`/`priceCents` (old keys as fallback), failed offer ids from `dmOffersStatus`, balance from `usd` via `cents_to_usd`, `Code`/`Message` accepted, `/v1/fee` limiter key removed, `includeP2p=false` in bot and collector. Risk check gets equity (cash + inventory) and `available_cash_usd`; peak via `get_total_equity`. Backtest charges every bought row except `failed`, marks equity over the same rows (`_held_positions`), reports `risk_block_reasons`. Matrix: `REQUIRED_TAG = "bt-v3"`, `bt-v3-probe`, `EXPECTED_DATASET_SHA256 = 4f6bebcc…26cd` (bt-v2 `sha256_manifest`), workflow on `bt-v3*` tags. Docs: `docs/ARCHITECTURE.md`, `docs/API_ANALYSIS.md`.
- **How:** 19 source/config files, 10 test files (new `tests/risk/test_pre_trade_equity_vs_cash.py`, `tests/unit/test_aggregated_prices_dmarket_only.py`; new backtest tests for cash formula, held positions, block-reason parsing, real loss trips soft halt).
- **Why:** plan `2026-12-10-api-swagger-audit` (swagger v2.0.0 check, 2026-12-10), owner «да, исправляй формулу денег в движке бэктеста», live aggregated-prices request 2026-12-11 (P2P causes ask < bid), owner «сначала bt-v3-probe» 2026-12-11. bt-v2 results are not comparable with bt-v3.
- **Verification:** `1925 passed, 2 warnings in 127.06s`; ruff `All checks passed!`; code-auditor (backtest) PASS. Not verified: `includeP2p=false` on backtest data (snapshots include P2P); live `balance` fields (T12); full matrix pending `bt-v3-probe` then `bt-v3`.

### 2026-12-09 — Config: basedpyright import root (`b515a7d6`)
- **Before:** `pyrightconfig.json` had `extraPaths: ["src"]` (root and both `executionEnvironments`) and `stubPath: "./typings"`; the code imports modules as `src.*`, so with root `src` basedpyright could not resolve them; the `typings` directory does not exist.
- **After:** `extraPaths` `"src"` → `"."` in all three places (`tests` env keeps `"tests"`); `stubPath` removed.
- **How:** `pyrightconfig.json` only (+3/−4). No code or test changes; CI does not run pyright/basedpyright.
- **Why:** owner decision 2026-12-09 (Claude Code setup session).
- **Verification:** `.venv/bin/basedpyright`: `233 errors, 153 warnings, 0 notes` (remaining errors are imports of modules really deleted from the code). Baseline before the change (534 errors) is from an earlier session and was NOT re-run here. pytest not run (file is read only by the type checker).

### 2026-12-08 — CI: backtest matrix workflow on GitHub Actions (P5) (`73b0aee5`)
- **Before:** the backtest matrix ran only on the Deck, sequentially (attempt r2: one M1 cell 69% done after 3 h 33 min); no workflow for it.
- **After:** `.github/workflows/backtest-matrix.yml`: triggered only by push of tags `bt-v2-synth` (8 synthetic cells; job `synth-repo` builds one synthetic data repo and passes it as an artifact), `bt-v2-probe` (real `M0_43`, `M1_43` with `--required-tag bt-v2-probe`), `bt-v2` (official 8 cells). `permissions: contents: read`, no secrets, no `workflow_dispatch`/schedule; actions pinned to full SHAs (checkout v7.0.1 `3d3c42e5`, setup-python v7.1.0 `6d4fd22b`, upload-artifact v7.0.2 `cf430e03`, download-artifact v8.0.2 `9000827c`), `persist-credentials: false`; Python 3.14.8; pinned deps with a `pip freeze` vs lock check; frozen data commit `ed8c5f6d…` with tree `2bd628d7…` and 510 files checked; cell output only to a log file; job summary shows only the manifest (hashes, versions, time); JSON and log encrypted to the owner's key `2CC1E58E…F15F`; artifacts `.gpg` + manifest, 7 days. Docs: `docs/ARCHITECTURE.md` (section «Прогон матрицы на GitHub Actions (P5)»).
- **How:** new workflow file and the docs section; no code changes.
- **Why:** plan P5 (`research/dmarket-bt-github-speedup-plan-2026-12-07.md`, decisions D-GH1..3, `research/dmarket-bt-p5-decisions-2026-12-08.md`); owner phrase «разрешаю: правка .github/workflows» 2026-12-08 14:09. Action SHAs resolved by the owner with `gh api` (2026-12-08).
- **Verification:** `actionlint 1.7.12` with shellcheck (Claude, rc=0); local simulation of the synthetic path (8 × `python -B -m backtest.run_matrix --cell`, gpg encrypt/decrypt, `--aggregate-from`): rc=0; on the Deck: YAML parsed, every `uses:` is a 40-hex SHA, no `secrets.` references. The workflow itself has not run yet (first run: tag `bt-v2-synth`, P6).

### 2026-12-08 — Backtest: probe tag and synthetic data module for GitHub runs (P4b) (`557439af`)
- **Before:** `run_matrix --cell` accepted only `HEAD == tag bt-v2`, so a probe on real data could run only under the tag whose push starts the official run; the synthetic snapshot repo existed only as private helpers in `tests/backtest/test_run_matrix.py`; no key for encrypting results.
- **After:** `--required-tag` (only with `--cell`): `bt-v2` (default) or `bt-v2-probe` (`CELL_TAGS`); the gate checks `HEAD == <tag>^{commit}`, the manifest records `code_tag=<tag>`; aggregation still requires `bt-v2`, so probe cells cannot enter the official report. New `backtest/synth_repo.py` (helpers moved from the test file without logic changes; CLI `python -B -m backtest.synth_repo OUT_DIR` → `syn_repo`, `synth.json`, `titles.json`) for the GitHub synth run. New `backtest/keys/bt-results-2CC1E58E.pub.asc`: owner's GnuPG public key (fingerprint `2CC1E58EC479DFC26C4055AC72DC5F1B8692F15F`, cv25519 encryption subkey, expires 2028-12-07); the private key stays on the Deck. Docs: `docs/ARCHITECTURE.md` (gates line refs, P4b, backtest tests 57 → 61), `docs/MODULE_MANIFEST.yaml`.
- **How:** `backtest/run_matrix.py`, `backtest/synth_repo.py`, `backtest/keys/…`, `tests/backtest/test_run_matrix.py` (helpers imported from `backtest.synth_repo`; +4 tests: probe tag gate and manifest tag, aggregation rejects probe cells, `--required-tag` only with `--cell`, `synth_repo` CLI).
- **Why:** owner decisions 2026-12-08 on P5: «Флаг тега в коде» (probe under its own tag, honest manifest) and «Да, с отдельным job» (one synthetic data repo shared by the 8 synth cells and the Deck aggregation); plan `research/dmarket-bt-github-speedup-plan-2026-12-07.md`.
- **Verification:** Deck (with `.env`): 1899 passed, 2 warnings, no new failures vs baseline; clean clone without `.env` (`env -i`): 1899 passed, 2 warnings.

### 2026-12-08 — Backtest: matrix cells and aggregation for GitHub Actions (P4) (`b5dc4805`)
- **Before:** `backtest/run_matrix.py` ran all 8 cells (4 modes × $43/$1000) one after another in one process and required `HEAD == tag bt-v1` (`e5499f3f`, before O6); no pinned dependency versions for backtest runs.
- **After:** `--cell NAME` runs one cell (`CELLS`: `M0_43` … `M1-S0_1000`) with the same gates and writes `runs/NAME.json` + `runs/NAME.manifest.json` (sha256 of the JSON, data/code identity, Python version/build, platform, SQLite version, elapsed); `--aggregate-from DIR` verifies all 8 manifests (exactly one per cell, JSON sha256, identical identity fields, equal to the arguments and local `HEAD`) and writes `report.json`, `report.md`, `cells_manifest.json`. Both paths build the report with one function `_build_matrix_report`. `REQUIRED_TAG = "bt-v2"`. New `backtest/requirements-bt.lock`: `uv pip freeze` of the Deck venv (210 exact pins), used as a constraints file. Without the new flags the matrix runs as before. Docs: `docs/ARCHITECTURE.md` (gates, section «Ячейки и сборка отчёта (P4)», backtest tests 50 → 57).
- **How:** `backtest/run_matrix.py`, `backtest/requirements-bt.lock`, `tests/backtest/test_run_matrix.py` (tag `bt-v1` → `bt-v2`; 6 new tests: aggregated report byte-identical to the sequential one, tampered JSON, missing cell, duplicate cell, differing Python version, unknown cell and mutually exclusive flags), new `tests/backtest/test_bt_lock.py` (every lock line is an exact pin; every package of `requirements*.txt` is in the lock, exact pins equal).
- **Why:** plan P4 (`research/dmarket-bt-github-speedup-plan-2026-12-07.md`, decisions D-GH1..3 «по рекомендации»): each cell becomes a separate GitHub Actions job under the 6 h limit, the report is assembled on the Deck after decryption; the official run uses the code with O5 v2 + O6 + P4. During development: CLI run of 8 cells + `--aggregate-from` gave `report.json`/`report.md` byte-identical to the full matrix (synthetic repo); lock installed with uv on Linux, Python 3.14.6: 202 packages, all versions equal to the lock.
- **Verification:** Deck (with `.env`): 1895 passed, 2 warnings, no new failures vs baseline; clean clone without `.env` (`env -i`): 1895 passed, 2 warnings.

### 2026-12-08 — Backtest: in-memory price_history index (O6) (`fdb35164`)
- **Before:** in M1 modes every tick `PumpDetector.check_price` (`src/risk/pump_detector.py:226`) called `price_db.get_recent_prices(title, days=2)` against SQLite for all 300 titles (`cycle_orchestrator.py:333-337`); py-spy profile P1 (2026-12-07, real slice): ~61% of samples, ~2.8 s per trading tick, full M1 run ~6.3 h (over the 6 h GitHub Actions job limit).
- **After:** new `backtest/history_index.py` (`HistoryIndex`): while a backtest runs with `BacktestConfig.history_index=True`, `record_prices_batch` writes to SQLite and to a per-title sorted in-memory copy, `get_recent_prices` is served from the copy with the SQL semantics (`recorded_at > cutoff`, `ORDER BY recorded_at DESC`, equal timestamps in insertion order) under `_db_lock`, `cleanup_old_prices` deletes in both; the patch is removed after the run. `run_one` always sets `history_index=True`; results gain `history_index` and `history_index_ties`. Other `price_history` readers still use SQLite; no `src/` changes. Docs: `docs/ARCHITECTURE.md` (section «Ускорение: индекс истории цен (O6)», backtest tests 47 → 50), `docs/MODULE_MANIFEST.yaml`.
- **How:** `backtest/history_index.py`, `backtest/engine.py`, `backtest/run_one.py`, new `tests/backtest/test_history_index.py` (3 tests: 1200 random reads vs SQL incl. equal timestamps; preloaded rows + mirrored cleanup; synthetic M1 run JSON identical with and without the index). Mutation checks during development: unreversed order and always-empty reads both make the tests fail.
- **Why:** addendum O6 confirmed by the owner 2026-12-08 («подтверждаю О6»): speed-ups only in `backtest/` and only result-preserving; needed to run the matrix on GitHub Actions. Measured on a real slice (warmup + 0.05 trading day, M1/$43/Deck profile, timing only): trading tick 2.844 s → 0.740 s, warmup tick 0.234 s → 0.088 s. Project docs: `research/dmarket-bt-github-speedup-plan-2026-12-07.md`.
- **Verification:** Deck (with `.env`): 1888 passed, 2 warnings, no new failures vs baseline; clean clone without `.env` (`env -i`): 1888 passed, 2 warnings.

### 2026-12-06 — Backtest: Deck configuration profile (O5 v2) (`ebfb2157`)
- **Before:** `backtest/run_one.py` ran the backtest with `Config` defaults (`MIN_SPREAD_PCT=6.0`, `MAX_SAME_ITEM_HOLDINGS=3`, `PRICE_RANGE_SCAN_ENABLED=True`); `engine._config_targets` did not include the `Config` objects of `core`, `demand_strategy`, `resale_pricing`, `strategies.base`.
- **After:** `BacktestConfig.config_overrides` with whitelist `ALLOWED_CONFIG_OVERRIDES` (key and type checked before any change, else `ValueError`); `run_one` always applies `DECK_PROFILE_2026_12_06` (`MIN_SPREAD_PCT=1.5`, `MAX_SAME_ITEM_HOLDINGS=2`, `PRICE_RANGE_SCAN_ENABLED=False`) and writes `config_profile`, `config_overrides`, `applied_config.PRICE_RANGE_SCAN_ENABLED` to the result; `_config_targets` adds the 4 modules from `sys.modules`; both new fields are in the config snapshot/restore. `docs/ARCHITECTURE.md`: section «Профиль конфигурации «как на Deck» (O5 v2)», test count 37 → 47 (the old line said 36 — stale since `test_d2`).
- **How:** `backtest/engine.py`, `backtest/run_one.py`, new `tests/backtest/test_config_profile.py` (10 tests: pinned values, overrides reach all modules incl. a diverged `Config` object and are restored, 5 invalid overrides rejected before any change, `run_backtest` records and restores, threshold effect, isolated `run_one` applies the profile). No `src/` changes.
- **Why:** owner decision to backtest the Deck configuration; addendum O5 v2 confirmed 2026-12-06 («подтверждаю О5 v2»): of 10 Deck `.env` differences, three are on the buy path (`core.py:117` → `cycle_orchestrator.py:350,394` → `filter.py:545,639`; `filter.py:493`; `demand_strategy.py:175`; `execution.py:397,433`; `filter.py:656`; `cycle_orchestrator.py:288`). Values are pinned in code; `.env` is not read during a run. Project doc: `research/dmarket-backtest-spec-v2-addendum-o5-2026-12-06.md`.
- **Verification:** Deck (with `.env`): 1885 passed, 2 warnings, no new failures vs baseline; clean clone without `.env` (`env -i`): 1885 passed, 2 warnings; synthetic threshold effect: `PROFILE_EFFECT default_buys=4 deck_buys=9 default_min_inv=0.17 deck_min_inv=0.12`.

### 2026-12-06 — Backtest test_d: age-filter bypass by the price-range scan (`c864f2cf`)
- **Before:** `test_d_episode_older_than_72h_filtered_by_age` passed on the owner's Deck and failed in CI run 47675308070 (`assert 1 == 0` on Python 3.13 and 3.14).
- **After:** `test_d` sets `AGE_FILTER_ENABLED=True`, `AGE_FILTER_HOURS=72.0`, `PRICE_RANGE_SCAN_ENABLED=False` explicitly (primary path); new `test_d2_price_range_scan_bypasses_age_filter` sets the price-range scan on and asserts the 73 h old episode IS bought; helper `_set_cfg` patches both `src.config.Config` and `cycle_orchestrator.Config`. No `src/` changes.
- **How:** reproduced in a clean clone without `.env` (`env -i`): `test_d` failed with defaults and passed with `PRICE_RANGE_SCAN_ENABLED=false`; time zone excluded (passes alone under UTC and Europe/Bucharest on the Deck).
- **Why:** `_stage_scan` applies the age filter (`cycle_orchestrator.py:258`) before secondary scans (`:261`); the price-range scan (`:288-299`, enabled by default, `PRICE_RANGE_CYCLE_INTERVAL=1`) adds candidates without an age check. On the Deck a `.env` setting masked this. Fixing the bot is a trading-logic change and is deferred to a backtest comparison (owner decision).
- **Verification:** `tests/backtest` passed both on the Deck (with `.env`) and in a clean clone without `.env`; ruff clean on the test file.

### 2026-12-06 — Docs: backtest v2 harness and `history_conn` locking (`bc7303c4`)
- **Before:** `docs/ARCHITECTURE.md`, `README.md` and `docs/MODULE_MANIFEST.yaml` did not describe `backtest/` (`6f4f6c47`) or the `history_conn` locking change (`5c4abbfe`).
- **After:** ARCHITECTURE — DB concurrency entry with «Ранее/Стало» for `5c4abbfe`, `backtest/` in the project tree, section «Backtest v2 (offline)» (modules, process isolation in `run_one.py`, the six `run_matrix.py` gates, synthetic mode, tests; explicitly states that no real backtest run exists yet); README — «Backtest» section with CLI commands from `--help` and test commands; MODULE_MANIFEST — 8 `backtest/*.py` modules under `research`. No code changes.
- **How:** written by Antigravity (BT7) from code file:line and CHANGELOG entries `07423763`/`5b831efc`; owner read the full diff (+109/−0, LF).
- **Why:** owner rule — documentation describes the current state and, for anything replaced, what it was, what it became, how and why, with the commit.
- **Verification:** YAML parses; paths referenced in the docs exist (agent `test -e`); no backtest results or unsourced numbers in the docs; code-auditor PASS (6 SAFE references).

### 2026-12-06 — Backtest v2 harness (`backtest/`, `tests/backtest/`) (`6f4f6c47`)
- **Before:** no offline harness for the bot's decision path; backtest spec v2 approved by the owner 2026-12-05 (spec v2 + addenda О1–О4, report definitions Р1–Р4 in the owner's project docs).
- **After:** package `backtest/`: `fake_client.py` (strict offline DMarket client; real `_FeesMixin`; `make_request` and unknown attributes recorded and refused), `snapshots.py` (snap/ticks csv.gz loader, run_id ≥ 37779348705, non-ok ticks excluded, offer episodes `"<title>#<n>"` with `createdAt` at episode start, dataset identity by git tree hash), `engine.py` (tick loop: `clock.set_now`, exits of unlocked positions before `run_cycle`, sandbox randomness / postprocess / Telegram stubbed, cash per D8, mark-to-market equity and drawdown, counters for capital-velocity skips, soft-halt rejections and drawdown-freeze cycles, fast sleep with a loop guard), `run_one.py` (isolated process: explicit env, `dotenv` blocked before importing `src`, temp cwd and data dir, secret-name check, required CLI args), `metrics.py` (P&L grid f ∈ {2,5,7,10}% × bid/ask, closed and open positions separately, linear percentiles, cluster bootstrap by title B=10000 seed 20261205, mode deltas, deterministic Markdown), `run_matrix.py` (4 modes × $43/$1000, each run in its own process; gates before reading snapshots: single-run flag, new out-dir, clean tree, HEAD == tag `bt-v1`, snapshots tree hash, file count; synthetic mode refused for the frozen data commit), `bench.py`. Tests: 4 files in `tests/backtest/` (36 tests). No `src/` changes in this commit.
- **How:** built by Antigravity in BT4 parts 1–3г; every part independently verified by the owner (full-file reads and reruns). `test_o` now checks that the `data/` mode is unchanged by a run instead of `== 0o555`, so it also passes where `data/` is writable (CI checkout).
- **Why:** run the real bot logic over the frozen 6-week snapshots. Findings on the way: the fee gate blocks buys on a normal book (buys need bid ≥ ask·(1+fee+margin)), the capital-velocity gate pauses buying after the first purchase, soft halt at 1.5% drawdown, and the `history_conn` read race (fixed in `5c4abbfe`).
- **Verification:** owner CI-like run (`env -i`, temp HOME, no git identity): `tests/backtest` 36 passed; full `pytest tests/` 1874 passed on the working tree before this commit; ruff clean; this commit block re-ran `tests/backtest` and ruff before committing.

### 2026-12-06 — `history_conn` read race: serialize price-history reads (`5c4abbfe`)
- **Before:** `src/core/target_sniping/filter.py:439,760` read price history via `loop.run_in_executor(None, price_db.get_recent_prices, ...)` (default executor, no lock) from up to 10 parallel `_evaluate_candidate` coroutines (`cycle_orchestrator.py:387,401`). `get_recent_prices`, `get_avg_price` and `get_trade_history` (`src/db/price_history/history.py`) read the shared `history_conn` (`check_same_thread=False`) without any lock; `_history_lock` existed but was never acquired; `_db_lock` (a plain `Lock`) was held only inside `run_in_thread`.
- **After:** both `filter.py` reads go through `price_db.run_in_thread(...)`; `_db_lock` is a `threading.RLock` (`core.py:100`); the three readers hold `_db_lock` around the query via `_history_lock_ctx()`. Unused `import asyncio` removed from `filter.py`. No thresholds, formulas or flags changed.
- **How:** owner probe on `59468dff` (10 threads x 4000 unlocked `get_recent_prices` calls): 54 exceptions (`IndexError: tuple index out of range`, `InterfaceError: bad parameter or other API misuse`) and 180 wrong-length results; the same calls via `run_in_thread`: 0 and 0. Regression test `tests/unit/test_price_history_race.py`: red on the old code (146 concurrency errors), green after; deadlock check through `run_in_thread` with 2 s timeouts.
- **Why:** in live and DRY_RUN runs a candidate could be silently dropped (exception swallowed by `gather(..., return_exceptions=True)`, logged at debug) or evaluated on truncated price history; it also made backtest runs non-deterministic. Owner approval: «разрешаю правку src: гонка history_conn» (2026-12-06). Open: synchronous `state_conn` writers follow the same pattern; not probed.
- **Verification:** owner independent run 2026-12-06 (working tree incl. the uncommitted backtest harness): race test 3/3 passed, backtest equivalence test 3/3 passed, full `pytest tests/` 1874 passed, ruff clean; numstat and key lines of this commit checked by the commit block.

### 2026-12-05 — BT3: feature-flagged `price_history` recording from `aggregated-prices` (`37ad387a`)
- **Before:** `price_history` had readers (`get_recent_prices`, `get_liquidity_metrics`, `get_avg_price`, `is_crashing`, `self_reflection`, `validations.check_bait_detection`, `filter.py`, `demand_strategy.py`, `underpriced.py`, `pump_detector.py`) and cleanup (`cleanup_old_prices`), but zero writers since `7df3dcff` removed `record_price`/`record_prices_batch`.
- **After:** restored `_HistoryMixin.record_prices_batch` (`src/db/price_history/history.py`) using `clock.now_ts()`; added `Config.PRICE_HISTORY_RECORDING_ENABLED: bool = False` and `Config.PRICE_HISTORY_RECORD_INTERVAL_SEC: int = Field(default=300, ge=0)` (`src/config.py`); added `CycleOrchestrator._maybe_record_price_history` (`src/core/target_sniping/cycle_orchestrator.py`) called from `_fetch_and_set_aggregated_prices`; added `tests/unit/test_price_history_recording.py`. По умолчанию выключено, включение — только по итогам бэктеста.
- **How:** when `PRICE_HISTORY_RECORDING_ENABLED is True`, records `(title, float(best_ask), "dmarket")` for entries with `best_ask > 0` at most once per `PRICE_HISTORY_RECORD_INTERVAL_SEC` via `await price_db.run_in_thread(price_db.record_prices_batch, rows)`; DB exceptions are logged with `logger.warning` and do not interrupt the cycle.
- **Why:** restores historical `best_ask` observations for backtesting and consumers while keeping live behavior identical when disabled.
- **Verification:** `pytest tests`: 1831 passed before (`s1_pytest_before.out`), 1836 passed after (`s6_pytest_after.out`, 0 failed, +5 new tests); `ruff check src/ tests/`: All checks passed (`s6_ruff.out`); line endings unchanged (`s6_eol.out`). Independent owner run on the same tree (BT3-CHECK): 1836 passed, 2 warnings; diff reviewed against the code-auditor verdict before commit.

### 2026-12-05 — BT2: unified swappable clock (`src/utils/clock.py`) (`399b4445`)
- **Before:** 22 modules in `src/` (64 call sites) read wall/monotonic time directly via `time.time()`, `time.monotonic()`, `_time.time()`, `datetime.now()`, `date.today()`, and `time.gmtime()`.
- **After:** added `src/utils/clock.py` (`now_ts`, `monotonic_ts`, `now_utc`, `now_local`, `today_date`, `set_now`, `clear`, `frozen`) and migrated all 22 modules (64 call sites) to `clock`; added `tests/unit/test_clock.py` and `tests/unit/test_clock_guard.py`.
- **How:** without an override, `clock` delegates directly at call time to `time.time()`, `time.monotonic()`, `datetime.now(timezone.utc)`, `datetime.now()`, and `date.today()` (preserving `patch("time.time")` compatibility); `frozen(ts)` restores the previous override state on exit/exception.
- **Why:** enables deterministic backtesting without altering live-mode behavior.
- **Verification:** `pytest tests`: 1824 passed before (`s1_pytest_before.out`), 1831 passed after (`s6_pytest_after.out`, 0 failed, +7 new tests); `ruff check src/ tests/`: All checks passed; residual direct time reads in migrated files: 0 (`s4_residual.out`). Independent owner run on the same tree (BT2-CHECK): 1831 passed, 2 warnings; diff reviewed against the code-auditor verdict before commit.

### 2026-12-05 — Tests: noqa for intentional late imports in conftest (`64233fe`)
- **Before:** CI ruff job (`ruff check src/ tests/`) failed with 5x E402 in `tests/conftest.py` (lines 26, 27, 28, 31, 33).
- **After:** the five imports carry `# noqa: E402`; order unchanged, line count unchanged, mixed line endings kept.
- **Why:** the imports must stay below the `DMARKET_DATA_DIR` temp-dir setup (lines 19-24) so tests never touch the live `data/`.
- **Verification:** ruff 0.15.17 `src/ tests/` 5 errors -> 0; full `pytest tests` 1824 passed before and after, no new failures.

### 2026-12-04 — `.env.example`: drop unused GitHub token block (`0b9b466`)
- **Before:** a "GitHub Actions Integration" block with an empty `GITHUB_TOKEN=` and advice to put a classic PAT with `repo` scope locally. No code in `src`/`scripts` reads `GITHUB_TOKEN` (only the detection regex in `src/risk/security_auditor.py`).
- **After:** the 9-line block removed (CRLF kept). Tokens live only where they are read; GitHub access goes through SSH (push) and `gh` (CLI login).
- **Why:** after the 2026-12-04 secret-leak incident (tokens in agent session dumps in PR history), an unused token slot only invites another copy of a token.

### 2026-12-04 — CI: single test workflow, dead workflows removed (`aa84e2c`)
- **Before:** `python-tests.yml` (push/PR only to `main` and `testing/backtest-validation`, actions v4/v5 on Node 20), `verify.yml` (duplicate), `codeql.yml` (`codeql-action@v2`, branch `dev` that does not exist), `obi-data-collection.yml` (old full-bot run in Actions) and its `.github/seed/decision_logs_seed.sql.gz`; all disabled manually; pushes to `test/intramarket-audit` ran no checks.
- **After:** one `.github/workflows/ci.yml`: push to `main`, `test/intramarket-audit`, `testing/backtest-validation`, PR to `main`, manual run; `permissions: contents: read`; concurrency with cancel; `ubuntu-24.04`; `actions/checkout@v7`, `actions/setup-python@v7`; pytest on Python 3.13 and 3.14 with `DMARKET_DATA_DIR` in a temp dir and `DRY_RUN=true`; ruff 0.15.17 as a non-blocking job. No secrets. The five old files removed. `main`, `dependabot.yml`, `obi-collector.yml`, `obi-health-monitor.yml` untouched.
- **Why:** GitHub docs: Node 20 removed from runners (2026-09), `ubuntu-latest` moved to 26.04 (2026-10/11), CodeQL Action v2 deprecated. Review: `research/dmarket-github-config-audit-2026-12-04.md`, `research/gemini-github-review-check-2026-12-04.md`.
- **Verification:** YAML parsed and checked structurally on the Deck; actionlint if present (see block output); `tests/test_ci_smoke.py` before/after. First real run happens after push.

### 2026-12-03 — Docs: rate-limit margin growth, references after removals (`9eb5aec`)
- **Before:** docstrings presented 0.5 as the working margin; `record_success` (called on every successful request) raises it by 0.02 per minute while 429s stay under 0.5/min, so without 429s it reaches 0.7 in ~10 min (7/4.2/77/14 RPS instead of 5/3/55/10). `MODULE_MANIFEST.yaml` listed a non-existent `historical_data.py` and the removed modules; `API_COMPLETE_REFERENCE.md` documented `get_sales_history` and pointed at `core.py:342`.
- **After:** `rate_limiter.py` and `core._wait_for_rate_limit` describe the growth with numbers at 0.5 and 0.7; manifest, ARCHITECTURE tree line and API reference updated (`core.py:330`). Behaviour unchanged (owner decision 2026-12-03: describe only).
- **Verification:** see the pytest run in the entry below; `core.py` line count unchanged, so `ARCHITECTURE.md` signing refs stay valid.

### 2026-12-03 — Detailed inventory: drop unused `price` key (`ea4034c`)
- **Before:** `get_user_inventory_detailed` put `suggestedPrice` (a DMarket recommendation, not the purchase price) under `price`; its only caller `_sync_inventory_statuses` never read it and no test checked it.
- **After:** key removed; `itemId`, `title`, `status`, `FinalizationTime`, `createdAt` unchanged.

### 2026-12-03 — Remove unused historical_data API collector chain (`737d22a`)
- **Before:** `HistoricalDataCollector` (`collector.py`) was never instantiated, only re-exported. `sources.collect_from_sales_history` broke on live last-sales data (dollar strings, epoch dates; `research/dmarket-historical-sources-probe-2026-11-24.md`) and went through `market.get_sales_history`, which still sent `days` (not in spec v2.0.0); `collect_from_aggregated` produced one current point per call, not history. `src/interfaces.py` was used only by these two modules.
- **After:** `collector.py`, `sources.py`, `src/interfaces.py`, `tests/unit/test_historical_sources.py` (3 tests of `collect_from_aggregated`) removed; `market.get_sales_history` and `get_aggregated_prices_bulk` (wrappers for `sources.py`) removed; `PricePoint`/`PriceHistory` (`models.py`) kept for the backtester. Live last-sales path stays `market.get_last_sales`.
- **Why:** owner asked to refactor if possible; a backtest feed would read collector snapshots offline, so none of the removed code would be reused (decision record in project docs, 2026-12-03).
- **Verification:** full `pytest tests`: 1827 passed before, 1824 passed after (the 3 removed tests account for the difference), no new failures; leftover scan over tracked files = 0.

### 2026-12-03 — Fixtures: drop unused 7%/13% commission helpers (`ca32a4c`)
- **Before:** `tests/fixtures/mock_responses.py` defined `DMARKET_COMMISSION = 0.07` and `STEAM_COMMISSION = 0.13`, plus `MockItem.calculate_profit`/`calculate_roi` and `create_mock_arbitrage_opportunity` built on them, re-exported by `tests/fixtures/__init__.py`. Nothing in `src`, `tests` or `scripts` used them (grep 2026-12-02). The bot assumes 5%; Steam is not a price source.
- **After:** the constants section, the two methods and the arbitrage section removed with their re-exports; other fixtures unchanged.
- **How:** owner block; ast line ranges plus exact checks of neighbouring lines; CRLF kept.
- **Why:** Gemini plan T7: a stale 7% default could leak into a new test or the backtest harness.
- **Verification:** full `pytest tests`: 1827 passed before, 1827 passed after, no new failures.

### 2026-12-03 — Rate limits: drop dead table in core.py, fix margin docstrings (`cec4a29`)
- **Before:** `DMarketAPIClient.ENDPOINT_RATE_LIMITS`/`DEFAULT_RATE_LIMIT` (`core.py:144-154`) duplicated `EndpointRateLimiter.ENDPOINT_LIMITS` with 0 references. Docstrings (`rate_limiter.py` module and class, `core._wait_for_rate_limit`) said 80% margin and listed 8/5/5/88/16 RPS; the code uses `SAFETY_MARGIN = 0.5`, adapted within 0.3—0.7 by the 429 rate. `docs/ARCHITECTURE.md` pointed at `core.py:146-154` and `core.py:342-366`, and its Idempotency row described the helper removed in `672927e` (2026-11-21).
- **After:** dead table removed; docstrings give the 0.5 start, the 0.3—0.7 range and RPS at 0.5; ARCHITECTURE refs moved (signing `core.py:48,330-354`), Idempotency row marked as removed. Limits and margins in code unchanged.
- **How:** owner block; ast line ranges; the signing block was compared line by line before and after the shift.
- **Verification:** same pytest run as the entry above; no `ENDPOINT_RATE_LIMITS`, `DEFAULT_RATE_LIMIT` or 80%-margin text left outside CHANGELOG.

### 2026-12-02 — docs/ARCHITECTURE.md after dead-code removal (`f248c0e`)
- **Before:** reachability table listed `vpin` as ACTIVE (0 importers) plus `garch`, `ou_process`, `event_driven`; project tree and endpoint table listed removed files and `Create targets`; text claimed `get_user_targets` was used by the Telegram bot.
- **After:** rows, tree lines and the endpoint row removed with a `Ранее` note pointing to `58fc474`; `targets.py` documented as `buy_items` only.
- **How:** owner block, exact line matches with expected counts.
- **Not changed:** the `Idempotency Keys SHA256…` row in Execution Safety is also stale (helper removed, see `tests/unit/test_no_client_order_id.py`), but the removal commit is not verified yet.

### 2026-12-02 — Remove dead modules and unused target methods (`58fc474`)
- **Before:** 10 modules unreachable from `src/__main__.py`, `src/telegram/control_bot/__main__.py` and `src/collector/obi_collector.py` (ast import graph, 0 importers, no direct runs): 4 shims shadowed by same-name packages, `algo_pack/event_driven.py`, `analytics/event_calendar.py`, `core/item_intel.py`, `algo_pack/ou_process.py`, `algo_pack/garch.py`, `algo_pack/vpin.py`. `targets.py` had `batch_create_targets`/`batch_delete_targets`/`get_user_targets` with 0 callers (`/marketplace-api/v1/user-targets` is not in spec v2.0.0; `Targets` body without `GameID`).
- **After:** files removed with their tests (`test_item_intel.py`, `test_targets.py`, `TestGARCHPVC`, `TestVPINDirect`, 2 target tests, 3 contract names); `buy_items` kept; `docs/MODULE_MANIFEST.yaml` updated. Live VPIN stays in `src.analysis.microstructure`. `event_shield.is_category_risky` kept: its only caller (`item_intel`) is gone, but it has its own tests.
- **How:** owner block; functions/classes cut by `ast`; leftover-reference scan over `src`, `tests`, `scripts` = 0.
- **Why:** owner decision 2026-12-02 after the dead-code scan and Gemini review (`research/gemini-review-2026-12-02.md`, project docs).
- **Verification:** full `pytest tests`: 1913 passed before, 1827 passed after, no new failures.

### 2026-12-02 — Fix corrupted words in tests/conftest.py (`d2419c1`)
- **Before:** four Russian words in comments/docstring had letters replaced by `Swarm` (`НастSwarmку`, `НАСТSwarmКА` x2, `настSwarmка`); same corruption as fixed earlier in `tests/fixtures/common_fixtures.py` (`e871eb3`).
- **After:** `Настройку`, `НАСТРОЙКА` x2, `настройка`; no `Swarm`-corrupted words left in tracked files.
- **How:** exact substring replacement with expected counts; line count unchanged; `ast.parse`.
- **Verification:** full `pytest tests` after the edit, 0 failures; repo-wide scan for Cyrillic+`Swarm` = 0.

### 2026-12-02 — Stop tracking agent tooling files; they stay local (`250554b`)
- **Before:** 140 agent files were tracked: `.agents/**` (96), `GEMINI.md`, `AGENTS.md` (root + 18 under `src/`), `.antigravity/`, `.claude/`, `.rtk/`, `.mstyignore`, `memory/*.json`, `REVIEW.md`, `IDENTITY.md`, `SOUL.md`, `research/**` (9), 6 agent-session docs in `docs/`.
- **After:** removed from the index (`git rm --cached`, files kept on disk) and listed in `.gitignore`. Two references fixed: `tests/fixtures/dmarket_api_baseline/README.md` no longer links to `src/api/dmarket_api_client/AGENTS.md`; the `backoff.py` P1-12 comment states the rule instead of pointing to `SOUL.md` (comment only).
- **How:** owner block; nothing deleted on disk; history not rewritten (older commits still contain these files).
- **Why:** owner decision 2026-12-02: the repo holds only bot files; agent files live locally.
- **Verification:** 140 staged deletions, 0 references left from bot code/tests/CI, 0 untracked leftovers, local copies present.

### 2026-12-02 — Git policy rule for the main agent and all subagents (`00f1e01`)
- **Before:** no git command policy in `.agents/rules`; dangerous git commands were limited only by `pretool_guard.py` (force_ask/deny) and the push wrapper; subagent instructions had no git guidance.
- **After:** `.agents/rules/git-policy.md` (`trigger: always_on`) sets four tiers: required read-only checks, allowed, owner phrase only, forbidden. Each of the 8 `.agents/agents/*/agent.md` ends with a pointer line to it.
- **How:** owner block; one new file, one line appended per agent.md, frontmatter untouched.
- **Why:** owner request 2026-12-02 (Git Commands cheat sheet, 80 commands mapped by tier). Guard gaps covered by the rule text only: `add .`/`-A`, `commit -a`, `commit --amend` (same ask as commit), `reset --soft/--mixed` (not flagged).
- **Verification:** staged numstat per file, frontmatter prefix unchanged, `git status` clean after commit.

### 2026-12-02 — Pre-backtest fixes: last-sales params, fee sentinel, comments (`e871eb3`)

- `market.get_last_sales` no longer sends `days` (absent from spec v2.0.0) and caps `limit` at 20 (spec max). Not changed: `get_sales_history` still sends `days`.
- `cycle_orchestrator._stage_prefetch`: sales-cache `limit=30` -> `20`; failures inside the loop are logged as `[SALES-CACHE]` warnings instead of `pass`.
- `filter._calculate_financial_viability`: a bulk fee of exactly 5% is no longer treated as unknown; the per-item `get_item_fee` lookup runs only when the bulk fee is missing.
- `fee_utils.get_total_fee_rate`: fallback withdrawal fee `0.005` -> `0.0`, same as the `Config` default (fallback path only).
- `event_shield`: `get_margin_multiplier`, `is_category_risky`, `is_opportunity_mode` take an optional `check_date` (default today; behaviour unchanged).
- Comments only, numbers unchanged: `seasonal.py` (a multiplier above 1 makes the spread gate stricter; range ~0.873..1.190), `sliding_window.py` (per-endpoint limits), `Dockerfile` (no compiled Rust).
- Tests: `test_request_params_unchanged` now expects spec params without `days`, changed on purpose: `1547004` pinned the old params by accident (its message says the `days` param was left untouched). Added `test_limit_clamped_to_spec_max`. Fixed the `Swarm` corruption in 3 words of `tests/fixtures/common_fixtures.py`.

### 2026-11-30 — Align difftastic/libcst/tgrep names; drop chains.py from ultra-review (`ed88973`)
- **Before:** frontmatter names difftastic-semantic-diff, libcst-python-modifier, tgrep-fast-search did not match folders; GEMINI.md:88-90 used those names; ultra-review-pipeline listed chains.py as a bot module (it is research/workflow/chains.py).
- **After:** names match folders in the skills and in GEMINI.md; chains.py removed from the scan rows, "Ранее" note extended.
- **Correction:** the Part D entry and the `628ed32` commit message claimed the rename; it was skipped there and is done here.
- **Verification:** no old names outside CHANGELOG and the skill folders; skills_audit 53 skills, no FM/IMPORT/NAME flags.

### 2026-11-30 — Remove STEAM_API_REFERENCE.md (`e190327`)
- **Before:** docs/STEAM_API_REFERENCE.md (725 lines, copy of Steam Web API docs, April 2026) linked twice from docs/README.md.
- **After:** file and links removed. Steam-related code that is part of DMarket inventory handling and the Steam-sale event calendar are unchanged.
- **Why:** owner decision; Steam is not a price source for the bot.
- **Verification:** no references to STEAM_API_REFERENCE outside CHANGELOG.

### 2026-11-30 — Part D: fixes in 8 skills (`628ed32`)
- **Before:** api-integration-specialist showed HMAC signing and a fake DMarketAPI client; security-audit mentioned smart contracts; ultra-review-pipeline wrote to /tmp/opencode and scanned archived modules; difftastic/libcst/tgrep names differed from folders; pre-deploy-audit cited two different deletion commits and required DRY_RUN=false; github-ci-triage cited a non-existent ruff.toml.
- **After:** pointers to Ed25519 signing and DMarketAPIClient; dev-only descriptions; /tmp/ultra-review; names match folders (actually done in `ed88973`: skipped in `628ed32` because GEMINI.md referenced the old names; the `628ed32` commit message is wrong about this); deletion commit 5e78ae5; DRY_RUN=false only with owner confirmation; ruff config in pyproject.toml. "Ранее" notes added where content was replaced.
- **How:** owner block, every edit verified by exact match before writing.
- **Verification:** skills_audit 53 skills, no FM/IMPORT flags.

### 2026-11-30 — Remove cointegration-analysis and correlation-analysis (`d4cc38f`)
- **Before:** two skills described pair trading / cross-asset correlation; the only code is src/_archived/pair_trading.py (0 importers, no tests). GEMINI.md and the Strategy Calibration workflow in skill-workflow-integrator referenced them.
- **After:** both skills removed (4 files); GEMINI.md quant row lists the 4 remaining skills; the workflow drops the cointegration step and states what is wired, with a "Ранее" note.
- **How:** owner block, exact-match edits verified line by line before writing.
- **Why:** skills are for developing the current bot code only.
- **Verification:** no references outside docs/SESSION_LOG.md (historical), CHANGELOG and the single "Ранее" note; skills_audit 53 skills, no FM/IMPORT flags.

### 2026-11-30 — Part C: rewrite 4 algo/microstructure skills (`e205547`)
- **Before:** descriptions stored as \uXXXX escapes; mean-reversion placed Hurst in ou_process.py; volatility-modeling named a non-existent GARCHEstimator; no file:line links or wiring status; 6 template/outdated references files.
- **After:** dev-only B1/B2 format with Status first: mean-reversion partial (ou_process.py unwired, Hurst wired), volatility-modeling partial (garch.py unwired), market-microstructure wired, market-microstructure-traditional partial (algo_pack/vpin.py unwired). Units sections state only verified facts. references/ files removed.
- **How:** agent prepared drafts in /tmp/skc (read-only); owner block verified every src link and every test mention (git grep -w), replaced an unsupported test claim for normalized_obi, edited units sections and applied.
- **Why:** skills must describe the current code for development only.
- **Verification:** 60 src links matched symbols at a4db07f; ou_process/garch/vpin import lines in src/ = 0; skills_audit 55 skills, no FM/IMPORT flags.

### 2026-11-30 — Regenerate endpoints.md: units and call sites (`d414884`)
- **Before:** the generated table (`d65e655`) cut unit sentences at "i.e.", showed the wrong balance sentence (no "cents"), and attributed `offers:batchCreate` to `GET /marketplace-api/v2/offers` by prefix match.
- **After:** full unit sentences ("0.5 is 50 cents" for closed offers/targets and target creation; balance "coins (cents for USD)"), schema-field fallback when the description has none, exact literal match for call sites.
- **How:** owner block regenerated the file from the saved spec; only this file changed.
- **Why:** units are the main source of price bugs; the reference must quote them exactly.
- **Verification:** 30 rows; unit and call-site checks OK; `skills_audit.py`: 55 skills, no FM/IMPORT flags.

### 2026-11-30 — Sync dmarket-api-reference with DMarket spec v2.0.0 (`d65e655`)
- **Before:** the reference cited the stale `swagger.json` (2026-09-27), named `GET /price-aggregator/v1/aggregated-prices` and `GET /marketplace-api/v1/user-targets` (both absent from the spec), linked `/exchange/v1/market/items` to a wrong `core.py:148`, and covered 10 of 30 operations.
- **After:** paths match the embedded spec v2.0.0 (`swagger.html`); code-only paths are marked (`/marketplace-api/v1/fee`, v1 `user-targets`); new `references/endpoints.md` lists all 30 operations with price units quoted from the spec and call sites in `src/`.
- **How:** owner block parsed the saved spec, one-line in-place edits (line numbers kept for skills that cite them), generated table, two citing skills updated.
- **Why:** the reference skill is the agent's API source; stale paths produce wrong client code.
- **Verification:** every out-of-spec path mention is explicitly marked; B1 and B2 checkers OK; `skills_audit.py`: 55 skills, no FM/IMPORT flags.

### 2026-11-30 — Align target skills with DMarket spec v2.0.0 (`f72bc57`)
- **Before:** B1 skills called the unit-test value `{"amount": "100"}` "cents" and dropped `GameID` as invented.
- **After:** per the embedded OpenAPI v2.0.0 (docs.dmarket.com/v1/swagger.html, 2026-11-30): `POST /marketplace-api/v1/user-targets/create` takes `{GameID (required), Targets[]}`; `Targets[].Amount` is quantity, `Price.Amount` is a number in USD ("0.5 is 50 cents"), filters go to `Attrs` (`floatPartValue`, `phase`, `paintSeed`). Skills state that the code omits `GameID` and that the test body does not follow the spec.
- **How:** owner block parsed the spec from the saved page, then exact-match edits; B1 checker and skills audit re-run.
- **Why:** units and required fields in skills must match the API, not a test fixture.
- **Verification:** B1 checker OK for 7 skills; `skills_audit.py`: 55 skills, no FM/IMPORT flags.

### 2026-11-30 — Rewrite 6 helper skills; remove simulate_target_matching (`5358773`)
- **Before:** `audit-trade` and `scan` called non-existent tools (`dmarket_api_balance`, `dmarket_api_price_history`, `dmarket_api_items`) and acted as trading/market commands; `calculate_target_metrics`, `rate_limit_analyzer`, `parse_cs2_attributes`, `mock_orderbook_generator` had no code references; `simulate_target_matching` described code that does not exist.
- **After:** six skills bound to real code and tests with `file:line`, development-only. `scan` is an offline read-only (`mode=ro`) data inspection with the no-peeking rule. **Ранее:** `simulate_target_matching` → удалено без замены в `5358773`.
- **How:** agent prompt B2 (proposals in /tmp, raw-evidence-auditor); owner block expanded bare `:N` refs to full paths and checked that each referenced line holds the named identifier.
- **Why:** skills are agent instructions for developing the bot.
- **Verification:** owner checker OK for 6 skills; `skills_audit.py`: 55 skills, no FM/IMPORT flags; live references to the removed skill = 0. Refactor findings (fee fallback 0.005, hardcoded 0.05 in filter.py:614, test commission 0.07) recorded, code unchanged.

### 2026-11-30 — Rewrite 7 DMarket API skills against current code (`53aefbe`)
- **Before:** the 11–14-line skills named fields absent from `src/` (`GameID`, `targetId`, `float_min`/`float_max`), an old path (`/price-aggregator/v1/aggregated-prices`), no units, no safety rules, and trading-command triggers ("выстави заявку", "check balance").
- **After:** each skill points to the client method, path, payload keys and price units with `file:line`; development-only triggers; a mandatory safety section. Noted: target methods (`batch_create_targets`, `batch_delete_targets`, `get_user_targets`) have no callers in `src/`; `usdAvailableToWithdraw` is logged only, the balance comes from `balance` (USD) or `usd` (cents).
- **How:** agent prompt B1 (proposals in /tmp, raw-evidence-auditor), owner block re-checked every reference and rewrote descriptions.
- **Why:** skills are agent instructions for developing the bot; invented fields lead to wrong code.
- **Verification:** owner checker: missing refs 0, forbidden names outside "Ранее"/"Справка" 0, trading triggers 0; `skills_audit.py`: 56 skills, no FM/IMPORT flags.

### 2026-11-30 — Remove dead skills, repoint references (`bbc982d`)
- **Before:** `deep-code-review` (MiMo runner: prompts dir missing, `openai` not installed, external API), `trading-agent` (OpenCode-era, competitor web search), `strategy-validate` (self-marked not working), empty `rust-build`/`rust-performance` dirs.
- **After:** **Ранее:** `strategy-validate` → заменено на `backtest-validation` в `bbc982d` (git-gate, skill-workflow-integrator). `deep-code-review`, `trading-agent` → удалено без замены в `bbc982d`; multi-agent review stays in `ultra-review-pipeline`. MiMo variables removed from `.env.example`.
- **How:** owner's block from skills audit sk0–sk2; exact-match edits; backup tar in `~/dmarket_audits/work/sk-a2/`.
- **Why:** skills must work against the current code; dead or external-API skills mislead the agent.
- **Verification:** `skills_audit.py`: 56 skills, no FM/IMPORT flags; live references to removed skills = 0; `bash -n` git-gate.sh.

### 2026-11-30 — Remove .opencode copy; banner SOUL.md and IDENTITY.md (`e707f35`)
- **Before:** `.opencode/**` (24 files from 2026-07-19: MiMo V2.5 Pro code-review runner, 15 reviewer prompts with stale facts such as "DMarket: 5% buy, 10% sell" and "10 req/s", a 1657-line deep-code-review SKILL.md); `SOUL.md` (v17.11 header, v16.0 footer) and `IDENTITY.md` (v14.9) read as current.
- **After:** **Ранее:** `.opencode` → удалено без замены в `e707f35` (no callers; the live copy is `.agents/skills/deep-code-review`, explicit request only). `SOUL.md` and `IDENTITY.md` carry "Историческая запись" banners; SOUL mechanisms were not checked against code. `.env.example` MiMo comment and `git-gate.sh:3` usage comment point to existing paths.
- **How:** owner's block; file list compared to an expected list; backup tar in `~/dmarket_audits/work/p5/`; `git rm` of exactly 24 files.
- **Why:** P5 owner decision; dead tooling and stale identity docs mislead agents.
- **Verification:** 24 deleted, 4 modified; banners removed 0 lines; `bash -n` on git-gate.sh.

### 2026-11-30 — Fix stale facts in agent rules, skills and working docs (`e505450`)
- **Before:** 16 lines in 10 files still described a flat 10 req/s DMarket limit, HMAC-SHA256 signing, a Rust parser/builder/signature path, Serde structs, and project hook scripts in `.agents/scripts/`.
- **After:** per-endpoint `EndpointRateLimiter` (`src/api/dmarket_api_client/rate_limiter.py:80`, introduced in `db23378`); Ed25519 via PyNaCl; Rust references marked removed in `7f2bc37`; `.agents/scripts` marked removed in `1010951` (hooks live in the global `~/.gemini/config/hooks.json`). `validate_batch_response` example replaced with `asyncio.to_thread(json.loads, ...)` — the function is absent from `src/`.
- **How:** found by the P6 scan of non-bannered Markdown; owner's block with exact-match edits; every "Ранее" token verified against `git show`.
- **Why:** rules and skills are loaded by the agent as current truth (GEMINI.md "Документация после изменений").
- **Verification:** diff +17/−16 in 10 files; `check_claims.py` CLAIMS_BAD=0. Not changed: code comment `src/analysis/algo_pack/sliding_window.py:11` (10 req/s), `.opencode/**` (P5), `.agents/skills/.deleted/**`.

### 2026-11-30 — Historical banners on 2 more documents (`11fb094`)
- **Before:** `docs/antigravity_hook_runner_bugreport_draft.md` (Antigravity 2.13.0, 2026-09-19) and `docs/tradebotcs2_demo_analysis.md` (2026-09-23) had no marker; they were outside the P4 criteria.
- **After:** both start with a "Историческая запись" banner. Bug report: `.agents/hooks.json` and `.agents/scripts` → removed in `1010951` (hooks now in the global `~/.gemini/config/hooks.json`); scripts named in the draft were renamed with `ag_` prefix in `41e3e89`. Demo analysis: `TradeBotCS2_Demo/` was never in git; oracle mentions refer to the third-party demo.
- **How:** owner's block; every "Ранее" token verified against `git show` before writing; banner prepended.
- **Why:** dated snapshots must not be read as current state (GEMINI.md "Документация после изменений").
- **Verification:** removed lines = 0 in both files; `check_claims.py` CLAIMS_BAD=0 on the real diff.

### 2026-11-30 — Historical banners on 45 Markdown documents (`8888964`)
- **Before:** 45 historical docs (docs/reports/*, dated docs/*_2026-*, ORACLE_*.md, docs/SESSION_LOG.md, DEAD_CODE_INTEGRATION_PLAN.md) had no marker; agents could read removed Rust/oracle facts as current.
- **After:** each starts with a "Историческая запись" banner: document date, add/last commit, pointer to `docs/ARCHITECTURE.md` (Current State) and `CHANGELOG.md`; 18 "Ранее" claims in 15 docs (removals in `2b8dcc0`, `7f2bc37`), the rest "не проверялись".
- **How:** agent prepared banners and manifest in /tmp (P4 part A, read-only); owner's block verified sha256, dates against `git log`, every claim token against `git show`, then prepended.
- **Why:** history is bannered, not deleted (GEMINI.md "Документация после изменений").
- **Verification:** removed lines = 0 in every file; `check_claims.py` on the real diff.

### 2026-11-29 — Restore historical STRATEGY_ROADMAP and docs/README bodies (`3aaf88d`)
- **Before:** `505e929` removed the v14.9/v17.3 strategy plan (213 lines) and the v14.9 docs overview (64 lines).
- **After:** both files keep the current-state sections on top and the old text verbatim from `fbc8663` under "Историческая версия документа" with a banner.
- **How:** owner's block appended `git show fbc8663:<file>` with headings demoted outside code fences.
- **Why:** historical plans are agent context (e.g. FEE_RATE 3% → 5% in v14.9 is the origin of the 5% fee); history is bannered, not deleted (GEMINI.md "Документация после изменений").
- **Verification:** removed lines vs `505e929` = 0 in both files; banner present once.

### 2026-11-29 — Refresh remaining working docs (`505e929`)
- **Before:** 15 working docs (docs/README.md, STRATEGY_ROADMAP, API_ANALYSIS, API_COMPLETE_REFERENCE, DATABASE_ANALYSIS, SECURITY.md ×2, REVIEW.md, TELEGRAM_BOT_API and others) described external oracles as live, flat 10 req/s limits, PostgreSQL, missing files (openapi.yaml, production.yaml, old tests) and an outdated Telegram command set; two external reference copies had no status.
- **After:** each doc has a status line and current facts with file:line; removed items are written as "Previously: X -> Y" or "removed without replacement in <hash>"; DMARKET_API_FULL_SPEC.md and STEAM_API_REFERENCE.md carry a banner "external copy, not updated".
- **How:** agent edits (md-e1) checked by check_claims.py and check_style.py; the owner's block added the EndpointRateLimiter origin (`db23378`).
- **Why:** docs must give agents current context (owner decision 2026-11-29).
- **Verification:** CLAIMS_BAD=0; banner files additions only; raw-evidence-auditor PASS; stop-criteria-guard PASS.

### 2026-11-29 — `walkthrough.md` required in `GEMINI.md` (`6173323`)
- **Before:** `GEMINI.md` named `task.md` and `implementation_plan.md` as conversation artifacts; `walkthrough.md` was optional and the agent often skipped it.
- **After:** section "Артефакты разговора" requires all three artifacts in the brain folder; `walkthrough.md` (steps, changed files, key `.out`, verdict excerpts, not-verified items) must exist before the final `*-DONE` line.
- **How:** new section after the rtk section in `GEMINI.md`.
- **Why:** agent forgot walkthroughs (md-d1 needed a follow-up request); owner decision 2026-11-29.
- **Verification:** `grep -n walkthrough GEMINI.md`.

### 2026-11-29 — Remove Rust skills and rust-auditor; refresh `.agents` skills (`ad9961b`)
- **Before:** `.agents` held `rust-build`, `rust-performance` and the `rust-auditor` subagent; 16 skills/agents described Rust/maturin/PyO3, external oracles as live, old endpoints (`/exchange/v1/market/items`, `low-fee-items` limiter key), `asyncpg` pools and `algo_pack.PairTrading`.
- **After:** the three Rust items are gone; skills describe DMarket-only data (`aggregated-prices`, `v2/offers`, `last-sales`), `GET /marketplace-api/v2/user/inventory`, limiter key `/exchange/v1/customized-fees`, `sqlite3`/`PriceHistoryDB`, archived `src/_archived/pair_trading.py`.
- **How:** proposals generated by the agent into /tmp (md-d1), checked by `check_d1.py`, applied by the owner's block with sha256 checks (edits and deletions).
- **Why:** Rust removed in `7f2bc37`; external oracles removed in `2b8dcc0` and x1–x5; skills must match current code (owner decision 2026-11-29).
- **Verification:** `check_d1.py` all zeros; `git grep rust-build|rust-performance|rust-auditor` empty outside CHANGELOG; raw-evidence-auditor PASS; stop-criteria-guard PASS.

### 2026-11-29 — Refresh agent instructions: AGENTS.md and GEMINI.md (`2040c3c`)
- **Before:** subsystem `AGENTS.md` files were mostly last updated 2026-09-05; several described removed code (Rust parser, `fair_price_calculator`, `settings_fsm.py`, PostgreSQL) and old endpoints; `GEMINI.md` routed commits to `rust-auditor` and listed Rust skills.
- **After:** root and 18 subsystem `AGENTS.md` list purpose, key files (file:symbol), invariants, recent changes with hashes, open roadmap items (B2..N5) and tests; `GEMINI.md` has the section "Документация после изменений" and rtk usage limits.
- **How:** proposals generated by the agent into /tmp (md-c1), checked by `check_proposed.py`, applied by the owner's block with sha256 checks against the manifest.
- **Why:** agents read these files first; they must reflect the current code (owner decision 2026-11-29).
- **Verification:** `check_proposed.py` refs_bad=0 hashes_bad=0 claims_bad=0 too_long=0 stale=0; raw-evidence-auditor PASS; stop-criteria-guard PASS.

### 2026-11-29 — Remove `CLAUDE.md` (`b3342ff`)
- **Before:** `CLAUDE.md` (138 lines, last changed in `db23378`, 2026-07-14) held RTK (Rust Token Killer) instructions for Claude Code: "always prefix commands with `rtk`", including `rtk cargo` commands.
- **After:** no `CLAUDE.md`; agent instructions live in `GEMINI.md` and `AGENTS.md`. `rtk` 0.43.0 stays installed at `~/.local/bin/rtk` (outside the repo).
- **How:** `git rm CLAUDE.md`.
- **Why:** Claude Code is not used on this repo (no `claude` binary, no `~/.claude`); OpenCode-family tools read `CLAUDE.md` only when `AGENTS.md` is absent; the "always prefix with rtk" rule conflicts with raw-output evidence because rtk filters output (owner decision).
- **Verification:** `git ls-files CLAUDE.md` is empty; `rtk --version` prints 0.43.0.

### 2026-11-28 — Remove dead Rust extension (`7f2bc37`, `3a1174d`)
- **Before:** Unused Rust crate (`src/rust_core`, `rust_core_src`), `maturin` build step in `Dockerfile`, and Rust fallback comments in `core.py`/`market.py`.
- **After:** Pure-Python Ed25519 signing via PyNaCl (`src/api/dmarket_api_client/core.py:SigningKey`) and Python JSON parsing (`src/api/dmarket_parser.py:parse_aggregated_prices` with `orjson` when installed).
- **How:** Deleted `src/rust_core/` (including 110 tracked build artifacts) and `rust_core_src/`, removed Rust build stage from `Dockerfile` and `maturin`/`pyo3-binconfig` from `requirements.in`/`requirements.txt`, updated `core.py`, `dmarket_parser.py`, `market.py`, docs, and added `tests/unit/test_rs2_no_rust.py` (`3a1174d` cleaned remaining stale Rust comments).
- **Why:** Evaluation (`rs1`) showed loop CPU was 0.19–1.75% of limiter wait time, Rust signing was slower than PyNaCl (39.96 vs 25.27 µs), Rust parser diverged from Python on `<>$` in item titles, `pyo3 0.23` did not support Python 3.14, and Docker build failed on `.cargo/config.toml` linker `/tmp/zig-cc.sh`.
- **Verification:** `tests/unit/test_rs2_no_rust.py`, `tests/unit/test_units_call_sites.py`; full suite 1912 passed, `podman` builder `rc=0`, 3/3 mutants killed.

### 2026-11-28 — Agent workflow and hygiene rules in `GEMINI.md` (`6ffbe8b`, `1b5dfe5`)
- **Before:** Ambiguity on where to store temporary files, `task.md`/`implementation_plan.md` artifacts, retry limits, and test-weakening rules.
- **After:** Explicit rules in `GEMINI.md`: new repo files only when named, scratch files in `/tmp/agent_evals/`, `task.md`/`implementation_plan.md` in Antigravity brain folder, max 3 fix attempts per error, and no test skipping/weakening.
- **How:** Updated `GEMINI.md` (`+7` lines in `6ffbe8b`, artifact path clarification in `1b5dfe5`).
- **Why:** Prevent repository clutter, scope creep, and silent test degradation during autonomous agent runs.
- **Verification:** Policy review in `GEMINI.md`.

### 2026-11-28 — Customized-fees schedule parser and limiter key (`26f4843`)
- **Before:** Limiter used stale key `/marketplace-api/v1/low-fee-items`; `market.py` fetched `/exchange/v1/customized-fees` with `limit=100` and no `offset` pagination.
- **After:** `src/utils/fee_schedule.py:FeeSchedule` and `parse_customized_fees()` parse `defaultFee` and `reducedFees` tiers; `src/api/dmarket_api_client/market.py:get_customized_fees_all()` paginates via `offset`; limiter key updated to `/exchange/v1/customized-fees` (limit `6` RPS) in `rate_limiter.py:94` and `core.py:150`. Trading decisions still use `Config.FEE_RATE=0.05` (`F1.2` observe-only).
- **How:** Added `src/utils/fee_schedule.py`, `get_customized_fees_all()` in `market.py`, updated limiter dicts in `rate_limiter.py` and `core.py`, added fixture `tests/fixtures/dmarket_customized_fees_sample.json`.
- **Why:** Observe live DMarket customized-fees schedule (`defaultFee` 10%, `reducedFees` 2% on listed titles, changing daily) before any backtest-gated switch (`F1.3`), and align limiter key with the live endpoint (`B9`).
- **Verification:** `tests/unit/test_f12_fee_schedule.py` (8 new + 1 characterization test), 5/5 mutants killed, full suite 1907 passed.

### 2026-11-27 — `tradable=False` no longer means `trade_protected` (`7fdcd1f`)
- **Before:** `get_user_inventory_detailed()` marked items as `trade_protected` whenever `attributes.tradable` was `False`, even with epoch/null `unlockDate` and no `revertPendingUntil`, causing `FinalizationTime=0.0` and permanent listing blocks in `_skip_if_locked`.
- **After:** `trade_protected` is derived only from a future `unlockDate` or `revertPendingUntil` (`src/api/dmarket_api_client/account.py`); other non-reverted/non-sold items are `active`.
- **How:** Updated lock-status derivation in `src/api/dmarket_api_client/account.py` (`+3/-1` lines).
- **Why:** Per DMarket spec, `tradable` indicates Steam tradeability rather than DMarket Trade Protection (live `v2/offers` includes listed items with `tradable=False`).
- **Verification:** `tests/unit/test_sel5_inventory_v2.py` (T6, T7), mutant `sel6:is-locked` killed, full suite 1898 passed.

### 2026-11-27 — Migrate `get_user_inventory_detailed` to `v2 user/inventory` (`08867f7`, `4814c1a`)
- **Before:** `get_user_inventory_detailed()` called `GET /exchange/v1/user-inventory`, which returned `404` and broke phantom/revert/trade-protection sync in `inventory.py`.
- **After:** `get_user_inventory_detailed()` queries `GET /marketplace-api/v2/user/inventory` with cursor pagination (`src/api/dmarket_api_client/account.py:165-178`) and normalizes responses to the expected structure.
- **How:** Rewrote `get_user_inventory_detailed()` in `src/api/dmarket_api_client/account.py`, updated `src/api/dmarket_api_client/AGENTS.md` (`4814c1a`), and added live-masked fixture `tests/fixtures/dmarket_v2_user_inventory_sample.json`.
- **Why:** `/exchange/v1/user-inventory` was removed from DMarket API (`404`), silently disabling live inventory reconciliation.
- **Verification:** `tests/unit/test_sel5_inventory_v2.py` (5 tests), 4/4 mutants killed, full suite 1896 passed.

### 2026-11-27 — Single-flight guard for `/sell_item` confirm (`59ac46a`)
- **Before:** Two rapid taps on the "Sell" confirmation button could both pass the `idle` check and list the same asset twice in live mode.
- **After:** `execute_sell_item()` wraps `_execute_sell_item_once()` with an atomic in-flight row-ID guard returning `reason="in_progress"` on duplicate callbacks (`src/telegram/control_bot/commands/sell_item.py`).
- **How:** Added in-flight tracking set with `try/finally` release in `src/telegram/control_bot/commands/sell_item.py`.
- **Why:** Prevent duplicate live sell listings from double-tapped Telegram inline buttons.
- **Verification:** `tests/unit/test_sel3_sell_paths.py` (T10, T11), 3/3 mutants killed.

### 2026-11-27 — `/sell_item`, honest `/liquidate`, exclusive-safe `/sell`, `/help` cleanup (`3b9ed83`)
- **Before:** `/sell` did not skip `exclusive` items; `/liquidate` fell back to `buy_price * 0.95` when `_current_agg_prices` was absent; `/help` referenced non-existent `/set`; no single-item manual sell command existed.
- **After:** Added `/sell_item` (`src/telegram/control_bot/commands/sell_item.py`); `ResalePipeline.sell_inventory_items()` skips `exclusive`; `emergency_liquidate_all()` (`src/core/target_sniping/position_guard.py`) fetches fresh DMarket `best_bid` and skips items without a bid instead of `×0.95`; `/help` drops `/set` and lists `/sell_item`.
- **How:** Added `sell_item.py`, updated `resale_pipeline.py`, `position_guard.py`, `callback_data.py`, `commands/__init__.py`, `commands/control.py`, `commands/lifecycle.py`, and `lifecycle.py`.
- **Why:** Protect `exclusive` (keep-forever) items from accidental bulk sale, ensure `/liquidate` uses real market bids, and align `/help` with actual commands.
- **Verification:** `tests/unit/test_sel3_sell_paths.py` (9 tests), `tests/unit/test_telegram_control.py`, 8/8 mutants killed, full suite 1889 passed.

### 2026-11-27 — Stop-loss and take-profit skip `exclusive` items (`b852a87`)
- **Before:** `check_stop_losses()` and `check_take_profits()` in `position_guard.py` could auto-sell `exclusive=1` (keep-forever) items at plain `best_bid`.
- **After:** Both `check_stop_losses()` and `check_take_profits()` skip rows with `exclusive` set (`src/core/target_sniping/position_guard.py`).
- **How:** Added `exclusive` guard in both loops in `src/core/target_sniping/position_guard.py` (`+4` lines).
- **Why:** Prevent rare/sticker-valued items marked `exclusive` from being liquidated as plain copies.
- **Verification:** `tests/unit/test_position_guard.py` (`TestExclusiveNotAutoSold`), 3/3 mutants killed.

### 2026-11-27 — Select `strategy` and `exclusive` in `get_virtual_inventory` (`5b34914`)
- **Before:** `get_virtual_inventory()` omitted `strategy` and `exclusive` columns from its `SELECT`, hiding keep-forever flags from `resale.py`, `formatters.py`, and `position_guard.py`.
- **After:** `get_virtual_inventory()` selects `strategy` and `exclusive` (`src/db/price_history/inventory.py`).
- **How:** Updated SQL `SELECT` in `src/db/price_history/inventory.py` (`+2/-1` lines).
- **Why:** Expose persisted `exclusive` and `strategy` columns to downstream inventory consumers.
- **Verification:** `tests/unit/test_row_dict_contract.py` (2 SQLite contract tests), 4/4 mutants killed.

### 2026-11-26 — `get_virtual_inventory` returns `dict` instead of `sqlite3.Row` (`f0fd199`)
- **Before:** `get_virtual_inventory()` returned `sqlite3.Row` objects without `.get()`, crashing `check_stop_losses()`, `cycle_orchestrator._stage_postprocess()`, `cmd_liquidate`, and `_sync_inventory_statuses`.
- **After:** `get_virtual_inventory()` returns `list[dict]` (`src/db/price_history/inventory.py`), restoring stop-loss checks, inventory equity calculation, and `/liquidate`.
- **How:** Converted returned rows with `dict(r)` in `src/db/price_history/inventory.py` (`+4/-2` lines).
- **Why:** Callers relied on `.get()` while unit tests mocked dicts, masking the `AttributeError` in production SQLite runs.
- **Verification:** `tests/unit/test_row_dict_contract.py` (4 SQLite tests), 4/4 mutants killed, full suite 1876 passed.

### 2026-11-26 — Preserve parentheses in signed URLs and `params=` guard (`080bc78`, `0dc6884`)
- **Before:** `_prepare_request_params()` and `market.get_market_items_v2()` stripped `(` and `)` from titles (breaking queries like `"AK-47 | Redline (Field-Tested)"`) because `yarl` re-quoted `%28/%29` and invalidated signatures.
- **After:** Parentheses are preserved; requests use `yarl.URL(url, encoded=True)` so the wire query matches the signed string (`src/api/dmarket_api_client/core.py`, `market.py`), guarded by a test ensuring `_request_once` passes no `params=` to `session.request` (`0dc6884`).
- **How:** Updated URL construction in `core.py` and `market.py` (`080bc78`); added `params=` guard assertion in `tests/unit/test_signing_parens.py` (`0dc6884`).
- **Why:** Stripping parentheses caused `last-sales` to return 0 sales for wear-titled items (live check: 20 sales HTTP 200 after fix).
- **Verification:** `tests/unit/test_signing_parens.py` (14 tests), 4/4 mutants killed, full suite 1883 passed.

### 2026-11-26 — Remove remaining external-marketplace code, config, and secrets (`cb70b75`, `aca4e9e`, `7664393`, `d7de137`, `36de495`)
- **Before:** Leftover external-marketplace code (`get_waxpeer_api`, `OracleResult`), Waxpeer/`ORACLE_*` keys in `.env.example`, `Config` fields (`MARKETCSGO_API_KEY`, `WAXPEER_API_KEY`, `CSFLOAT_API_KEY`, `STEAM_API_KEY`), broken `scripts/telegram_chain_test.py`, and `SecurityAuditor` CSFloat/Waxpeer patterns.
- **After:** DMarket-only `Config`, `.env.example`, `SecurityAuditor`, and comments referencing DMarket `aggregated-prices` instead of `MultiSourceOracle`/`CSFloat`/`Steam`.
- **How:** Removed dead functions/mocks/configs in `src/core/app_initialization.py`, `src/models/market.py`, `src/models/protocols.py`, `src/core/target_sniping/filter.py`, `src/core/target_sniping/scheduler.py`, `src/core/resale_pipeline.py`, `src/analytics/stickers_evaluator.py`, `src/analysis/algo_pack/event_driven.py` (`cb70b75`), `scripts/telegram_chain_test.py` (`aca4e9e`), `src/config.py` and `src/models/AGENTS.md` (`7664393`, `36de495`), `src/risk/security_auditor.py` (`d7de137`), and tests in `tests/core/test_core_initialization.py`, `tests/fixtures/__init__.py`, `tests/fixtures/mock_responses.py`, `tests/unit/test_market_models.py`, `tests/unit/test_strategies.py`, `tests/risk/test_security_auditor.py`.
- **Why:** Strategy narrowed exclusively to DMarket-internal OBI/OFI trading (owner decision).
- **Verification:** AST compare 14/14 OK (`cb70b75`), `Config` loads with `extra="ignore"`, `ruff` OK, full suite 1872 passed.

### 2026-11-25 — Single wait on HTTP 429 (`e2d22db`)
- **Before:** On HTTP 429, `_handle_response_error()` slept adaptive backoff and `tenacity` waited `RETRY_WAIT` (2–10s) a second time before retrying.
- **After:** `make_request()` uses `_retry_wait`, returning `0` wait for HTTP 429 and `RETRY_WAIT` for other retryable errors (`src/api/dmarket_api_client/core.py`).
- **How:** Added `_retry_wait` helper in `src/api/dmarket_api_client/core.py` (`+9/-1` lines).
- **Why:** Eliminate redundant double-sleeping on 429 rate-limit responses.
- **Verification:** `tests/unit/test_retry_wait_429.py` (6 tests), 3/3 mutants killed, full suite 1869 passed.

### 2026-11-25 — Parse DMarket JSON error body (`dm_code`, `dm_message`) (`ffba51b`)
- **Before:** HTTP error responses raised plain `aiohttp.ClientResponseError` without structured DMarket error fields.
- **After:** `_handle_response_error()` raises `DMarketResponseError` (subclass of `ClientResponseError`) with `dm_code`, `dm_message`, and `dm_body` parsed from JSON (`src/api/dmarket_api_client/exceptions.py`, `core.py`).
- **How:** Added `DMarketResponseError` in `exceptions.py` and JSON body parsing in `core.py`.
- **Why:** Surface structured DMarket error codes/messages to callers while keeping `isinstance(..., ClientResponseError)` compatibility.
- **Verification:** `tests/unit/test_api_error_body.py` (6 tests), 6/6 mutants killed, full suite 1863 passed.

### 2026-11-24 — Explicit cents/USD unit conversion helpers (`51f41a7`, `09c6621`, `415428e`, `bb0bdc6`, `a588dfa`)
- **Before:** Inline `/ 100.0` and `int(round(* 100))` conversions were scattered across API parsers and `target_sniping`.
- **After:** `cents_to_usd()` and `usd_to_cents()` in `src/utils/units.py` centralize cents/USD conversion across `dmarket_parser.py`, `account.py`, `offers.py`, `market.py`, `models/market.py`, and `target_sniping` (`execution.py`, `filter.py`, `ranking.py`, `scanner.py`).
- **How:** Added `src/utils/units.py` (`51f41a7`), migrated API layer (`09c6621`) and `target_sniping` (`bb0bdc6`), added call-site and `offers-buy` amount tests (`415428e`, `a588dfa`).
- **Why:** Make cents vs. USD boundaries explicit across DMarket endpoints and trading logic (`Ф1.1`).
- **Verification:** `tests/unit/test_units.py` (33 tests), `tests/unit/test_units_call_sites.py`, `tests/unit/test_filter_buy_offer_amount.py`; full suite 1850–1855 passed.

### 2026-10-08 — OBI/OFI snapshot collector v1.2 & 6-week DRY_RUN test (`f7a746e`, `10dbb2c`, `1e7e8da`)
- **Before:** No standalone fixed-cadence collector for `POST /marketplace-api/v1/aggregated-prices` snapshots.
- **After:** `src/collector/obi_collector.py` (`VERSION = "1.2"`) polls 300 titles (`src/collector/titles_v1.txt`) every 300s via `.github/workflows/obi-data-collection.yml` and exports to the `data` branch (`src/collector/export_data.sh`; code commit `1e7e8da` tagged `collect-v1`). 6-week DRY_RUN test ran 2026-10-08 to ~2026-11-19.
- **How:** Added `src/collector/obi_collector.py`, `titles_v1.txt`, `export_data.sh`, and `1e7e8da` metadata fix.
- **Why:** Collect clean order-book snapshots to test OBI/OFI predictive power; outcome: no economically significant signal found (owner decision, not verified in repo).
- **Verification:** `tests/unit/test_obi_collector.py`, `tests/unit/test_export_data_sh.py`.

### 2026-08-05 — Archive oracle modules and clean dead oracle code (`8e793a9`, `090fc78`, `2b8dcc0`)
- **Before:** Cross-market/oracle modules (`csfloat_oracle.py`, `market_csgo_oracle.py`, `multi_source_oracle.py`, `oracle_factory.py`, `rust_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py`), P0 `if not ctx.oracle: return` gate blocking cycles, and `ORACLE_*` config/metrics/circuit-breaker fields.
- **After:** External oracle modules removed (`2b8dcc0`), pipeline gate `if not ctx.oracle: return` removed, and `filter.py`, `resale_prod.py`, `resale_pipeline.py` switched to DMarket-only pricing (`agg_prices`, `_current_agg_prices`, `POST /marketplace-api/v1/aggregated-prices`).
- **How:** Archived 7 oracle files to `src/_archived/oracles/` (`8e793a9`), removed dead `ORACLE_*` config/metrics/handlers in `src/config.py`, `src/risk/circuit_breaker_manager.py`, `src/risk/incident_manager.py`, `src/telegram_reporter.py`, `src/utils/health_server.py` (`090fc78`), and deleted `multi_source_oracle.py`, `csfloat_oracle.py`, `market_csgo_oracle.py`, `oracle_factory.py`, `rust_oracle.py`, `steam_oracle.py`, `waxpeer_oracle.py` plus oracle caches/guards across `src/core/resale_pipeline.py`, `src/core/target_sniping/core.py`, `cycle_orchestrator.py`, `execution.py`, `filter.py`, `position_guard.py`, `resale_dry.py`, `resale_prod.py`, `scheduler.py`, `validations.py`, `src/inventory_manager.py` (`2b8dcc0`).
- **Why:** Unblock pipeline after 19h outage from `ctx.oracle` gate and remove dead external-oracle code (owner decision).
- **Verification:** `tests/test_trading_config.py`, `tests/unit/test_filter.py`, `tests/unit/test_resale_pipeline.py`, `tests/unit/test_cycle_orchestrator.py` (88/88 passed on `8e793a9`, 190 on `090fc78`, 177 on `2b8dcc0`).

## [18.0] - 2026-08-01

### Added — OBI Demand Strategy (v17.0–v17.11)
- `src/core/target_sniping/demand_strategy.py`: Order Book Imbalance demand-based strategy
  - Normalized OBI: `(bid-ask)/(bid+ask)` in [-1,1] (Cont et al. 2014)
  - OFI momentum: change in OBI between cycles
  - Z-score calibration: adaptive thresholds per-item
  - EWMA smoothing: alpha=0.3 on OBI
  - OBI history cache: 20 observations per item
  - Decision logging to decision_logs table
- `src/core/target_sniping/demand_strategy.py`: Adaptive thresholds by price segment
  - <$2: min Q=1.5, min vol=3, max hold=10d
  - $2-10: min Q=2.0, min vol=5, max hold=7d
  - >$10: min Q=2.5, min vol=10, max hold=5d
- `src/core/target_sniping/demand_strategy.py`: Peak avoidance (median + trend check)
- `src/core/target_sniping/demand_strategy.py`: Spread entropy filter (hard >20%, soft >10%)
- `src/core/target_sniping/demand_strategy.py`: PVC trend multiplier (+20%/-20%)
- `src/core/target_sniping/demand_strategy.py`: Demand expansion from agg_prices

### Added — Dynamic Stop-Loss (v17.2)
- `src/core/target_sniping/position_guard.py`: Instant stop (>5% drop in 24h)
- `src/core/target_sniping/position_guard.py`: Dynamic hold (EWMA volatility → 2-6 days)

### Added — Algorithm Integration (v17.7)
- `src/core/target_sniping/filter.py`: Kelly + OFI boost (position size from momentum)
- `src/analysis/algo_pack/garch.py`: GARCH + PVC (volatility adjustment)
- `src/analysis/algo_pack/hmm_regime.py`: HMM + VPIN (regime shift on toxic flow)
- `src/analysis/algo_pack/hawkes.py`: Hawkes + Spread Entropy (intensity adjustment)

### Added — API Endpoints (v17.10)
- `src/api/dmarket_api_client/market.py`: `get_targets_by_title()` — direct demand signal
- `src/api/dmarket_api_client/core.py`: JWT mechanism (removed in v18 cleanup)

### Added — Configuration
- `src/config.py`: DEMAND_STRATEGY_ENABLED, DEMAND_MAX_HOLD_DAYS, DEMAND_ADAPTIVE_THRESHOLDS
- `src/config.py`: ORACLE_ENABLED_FOR_DEMAND, AGE_FILTER_ENABLED, AGE_FILTER_HOURS
- `src/config.py`: DYNAMIC_LIQUIDITY_ENABLED, SPREAD_ENTROPY_ENABLED, PVC_ENABLED
- `src/config.py`: OFI_KELLY_BOOST, GARCH_PVC_ENABLED, HMM_VPIN_ENABLED, HAWKES_ENTROPY_ENABLED

### Added — Database
- `src/db/price_history/core.py`: strategy, demand_ratio, obi_score, hold_days columns
- `src/db/price_history/inventory.py`: update_demand_metrics() method

### Added — Telegram
- `src/telegram/control_bot/formatters.py`: Demand metrics in inventory summary (Q, OBI, hold_days)

### Added — Tests
- `tests/unit/test_demand_strategy.py`: 19 tests (v17.0)
- `tests/unit/test_demand_strategy_v17.py`: 31 tests (v17.7)

### Added — Documentation
- `docs/ARCHITECTURE.md`: Signal sources v18, reachability table
- `README.md`: OBI strategy description, adaptive thresholds, monitoring guide

### Fixed
- `src/core/target_sniping/position_guard.py`: price_db UnboundLocalError (redundant import)
- `src/core/target_sniping/demand_strategy.py`: log_decision TypeError (wrong arg count)
- `src/core/target_sniping/core.py`: Early return preventing demand expansion (v17.11)
- `src/core/target_sniping/cycle_orchestrator.py`: V2 title parsing, balance passing

### Removed
- JWT mechanism (62 lines): _jwt_token, _jwt_expires_at, _refresh_jwt(), Authorization header
- JWT config: JWT_ENABLED, JWT_REFRESH_INTERVAL
- 30 old report files
- 12 old test files (sandbox, dry_run, v13, v14)

### Deprecated
- Oracle-based strategies: has_oracle_discount, has_cross_market, has_dmarket_underpriced
- multi_source_oracle: stays None (demand uses only DMarket data)

## [16.2] - 2026-07-22

### Fixed — Security & Financial Safety Audit (3 rounds, 13 files)

**Financial Safety Fixes (P1):**
- `steam_oracle.py`: `resp.json()` moved inside `async with` context manager (was reading from closed connection)
- `fair_price_calculator.py`: Outlier removal now handles both min AND max outliers independently (was only removing one)
- `fair_price_calculator.py`: `outlier_removed` now tracks both removed sources via comma-separated string
- `filter.py`, `filter_evaluator.py`, `almgren_chriss.py`, `twap.py`, `dmarket/targets.py`: `int(round(price * 100))` instead of `int(price * 100)` (prevents systematic truncation loss up to 0.99¢ per trade)
- `filter.py`: Added guard blocking oracle-dependent strategies when ALL oracles are unavailable (NOV-2)
- `execution.py`: Added oracle price re-check before buy execution — cancels trade if oracle drift >10% or fair price dropped below profitability threshold (NOV-3)

**Idempotency Fix (P2):**
- `targets.py`, `offers.py`: Deterministic idempotency key `{item_id}_{sha256(item_id+price_cents)}` instead of timestamp-based key (prevents duplicate orders on retry)

**Code Quality (P2):**
- `position_guard.py`: Added `import time` — replaced `__import__("time").time()` with `time.time()`

**Infrastructure:**
- Updated semgrep MCP config from deprecated `uvx semgrep-mcp` to `semgrep mcp`
- Removed youtube-transcript MCP server (unused)
- Added AGENTS.md sections: trading architecture, MCP server status, MimoCode limitations, audit status

### Architecture — Dead Code Cleanup (v16.2)

**Archived to `trash/dead_code_2026_07_22/`:**
- `src/dmarket/dmarket_api.py` — Legacy DMarketAPI client (httpx-based). Replaced by `src/api/dmarket_api_client/` (aiohttp-based). Zero imports in production code; only used by 3 now-archived integration tests.
- `src/dmarket/targets.py` — Legacy target management. Zero imports.
- `src/core/limit_orders.py` — Limit order mixin. Never called from main loop (0 imports in `src/`). Target-based buying was never integrated into the trading pipeline.
- `src/strategies/canary_mode.py` — Legacy A/B testing. Zero imports. Replaced by Thompson Sampling.
- `src/strategies/almgren_chriss.py` — Almgren-Chriss executor. Zero imports in production (unused standalone; `TWAPExecutor` in `twap.py` is used instead).
- `src/analytics/knowledge_base.py` — Zero imports.
- `src/utils/retry_decorator.py` — Zero imports.
- `tests/integration/test_targets_edge_cases.py` — Tested legacy target workflow.
- `tests/integration/test_dmarket_api_integration.py` — Tested legacy DMarketAPI client.
- `tests/integration/test_integration_edge_cases.py` — Tested legacy DMarketAPI edge cases.
- `tests/unit/test_limit_orders.py` — Tested limit_orders.py.

**Removed from production code:**
- `position_guard.py`: Removed `check_stale_targets()` method (0 callers) and `TIME_STOP_ENABLED`/`TIME_STOP_MINUTES` constants.
- `tests/sandbox_comprehensive/test_pipeline.py`: Removed `_LimitOrderMixin` import and cross-market target simulation block.

**Removed directories:**
- `src/dmarket/` — Entirely removed (was legacy API client + 5 empty zombie subdirectories).

**NOT touched (still active):**
- `src/api/dmarket_api_client/targets.py` — `get_user_targets()` used by Telegram control bot.
- `src/db/profit_tracker.py` — Used by `tests/unit/test_db_risk_extended.py`.
- `src/utils/database.py` — Used by `tests/integration/conftest.py`.

**Key finding:** Target-based buying (limit orders via `create_targets`/`delete_targets`) was never integrated into the main trading loop. The bot operates exclusively via instant-buy (`buy_items()` / `PATCH /exchange/v1/offers-buy`) since v12.3.

See `ANALYSIS_STAGE4.md` for full details and revalidation results.

## [16.1] - 2026-07-19

### Fixed — Ultra Code Review (48 agent runs, ~180 bugs)

**Pipeline-Breaking Fixes:**
- `cycle_orchestrator.py`: Fixed method name `_fetch_float_phase_listings` → `_fetch_float_filtered_listings`
- `cycle_orchestrator.py`: Fixed `action=="buy"` check → `buy_offer` key check (items now reach execution)
- `cycle_orchestrator.py`: Ranking return value now captured and applied for evaluation ordering
- `cycle_orchestrator.py`: Added missing `oracle` + `current_balance` params to `_eval` call

**Financial Safety Fixes:**
- `position_guard.py`: Stop-loss/take-profit now include sell-side fees in calculation
- `limit_orders.py`: Fixed `int()` → `round()` for price cents (prevents off-by-one cent loss)
- `limit_orders.py`: Fixed `os.getenv("DRY_RUN")` → `Config.DRY_RUN` (prevents bypass)
- `resale_prod.py`: Margin check now includes `FEE_RATE + WITHDRAWAL_FEE_RATE`
- `execution.py`: Equity failure log level raised from debug to warning

**Async/DB Safety Fixes:**
- `daily_briefing.py`: Wrapped 3 sync DB calls in `await price_db.run_in_thread()`
- `scheduler.py`: Added try/except around `run_cycle` (prevents single error from killing bot)
- `app_notifications.py`: Implemented `handle_critical_shutdown` (was a no-op)

**Algorithm Fixes:**
- `info_theory.py`: Fixed population std → sample std (Bessel correction) for ApEn
- `info_theory.py`: Fixed division by zero guard `n < m + 2` → `n < m + 3`
- `info_theory.py`: Fixed asymmetric c_m==0 handling in ApEn

### Architecture Findings (documented, not fixed)
- 59 `Any` type annotations in `core/` mixins
- `filter.py` god module (694 lines)
- 100+ bare `except Exception` blocks
- `composite_buy_score` has 18 positional parameters
- `resale.py` and `limit_orders.py` have 0% test coverage

## [16.0] - 2026-07-17

### Added
- **GARCH(1,1) Volatility Forecasting** (`src/analysis/algo_pack/garch.py`)
  - Replaces EWMA for items with >30 observations
  - Better volatility clustering detection
  - Data-driven persistence estimation (not hardcoded 0.85)
  - Annualization uses sqrt(365) for 24/7 CS2 market

- **Ornstein-Uhlenbeck Mean-Reversion** (`src/analysis/algo_pack/ou_process.py`)
  - Z-score based entry/exit for mean-reverting items
  - Entry at Z < -1.5σ, stop-loss at Z < -3σ
  - Half-life estimation for optimal hold period
  - Proper stop-loss check order (stop checked before entry)

- **HMM Regime Detection (4-state)** (`src/analysis/algo_pack/hmm_regime.py`)
  - CRISIS/BEAR/RECOVERY/BULL states
  - Baum-Welch calibration + online Viterbi decoding
  - CRISIS hard gate blocks all buys (composite_score=0.0)
  - Regime-specific Kelly and position size multipliers
  - math.sqrt guard for negative variance (float precision)

- **Event-Driven Strategy** (`src/analysis/algo_pack/event_driven.py`)
  - CS2 Major tournament calendar
  - Steam Sale awareness
  - Seasonal monthly/weekday patterns
  - Pre-event accumulation signals
  - Proper past-event filtering

- **Pair Trading** (`src/analysis/algo_pack/pair_trading.py`)
  - Cointegration test (Engle-Granger)
  - Z-score spread trading
  - Stop-loss for long_spread positions
  - No short selling (DMarket limitation)

- **Information Theory** (`src/analysis/algo_pack/info_theory.py`)
  - Shannon Entropy for regime detection
  - Approximate Entropy for predictability
  - Mutual Information for signal quality

- **12-Agent Ultra Code Review** (`.opencode/skills/deep-code-review/`)
  - Expanded from 6 to 12 parallel reviewer agents
  - Added: Async Safety, Database Safety, API Safety, Config Safety, Error Recovery, DRY Violations
  - Goal file for easy triggering (`.opencode/goals/code-review-ultra.md`)

- **New Config Parameters** (`src/config.py`)
  - `VOLATILITY_METHOD=garch` (default)
  - `OU_ENABLED`, `OU_ENTRY_Z_SCORE`, `OU_STOP_Z_SCORE`
  - `EVENT_DRIVEN_ENABLED`, `EVENT_PROXIMITY_WEIGHT`, `SEASONAL_WEIGHT`
  - `HMM_ENABLED`, `HMM_MIN_OBSERVATIONS`
  - `PAIR_TRADING_ENABLED`, `PAIR_MIN_CORRELATION`
  - `INFO_THEORY_ENABLED`, `INFO_THEORY_BINS`
  - `EVENT_ACCUMULATE_MULTIPLIER`

### Changed
- **Composite Score** expanded from 15 to 20 components
  - Added: `event` (seasonal/event proximity), `hmm` (regime detection)
  - CRISIS hard gate returns score=0.0 immediately
- **Volatility estimation** now uses GARCH as primary, EWMA as fallback
- **Annualization** consistently uses sqrt(365) instead of sqrt(252) for 24/7 market
- **Price-to-cents** uses `round()` instead of `int()` to prevent systematic underpayment
- **Position sizing** returns 0 when balance <= 0 or item_price <= 0

### Fixed
- HMM update now uses log_return instead of raw percentage
- get_upcoming_events properly excludes past events
- OU stop-loss check order (stop checked before entry)
- Pair trading stop_loss for long_spread positions
- _stage_assemble now captures and returns composite_score
- Filter.py legacy path uses round() instead of int()
- GARCH persistence estimated from data instead of hardcoded 0.85
- Fire-and-forget create_task now stores reference in _pending_tasks
- **Ultra Code Review (19.07.2026):** 9 bugs fixed across 6 files
  - `execution.py`: equity_now["available"] outside isinstance check (TypeError crash)
  - `execution.py`: item_data['best_bid'] without .get() (KeyError)
  - `resale_prod.py`: 2x unheld asyncio.create_task (GC risk, silent exception loss)
  - `autonomous_scanner.py`: unheld asyncio.create_task (Telegram alert GC'd)
  - `position_guard.py`: redundant dict(item) conversion
  - `resale_dry.py`: unheld asyncio.create_task (sell notification GC'd)
  - `workflow/chains.py`: unheld asyncio.create_task (enqueue task GC'd)
  - `core.py`: ctx.current_balance accessed before ctx populated in except block

## [15.9] - 2026-07-16

### Added
- Hawkes Process for frenzy detection
- Bollinger Bands (squeeze + %B)
- DEMA/TEMA/MACD crossovers
- Hurst Exponent regime detection
- Composite score with 15 components

## [15.8] - 2026-07-15

### Added
- Ternary Search sell optimizer
- LIS trend strength
- EWMA + Dual Volatility
- Sliding Window Min/Max
- Markov Regime Detector
- Bayesian Stats + Kelly
- Binary Search spread optimizer
