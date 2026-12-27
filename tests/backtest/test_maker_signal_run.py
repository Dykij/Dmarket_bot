"""Variant C in the signal test: fee by title, market return, cut-off of the orders, the criteria gate.

Quotes stand at ask 10.00 / bid 8.00 unless a test says otherwise, so every number is computed by hand.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from backtest import maker_run
from backtest.collected_data import CollectedSalesIndex, FeesTimeline, SaleRow, build_sales_index
from backtest.maker_scheme import Rules
from backtest.matrix_config import DATASETS
from backtest.signal_metrics import build_signal_report

DAY = 86400
T0 = 1_800_000_000
DAYS = 60
END = T0 + DAYS * DAY


def quotes(names: list[str], end_bid: float = 8.0, end_ask: float = 10.0, step: int = 3600):
    """Constant quotes; from day 8 on the second pair of prices."""
    t = np.arange(T0, END + 1, step, dtype=float)
    late = t >= T0 + 8 * DAY
    return {n: (t, np.where(late, end_ask, 10.0), np.where(late, end_bid, 8.0)) for n in names}


def fees(title_rates: dict[str, float], known_at: int = T0, expires: int = END + DAY) -> FeesTimeline:
    return FeesTimeline([(known_at, {
        "defaultFee": {"fraction": "0.1", "minAmount": 1},
        "reducedFees": [
            {"title": t, "fraction": str(f), "minPrice": 1, "maxPrice": 100000, "expiresAt": expires}
            for t, f in title_rates.items()
        ],
    })])


def sales(names: list[str], sell_price: float = 9.99, first_day: float = 1.0):
    """One sale into a target after first_day, one purchase from the showcase after the lock."""
    rows = []
    for n in names:
        rows.append(SaleRow(n, int(T0 + first_day * DAY + 60), 8.00, "Target"))
        rows.append(SaleRow(n, int(T0 + (first_day + 7) * DAY + 3600), sell_price, "Offer"))
    return build_sales_index([(END, "r1", rows, None)])


MANY = [f"T{i:02d}" for i in range(40)]


def test_the_fee_of_the_title_is_paid_once() -> None:
    names = ["cheap", "dear"]
    run = maker_run.signal_run(quotes(names), sales(names), fees({"cheap": 0.02}), T0, END, careful=False)
    by_title = {t["title"]: t for t in run["closed_trades"]}
    assert by_title["cheap"]["fee_rate"] == 0.02
    assert by_title["dear"]["fee_rate"] == 0.1
    for t in by_title.values():
        assert (t["buy_price"], t["sell_price"]) == (8.01, pytest.approx(9.99))
        assert t["market_return"] is None  # one other title is not a market


def test_an_order_needs_six_percent_after_the_fee_of_the_title() -> None:
    names = ["cheap", "dear"]
    q = {n: (t, np.full_like(t, 9.0), b) for n, (t, _, b) in quotes(names).items()}
    # 8.99 * 0.98 / 8.01 - 1 = +10.0%;  8.99 * 0.90 / 8.01 - 1 = +1.0%
    run = maker_run.signal_run(q, sales(names, 8.99), fees({"cheap": 0.02}), T0, END, careful=False)
    assert [t["title"] for t in run["closed_trades"]] == ["cheap"]


def test_a_fee_list_is_not_used_before_it_is_known_or_after_it_expires() -> None:
    fee = maker_run.fee_by_title(fees({"X": 0.02}, known_at=T0 + DAY, expires=T0 + 5 * DAY))
    assert fee("X", 10.0, T0, T0) == 0.1
    assert fee("X", 10.0, T0 + DAY, T0 + DAY) == 0.02
    assert fee("X", 10.0, T0 + DAY, T0 + 8 * DAY) == 0.1  # it ends before the lock does


def test_no_order_in_the_last_24_days() -> None:
    assert maker_run.last_order_ts(END, Rules(0.06, True)) == END - 24 * DAY
    run = maker_run.signal_run(quotes(["X"]), sales(["X"], first_day=DAYS - 20), fees({}), T0, END, careful=False)
    assert run["closed_trades"] == run["open_positions"] == []


def test_an_unsold_item_is_valued_at_the_best_target() -> None:
    index = build_sales_index([(END, "r1", [SaleRow("X", T0 + DAY + 60, 8.0, "Target")], None)])
    (deal,) = maker_run.signal_run(quotes(["X"]), index, fees({}), T0, END, careful=False)["closed_trades"]
    assert deal["sold"] is False
    assert deal["sell_price"] == pytest.approx(8.0)


def test_the_market_is_the_mean_of_the_other_titles() -> None:
    q = quotes(MANY, end_bid=7.2, end_ask=9.0)  # middle price 9.0 -> 8.1
    q["mine"] = quotes(["mine"], end_bid=80, end_ask=100)["mine"]
    assert maker_run.market_return(q, "mine", T0 + DAY, T0 + 9 * DAY) == pytest.approx(-0.10)
    few = dict(list(q.items())[:20])
    assert maker_run.market_return(few, "T00", T0 + DAY, T0 + 9 * DAY) is None
    assert maker_run.market_return(q, "mine", T0 + DAY, END + 7200) is None  # the quotes are too old


@pytest.mark.parametrize(
    ("end_bid", "end_ask", "sell_price", "edge", "may_trade"),
    [
        (8.0, 10.0, 9.99, "yes", "yes"),  # the market stands: 9.99 * 0.98 / 8.01 - 1 = +22.2%
        (4.0, 5.0, 7.00, "yes", "no"),  # it halves: better than the market, but money is lost
    ],
)
def test_the_common_judge_reads_the_scheme(
    end_bid: float, end_ask: float, sell_price: float, edge: str, may_trade: str
) -> None:
    run = maker_run.signal_run(
        quotes(MANY, end_bid, end_ask), sales(MANY, sell_price), fees({n: 0.02 for n in MANY}), T0, END, careful=False
    )
    assert len(run["closed_trades"]) == len(MANY)
    report = build_signal_report({"C": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=500)
    assert (report["verdicts"]["C"]["edge"], report["verdicts"]["C"]["may_trade"]) == (edge, may_trade)


def _collected(root: Path) -> int:
    """Files of one collector run in the window of data-v2. Returns the end of the window."""
    v2 = DATASETS["data-v2"]
    start, days = v2.window_start_ts, 40
    tag = f"run{v2.min_run_id}-a1"
    with gzip.open(root / f"snap_{tag}.csv.gz", "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        w.writerows([start + h * 3600, 0, "X", 10.0, 8.0, 5, 5] for h in range(days * 24 + 1))
    (root / f"run_{tag}.json").write_text(json.dumps({
        "run_id": v2.min_run_id, "tag": tag, "exit_code": 0, "duration_s": 21000,
        "start_utc": "2026-12-19T18:10:00+00:00", "end_utc": "2026-12-19T23:59:00+00:00",
    }), encoding="utf-8")
    return start + days * DAY


def test_collected_data_needs_the_approved_criteria(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    end = _collected(tmp_path)
    criteria = tmp_path / "criteria.md"
    criteria.write_text("approved", encoding="utf-8")
    sha = hashlib.sha256(b"approved").hexdigest()
    out = tmp_path / "c.json"
    base = ["--collected-dir", str(tmp_path), "--window-end-ts", str(end), "--visibility", "end", "--output-json", str(out)]
    for wrong in ([], ["--criteria", str(criteria), "--criteria-sha256", "0" * 64]):
        with pytest.raises(SystemExit):
            maker_run.main(base + wrong)
        assert not out.exists()
    assert maker_run.main([*base, "--criteria", str(criteria), "--criteria-sha256", sha]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert (result["criteria_sha256"], result["synthetic"], result["variant"]) == (sha, False, "C-careful")
    assert result["shares"]["unfilled_orders"]["share"] == 1.0  # no trades in the files
    assert set(json.loads(capsys.readouterr().out)) == {"orders", "deals", "open"}  # nothing about the result


def _five_outcomes(unfilled: int = 3) -> tuple[maker_run.Quotes, CollectedSalesIndex, int]:
    """One order per title, because orders stop 24 days before the end. Every item is bought for 8.01.

    The limit is 0.85 * 8.01 / 0.9 = 7.565. From day 5 the showcase of "limit" is 7.00, below it.
    """
    end = T0 + 25 * DAY
    t = np.arange(T0, end + 1, 3600, dtype=float)
    flat = (t, np.full_like(t, 10.0), np.full_like(t, 8.0))
    fell = t >= T0 + 5 * DAY
    early = t <= T0 + 10 * DAY
    q = {n: flat for n in ("sold1", "sold2", "unsold", *(f"none{i}" for i in range(unfilled)))}
    q["limit"] = (t, np.where(fell, 7.0, 10.0), np.where(fell, 6.5, 8.0))
    q["unknown"] = (t[early], flat[1][early], flat[2][early])  # its quotes end before the result is known
    bought = [SaleRow(n, T0 + 60, 8.00, "Target") for n in ("sold1", "sold2", "limit", "unsold", "unknown")]
    sold = [SaleRow(n, T0 + 8 * DAY, p, "Offer") for n, p in (("sold1", 9.99), ("sold2", 9.99), ("limit", 7.60))]
    return q, build_sales_index([(end, "r1", bought + sold, None)]), end


def test_shares_of_orders_and_deals_by_hand() -> None:
    q, index, end = _five_outcomes()
    run = maker_run.signal_run(q, index, fees({}), T0, end, careful=False)
    assert (run["orders"], len(run["closed_trades"]), len(run["open_positions"])) == (8, 4, 1)
    assert run["shares"] == {
        "unfilled_orders": {"count": 3, "of": 8, "share": 0.375},
        "unsold_deals": {"count": 1, "of": 4, "share": 0.25},
        "sales_at_loss_limit": {"count": 1, "of": 3, "share": 0.333333},
    }


def test_a_share_of_nothing_is_null() -> None:
    nothing = {"count": 0, "of": 0, "share": None}
    run = maker_run.signal_run({}, build_sales_index([]), fees({}), T0, END, careful=False)
    assert run["shares"] == {k: nothing for k in ("unfilled_orders", "unsold_deals", "sales_at_loss_limit")}
    index = build_sales_index([(END, "r1", [SaleRow("X", T0 + DAY + 60, 8.0, "Target")], None)])
    unsold = maker_run.signal_run(quotes(["X"]), index, fees({}), T0, END, careful=False)["shares"]
    assert unsold["unsold_deals"]["share"] == 1.0
    assert unsold["sales_at_loss_limit"] == nothing


def test_the_signal_report_carries_the_shares_of_the_scheme_only() -> None:
    q, index, end = _five_outcomes()
    c = maker_run.signal_run(q, index, fees({}), T0, end, careful=False)
    start = maker_run.signal_run(*_five_outcomes(unfilled=0)[:2], fees({}), T0, end, careful=False)
    bot = {k: v for k, v in c.items() if k != "shares"}
    report = build_signal_report({"A": {"end": bot, "start": bot}, "C": {"end": c, "start": start}}, rho=0.0, rho_raw=0.0, n_boot=100)
    assert report["maker_shares_descriptive"] == {"C": {"end": c["shares"], "start": start["shares"]}}
    assert start["shares"]["unfilled_orders"]["share"] == 0.0
