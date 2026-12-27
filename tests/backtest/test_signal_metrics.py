"""M1 (against the market) and M2 (net return) with answers computed by hand."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from backtest import signal_metrics as sm
from backtest.fake_client import TickQuote


def _q(title: str, ask: float, bid: float) -> TickQuote:
    return TickQuote(title=title, best_ask=ask, best_bid=bid, ask_count=5, bid_count=5, offer_id=title, created_at=0)


def _trade(title: str, buy: float, sell: float, fee_rate: float, market: float | None) -> dict:
    return {"title": title, "buy_price": buy, "sell_price": sell, "fee_rate": fee_rate,
            "acquired_at": 0.0, "exit_ts": 100, "market_return": market}


# --- one trade ----------------------------------------------------------------


def test_example_from_the_criteria() -> None:
    """Buy 1.00, sell 0.96, fee 2%, market -10%: net -5.92%, against the market +4.08%."""
    tr = _trade("X", 1.00, 0.96, 0.02, -0.10)
    assert sm.net_return(tr) == pytest.approx(-0.0592)
    assert sm.excess_return(tr) == pytest.approx(0.0408)


def test_return_is_a_share_of_the_buy_price() -> None:
    assert sm.net_return(_trade("X", 4.00, 5.00, 0.02, 0.0)) == pytest.approx(0.225)


def test_fee_is_taken_once_and_never_from_the_market() -> None:
    tr = _trade("X", 1.00, 0.96, 0.10, -0.10)
    assert sm.net_return(tr, flat_fee=0.0) == pytest.approx(-0.04)
    assert sm.net_return(tr) == pytest.approx(0.96 * 0.90 - 1)
    for fee in (0.0, 0.02, 0.05, 0.10):
        assert sm.net_return(tr, flat_fee=fee) - sm.excess_return(tr, flat_fee=fee) == pytest.approx(-0.10)


# --- market -------------------------------------------------------------------


def _timeline() -> list:
    return [
        (0, {"X": _q("X", 1.0, 1.5), "A": _q("A", 11, 9), "B": _q("B", 21, 19), "C": _q("C", 5, 6),
             "D": _q("D", 4, 4)}),
        (50, {"D": _q("D", 8, 8)}),
        (100, {"X": _q("X", 3, 3), "A": _q("A", 12, 10), "B": _q("B", 17, 15), "C": _q("C", 9, 9)}),
    ]


def test_market_is_the_mean_price_change_of_the_other_titles() -> None:
    """Edges 0 and 100. A: 10 -> 11 = +10%; B: 20 -> 16 = -20%; D: 4 -> 8 (its last quote, 50 s before
    the end, is within the hour) = +100%. C is inverted at the start, so it is left out. X is the traded title."""
    trades = [_trade("X", 1.0, 3.0, 0.02, None)]
    sm.attach_market_returns(trades, _timeline(), min_titles=2)
    assert trades[0]["market_return"] == pytest.approx(0.30)
    assert trades[0]["market_titles"] == 3


def test_the_traded_title_is_not_its_own_market() -> None:
    """Trade A: X has no valid quote at the start (inverted), C none at the start: only B and D count."""
    trades = [_trade("A", 11.0, 10.0, 0.02, None)]
    sm.attach_market_returns(trades, _timeline(), min_titles=1)
    assert trades[0]["market_titles"] == 2 and trades[0]["market_return"] == pytest.approx(0.40)


def test_market_of_too_few_titles_is_unknown() -> None:
    trades = [_trade("X", 1.0, 3.0, 0.02, None)]
    sm.attach_market_returns(trades, _timeline(), min_titles=4)
    assert trades[0]["market_return"] is None and trades[0]["market_titles"] == 3


def test_a_quote_older_than_an_hour_is_not_the_market() -> None:
    """The same rule for A and C: the last valid quote at an edge counts only if it is at most an hour old."""
    old = [(0, {"A": _q("A", 10, 10), "B": _q("B", 10, 10)}), (7200, {"A": _q("A", 12, 12)})]
    trades = [{"title": "X", "buy_price": 1.0, "sell_price": 1.0, "fee_rate": 0.0,
               "acquired_at": 0.0, "exit_ts": 7200, "market_return": None}]
    sm.attach_market_returns(trades, old, min_titles=1)
    assert trades[0]["market_titles"] == 1 and trades[0]["market_return"] == pytest.approx(0.20)  # A only; B is 2 h old


# --- by title -----------------------------------------------------------------


def test_the_title_is_the_unit_not_the_trade() -> None:
    """Nine trades of A at +10% and one of B at -10%: the mean over titles is 0, not +8%."""
    trades = [_trade("A", 1.0, 1.1, 0.0, 0.0)] * 9 + [_trade("B", 1.0, 0.9, 0.0, 0.0)]
    cell = sm.evaluate_metric(trades, "M2", None, n_boot=200)
    assert cell["titles"] == 2 and cell["trades"] == 10
    assert cell["mean"] == pytest.approx(0.0)


def test_trades_without_a_market_are_counted_not_dropped_silently() -> None:
    trades = [_trade("A", 1.0, 1.1, 0.0, 0.05), _trade("B", 1.0, 1.1, 0.0, None)]
    m1 = sm.evaluate_metric(trades, "M1", None, n_boot=200)
    assert m1["titles"] == 1 and m1["trades_without_market"] == 1
    assert sm.evaluate_metric(trades, "M2", None, n_boot=200)["titles"] == 2


def _titles(n: int, mean: float, sd: float, seed: int, fee: float = 0.0) -> list[dict]:
    r = np.random.default_rng(seed).normal(0, sd, n)
    r = r - r.mean() + mean
    return [_trade(f"T{i:03d}", 1.0, 1.0 + x, fee, 0.0) for i, x in enumerate(r)]


def test_interval_matches_the_normal_formula() -> None:
    cell = sm.evaluate_metric(_titles(200, 0.03, 0.15, 1), "M2", None)
    x = np.array([sm.net_return(t) for t in _titles(200, 0.03, 0.15, 1)])
    half = 1.96 * x.std() / np.sqrt(200)
    assert cell["ci_low"] == pytest.approx(0.03 - half, abs=0.002)
    assert cell["ci_high"] == pytest.approx(0.03 + half, abs=0.002)
    assert cell == sm.evaluate_metric(_titles(200, 0.03, 0.15, 1), "M2", None)  # fixed seed


def test_correlation_widens_the_interval_by_the_design_effect() -> None:
    trades = _titles(101, 0.03, 0.15, 1)
    free = sm.evaluate_metric(trades, "M2", None, rho=0.0)
    corr = sm.evaluate_metric(trades, "M2", None, rho=0.03)  # 1 + 100 * 0.03 = 4 -> twice as wide
    assert corr["mean"] == free["mean"]
    assert corr["mean"] - corr["ci_low"] == pytest.approx(2 * (free["mean"] - free["ci_low"]), abs=1e-5)
    assert corr["n_eff"] == pytest.approx(101 / 4)
    assert corr["p_value"] > free["p_value"]


# --- many comparisons and the verdict -----------------------------------------


def test_benjamini_hochberg_by_hand() -> None:
    # thresholds q*k/m = 0.02, 0.04, 0.06, 0.08, 0.10; the largest k with p <= threshold is 3
    assert sm.benjamini_hochberg([0.055, 0.01, 0.9, 0.03, 0.09], q=0.10) == [True, True, False, True, False]
    # step-up: 0.05 misses its own threshold (0.04) and is still rejected, because 0.055 passes the next
    assert sm.benjamini_hochberg([0.055, 0.01, 0.9, 0.05, 0.2], q=0.10) == [True, True, False, True, False]
    assert sm.benjamini_hochberg([0.5, 0.9], q=0.10) == [False, False]
    assert sm.benjamini_hochberg([], q=0.10) == []


def _run(trades: list[dict], open_positions: int = 0) -> dict:
    return {"no_capital_limit": True, "closed_trades": trades,
            "open_positions": [{"title": f"O{i}"} for i in range(open_positions)]}


def _report(trades: list[dict], open_positions: int = 0, rho: float | None = 0.0, **kw) -> dict:
    run = _run(trades, open_positions)
    return sm.build_signal_report({"A": {"end": run, "start": run}}, rho=rho, rho_raw=0.0, n_boot=2000, **kw)


def test_verdicts() -> None:
    good = _report(_titles(200, 0.20, 0.15, 3))
    assert good["verdicts"]["A"] == {"edge": "yes", "may_trade": "yes", "why": []}
    bad = _report(_titles(200, -0.10, 0.15, 3))
    assert bad["verdicts"]["A"]["edge"] == "no" and bad["verdicts"]["A"]["may_trade"] == "no"
    weak = _report(_titles(200, 0.001, 0.15, 3, fee=0.0))
    assert weak["verdicts"]["A"]["edge"] == "not enough data"
    assert weak["verdicts"]["A"]["may_trade"] == "no"


def test_edge_without_profit_may_not_trade() -> None:
    """The market fell 30%, the trades lost 10%: an edge, but no money."""
    trades = [{**t, "market_return": -0.30} for t in _titles(200, -0.10, 0.10, 4)]
    v = _report(trades)["verdicts"]["A"]
    assert v["edge"] == "yes" and v["may_trade"] == "no"


def test_edge_with_a_profit_that_dies_at_five_percent_may_not_trade() -> None:
    trades = [{**t, "fee_rate": 0.02, "market_return": -0.30} for t in _titles(200, 0.04, 0.01, 5)]
    v = _report(trades)["verdicts"]["A"]
    assert v["edge"] == "yes" and v["may_trade"] == "no"


def test_positive_mean_with_a_wide_interval_is_no_verdict() -> None:
    """+6% on average, but the standard error is 6 points: neither yes nor no."""
    v = _report(_titles(100, 0.06, 0.60, 8))["verdicts"]["A"]
    assert v == {"edge": "not enough data", "may_trade": "no", "why": ["the interval of M1 contains zero"]}


def test_edge_must_survive_the_correction_for_many_comparisons() -> None:
    cells = _report(_titles(200, 0.20, 0.15, 3))["cells"]
    censored = {"end": 0.0, "start": 0.0}
    assert sm._verdict(cells, "A", censored, 0.0, 0.0)["edge"] == "yes"
    cells["A|end|by_title|M1"]["significant"] = False
    assert sm._verdict(cells, "A", censored, 0.0, 0.0)["edge"] == "not enough data"


def test_trades_outside_the_bots_scan_are_reported_apart() -> None:
    trades = [{**t, "row_id": i} for i, t in enumerate(_titles(4, 0.05, 0.01, 9))]
    run = {**_run(trades), "buy_trades": [{"row_id": i, "scan_rank": k} for i, k in enumerate((1, 100, 101, 250))]}
    rep = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=100)
    assert rep["reachable_by_the_bot_descriptive"]["A"]["M2"]["titles"] == 2


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"trades": _titles(200, 0.20, 0.15, 3), "open_positions": 100}, "censored"),
        ({"trades": _titles(29, 0.20, 0.05, 3)}, "titles"),
        ({"trades": _titles(200, 0.20, 0.15, 3), "rho": None}, "rho"),
        ({"trades": []}, "titles"),
    ],
)
def test_no_verdict_without_enough_ground(kwargs: dict, reason: str) -> None:
    v = _report(**kwargs)["verdicts"]["A"]
    assert v["edge"] == "not enough data" and v["may_trade"] == "no"
    assert any(reason in w for w in v["why"])


def test_no_verdict_when_a_sensitivity_changes_the_sign() -> None:
    """Profitable at 2% (main), a loss at the flat 5%."""
    v = _report([{**t, "fee_rate": 0.02} for t in _titles(200, 0.04, 0.01, 5)])["verdicts"]["A"]
    assert v["edge"] == "not enough data" and any("sign" in w for w in v["why"])


def test_report_counts_24_comparisons_for_two_variants() -> None:
    run = _run(_titles(50, 0.05, 0.10, 6))
    both = {v: {"end": run, "start": run} for v in ("A", "A+B")}
    rep = sm.build_signal_report(both, rho=0.0, rho_raw=0.0, n_boot=500)
    assert len(rep["cells"]) == 24
    assert rep["difference_M1"]["A+B - A"]["mean"] == pytest.approx(0.0)


def test_a_run_with_a_wallet_is_refused() -> None:
    run = {**_run([]), "no_capital_limit": False}
    with pytest.raises(ValueError, match="no_capital_limit"):
        sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0)


def test_command_line(tmp_path: Path) -> None:
    run = tmp_path / "a.json"
    run.write_text(json.dumps(_run(_titles(60, 0.2, 0.1, 7))), encoding="utf-8")
    out = tmp_path / "report.json"
    assert sm.main(["--run", f"A:end={run}", "--run", f"A:start={run}", "--rho", "0.0", "--rho-raw", "0.0", "--output-json", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["verdicts"]["A"]["edge"] == "yes"
    with pytest.raises(FileExistsError):
        sm.main(["--run", f"A:end={run}", "--run", f"A:start={run}", "--rho", "0.0", "--rho-raw", "0.0", "--output-json", str(out)])


def test_report_lists_the_past_attempts_and_says_they_are_not_corrected_for() -> None:
    past = _report(_titles(5, 0.05, 0.10, 6))["past_attempts"]
    status = {a["name"]: a["confirmed"] for a in past["attempts"]}
    assert len(status) == len(past["attempts"])
    assert past["confirmed"] == list(status.values()).count(True) == 22
    assert past["not_confirmed"] == list(status.values()).count(False) == 6
    assert (status["bt-v2"], status["scheme C"], status["bt-v1"], status["bt-v4"]) == (True, True, False, False)
    assert all(a["date"] and a["dataset"] and a["tested"] and a["source"] for a in past["attempts"])
    assert "does not count these attempts" in past["note"]
