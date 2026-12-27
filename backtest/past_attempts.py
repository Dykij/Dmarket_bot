"""Earlier runs of a strategy or a signal on real market data, printed next to every new result.

Whoever tried many variants finds a good one by chance, so the reader has to know how many there were.
Confirmed: a log, a manifest or an output file shows that the run reached its end. A tag or a written
conclusion without such a file is not a confirmation. Runs on synthetic data are not listed.
Four runs are confirmed by the owner: their reports are in the owner's project documents (_OWNER).
Add a line here after each new run on real data.

Sources outside this repository: claude-workspace/ and dmarket_audits/ lie next to it on the owner's machine.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

NOTE = (
    "The correction for multiple checks does not count these attempts. "
    "One line may hold several variants, or a pair before and after a change. "
    "The list starts on 2026-10-07: earlier runs were not looked for."
)

_FIRST = "snapshots ed8c5f6d (2026-10-08 to 2026-11-19, collector 1.2)"
_BOT_LOG = "decision log of the bot (data/dmarket_state.db)"
_SNAPS = "snapshots 2026-10-08 to 2026-11-21 (collector 1.2)"
_OWNER = "the owner's project documents, may be absent on Deck: research/"
_CAL = f"cal, the first 3 weeks of {_FIRST}"
_SALES = f"{_SNAPS} and 62345 last-sales trades"


@dataclass(frozen=True)
class Attempt:
    name: str
    date: str
    dataset: str
    tested: str
    source: str
    confirmed: bool


ATTEMPTS: tuple[Attempt, ...] = (
    Attempt("event study p97", "2026-10-07", _BOT_LOG,
            "growth of the ask 20 hours to 3 days after a decision, by OBI and demand ratio",
            "dmarket_audits/archive/2026-10-06/perm/p97.user.out", True),
    Attempt("event study p99 and its bootstrap p100", "2026-10-07", _BOT_LOG,
            "the same for all scans, with resale at the ask and at the bid after a 5.5% fee",
            "dmarket_audits/archive/2026-10-06/perm/p99.user.out, p100.user.out", True),
    Attempt("final analysis of the 6-week test", "2026-11-19",
            "snapshots 2026-10-08 to about 2026-11-19 (collector 1.2)",
            "does OBI or OFI predict the price; verdict: not determined",
            f"{_OWNER}dmarket-final-analysis-result-2026-11-19.md, report final_a56a99eb.txt, "
            "sha256 ee8d405ab1a4d0094e117c58914b23311e994495c920d6087693d30ecc76c4dd", True),
    Attempt("exploratory backtest on cal", "2026-11-19", _CAL,
            "a grid of fees, the filter OBI<0, the microprice",
            f"{_OWNER}dmarket-freeze-and-cal-explore-2026-11-19.md", True),
    Attempt("dips of best_ask on cal", "2026-11-19", _CAL, "72 checks of the net return",
            f"{_OWNER}dmarket-calib-cal-dips-2026-11-19.md", True),
    Attempt("event study of 2026-11-30", "2026-11-30", "~/dmarket_audits/work/evhist/hist_c, 15 titles",
            "descriptive analysis without statistical tests",
            f"{_OWNER}dmarket-event-study-result-2026-11-30.md", True),
    Attempt("bt-v1", "2026-12-06", _FIRST, "matrix of 8 cells", "only the tag; no run and no result file", False),
    Attempt("bt-v2-probe", "2026-12-09", _FIRST, "cells M0_43 and M1_43", "GitHub run 48279419878", True),
    Attempt("bt-v2", "2026-12-09", _FIRST, "matrix of 8 cells",
            "GitHub run 48353221939; claude-workspace/tmp/bt-v2-report", True),
    Attempt("M0_43 with reasons", "2026-12-10", _FIRST, "cell M0_43 of bt-v2 again, with the reasons of the blocks",
            "claude-workspace/tmp/m0_43_probe/M0_43.local.json, run.log", True),
    Attempt("M0_43 after the equity fix", "2026-12-10", _FIRST, "cell M0_43 with the corrected drawdown check",
            "claude-workspace/tmp/m0_43_fixed/M0_43.fixed.json, run.log", True),
    Attempt("M0_43 after the API v2 changes", "2026-12-10", _FIRST,
            "cell M0_43 again; the result is the same as after the equity fix",
            "claude-workspace/tmp/m0_43_api/M0_43.api.json, run.log", True),
    Attempt("M0_43 after the cash formula fix", "2026-12-10", _FIRST,
            "cell M0_43 again; the result is the same as M0_43 of bt-v3",
            "claude-workspace/tmp/m0_43_cash/M0_43.cash.json, run.log", True),
    Attempt("bt-v3-probe", "2026-12-11", _FIRST, "cells M0_43 and M1_43", "GitHub run 48788621717", True),
    Attempt("bt-v3", "2026-12-11", _FIRST, "matrix of 8 cells",
            "GitHub run 48822213003; claude-workspace/reports/2026-12-11-bt-v3-results.md", True),
    Attempt("bt-v4", "2026-12-11", _FIRST, "matrix of 8 cells without buying on inverted ticks",
            "a local start without a result: claude-workspace/tmp/bt-v4-local; no tag, no GitHub run", False),
    Attempt("local runs of 2026-12-13", "2026-12-13", _FIRST, "M1, M1-ALL and M1-ALLC, also before and after stage 2",
            "stopped without a result: claude-workspace/tmp/algo-run, tmp/bt-stage2-killed-oom", False),
    Attempt("bt-s2-before, M1_1000", "2026-12-13", _FIRST, "M1 before the changes of stage 2",
            "GitHub run 49141988531; claude-workspace/reports/2026-12-14-bt-s2-results.md", True),
    Attempt("bt-s2-after, M1_1000", "2026-12-13", _FIRST, "M1 after the changes of stage 2",
            "GitHub run 49142001354; claude-workspace/reports/2026-12-14-bt-s2-results.md", True),
    Attempt("bt-s2-before and bt-s2-after, M1-ALL_1000", "2026-12-13", _FIRST, "M1 with all filters",
            "both cells hit the time limit: claude-workspace/reports/2026-12-14-bt-s2-results.md", False),
    Attempt("API stage 3, M1 for a week", "2026-12-17", "7 days of the collected snapshots",
            "does a rewrite of the API code change the trades, before and after",
            "claude-workspace/tmp/bt-stage3/before/M1_week.json, after/M1_week.json", True),
    Attempt("API stage 3, M0 on all data", "2026-12-17", _FIRST, "the same check on all snapshots",
            "stopped without a result: claude-workspace/plans/2026-12-17-api-stage3-one-shape.md", False),
    Attempt("maker against taker", "2026-12-17", _SNAPS,
            "sell to the best target or from the showcase after the lock: 30 variants",
            "claude-workspace/tmp/obi12_sim.txt", True),
    Attempt("exit rules", "2026-12-17", _SNAPS, "4 rules of the exit for 2 ways to buy",
            "claude-workspace/tmp/obi12_exit.txt", True),
    Attempt("bounds of scheme C", "2026-12-19", _SNAPS,
            "buy with a target, sell from the showcase: 8 variants",
            "claude-workspace/tmp/formulas/maker_bounds.txt", True),
    Attempt("scheme C", "2026-12-19", _SALES, "buy with a target, sell from the showcase: 54 variants",
            "claude-workspace/reports/2026-12-19-maker-scheme-backtest.md", True),
    Attempt("entry gate on quotes", "2026-12-19", "40 random files of the collected snapshots",
            "how many quotes pass the profit gate at a fee of 10% and 2%",
            "only the numbers in claude-workspace/reports/2026-12-19-backtest-correctness.md; no output file", False),
    Attempt("README rule", "2026-12-19", _SALES,
            "buy at the ask when bids / asks is high: 6 entry rules and a control, on two halves of the period",
            "claude-workspace/tmp/maker/readme_rule.txt", True),
)


def past_attempts() -> dict[str, Any]:
    confirmed = sum(a.confirmed for a in ATTEMPTS)
    return {
        "confirmed": confirmed,
        "not_confirmed": len(ATTEMPTS) - confirmed,
        "note": NOTE,
        "attempts": [asdict(a) for a in ATTEMPTS],
    }
