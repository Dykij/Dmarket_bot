"""Report fixes: M2 interval with the market inside (rho of raw returns), and no empty 100-cheapest line for C."""

from __future__ import annotations

import numpy as np
import pytest

from backtest import price_dispersion as pd
from backtest import signal_metrics as sm

DAY = 86400
T0 = 1_797_703_800


def _trade(title: str, buy: float, sell: float, market: float | None) -> dict:
    return {"title": title, "buy_price": buy, "sell_price": sell, "fee_rate": 0.02,
            "acquired_at": 0.0, "exit_ts": 100, "market_return": market}


def test_a_run_without_buy_trades_gets_no_cheapest_line() -> None:
    """Variant C writes no buy_trades, so the 100-cheapest line would be empty: it is marked, not printed as zero."""
    trades = [_trade(f"T{i}", 1.0, 1.1, 0.0) for i in range(200)]
    run = {"no_capital_limit": True, "closed_trades": trades, "open_positions": []}
    rep = sm.build_signal_report({"C": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=100)
    assert rep["reachable_by_the_bot_descriptive"]["C"] == {
        "not_computed": "this variant writes no buy_trades, so no scan_rank"}


def test_m2_interval_uses_rho_of_raw_returns() -> None:
    """M2 is not market-relative: its interval must be at least as wide with the raw rho as with rho 0."""
    trades = [_trade(f"T{i}", 1.0, 1.1 + 0.001 * i, 0.0) for i in range(100)]
    narrow = sm.evaluate_metric(trades, "M2", None, rho=0.0, n_boot=500)
    wide = sm.evaluate_metric(trades, "M2", None, rho=0.5, n_boot=500)
    assert wide["ci_high"] - wide["ci_low"] > narrow["ci_high"] - narrow["ci_low"]


def _common_move_prices(titles: int = 10, days: int = 30) -> pd.Prices:
    """Every title moves with one common random walk: the market. Excess returns hide it, raw ones show it."""
    rng = np.random.default_rng(3)
    market = np.cumsum(rng.normal(0.0, 0.05, days + 1))
    prices: pd.Prices = {}
    for i in range(titles):
        base = 5.0 + i  # same price group for all: 2 to 5 USD, group edges are at 2, 5, 10
        prices[f"T{i}"] = {T0 + k * DAY: base * float(np.exp(market[k])) for k in range(days + 1)}
    return prices


def test_rho_of_raw_returns_sees_the_common_market_move() -> None:
    prices = _common_move_prices()
    est = pd.estimate(prices, T0)
    assert est["rho_raw"] is not None and est["rho"] is not None
    assert est["rho_raw"] > 0.5  # the market is in every raw return
    assert est["rho"] < 0.1  # without the market the titles are unrelated


def test_a_and_c_read_the_same_market_from_the_same_snapshots(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The same CSV snapshots, one inverted quote among them: variant A (timeline) and variant C
    (maker_run.load_quotes) must give the same market return for the same trade."""
    from backtest import maker_run
    from backtest.fake_client import TickQuote

    rows = []  # (tick, name, ask, bid); B is inverted at the exit tick, its last valid quote is 300 s old
    for k in range(13):  # ticks 0, 300, ..., 3600
        t = k * 300
        rows.append((t, "X", 10.0 + k, 9.0 + k))  # traded title, excluded from its own market
        rows.append((t, "A", 20.0 + k, 19.0 + k))
        rows.append((t, "B", 30.0 + k, 29.0 + k) if t < 3600 else (t, "B", 20.0, 25.0))  # inverted at the end
        rows.append((t, "D", 4.2, 4.0) if t < 3600 else (t, "D", 4.0, 4.5))  # inverted at the end, too
    path = tmp_path / "snap_run5.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("tick_ts,name,best_ask,best_bid\n")
        for t, name, ask, bid in rows:
            f.write(f"{t},{name},{ask},{bid}\n")

    quotes, stats = maker_run.load_quotes(tmp_path, 1)
    assert stats["inverted_dropped"] == 2  # B and D, both inverted at the exit tick
    c_market = sm.market_return_at(quotes, "X", 0.0, 3600.0, min_titles=1)  # the function maker_run.market_return calls

    by_tick: dict[int, dict[str, TickQuote]] = {}
    for t, name, ask, bid in rows:
        by_tick.setdefault(t, {})[name] = TickQuote(title=name, best_ask=ask, best_bid=bid, ask_count=1,
                                                   bid_count=1, offer_id=name, created_at=0)
    timeline = sorted(by_tick.items())
    trade = [{"title": "X", "buy_price": 1.0, "sell_price": 1.0, "fee_rate": 0.0,
              "acquired_at": 0.0, "exit_ts": 3600, "market_return": None}]
    sm.attach_market_returns(trade, timeline, min_titles=1)
    assert c_market is not None
    assert trade[0]["market_return"] == pytest.approx(c_market)


def test_the_sweep_gives_what_the_per_edge_rule_gives() -> None:
    """Random ticks with gaps (some quotes older than an hour), inverted quotes, several trades:
    the one-sweep market of variant A equals the per-edge rule of market_return_at for every trade."""
    from backtest.fake_client import TickQuote

    rng = np.random.default_rng(11)
    names = [f"N{i}" for i in range(8)]
    timeline, t = [], 0
    for _ in range(60):
        t += int(rng.integers(0, 5000))
        quotes = {}
        for name in names:
            if rng.random() < 0.8:
                ask = float(rng.uniform(1, 20))
                bid = ask * float(rng.uniform(0.8, 1.2))  # some inverted, some not
                quotes[name] = TickQuote(title=name, best_ask=ask, best_bid=bid, ask_count=1, bid_count=1,
                                         offer_id=name, created_at=0)
        timeline.append((t, quotes))
    trades = []
    for j in range(12):
        a = float(rng.integers(0, t + 1))
        b = a + float(rng.integers(0, 9000))
        trades.append({"title": names[j % len(names)], "buy_price": 1.0, "sell_price": 1.0, "fee_rate": 0.0,
                       "acquired_at": a, "exit_ts": b, "market_return": None})
    reference = sm.quote_series(timeline)
    expected = []
    for tr in trades:
        ch = sm.market_changes(reference, tr["title"], tr["acquired_at"], tr["exit_ts"])
        expected.append((len(ch), float(np.mean(ch)) if ch else None))
    sm.attach_market_returns(trades, timeline, min_titles=1)
    for tr, (count, mean) in zip(trades, expected):
        assert tr["market_titles"] == count
        if mean is None:
            assert tr["market_return"] is None
        else:
            assert tr["market_return"] == pytest.approx(mean)


def test_a_quote_with_ask_equal_to_bid_is_valid_for_a_and_c_alike(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """ask == bid is a valid quote (the bot's rule, ask >= bid), for the loader of variant C too.
    One such quote among the snapshots gives A and C the same market return."""
    from backtest import maker_run
    from backtest.fake_client import TickQuote

    rows = []
    for k in range(13):
        t = k * 300
        rows.append((t, "X", 10.0 + k, 9.0 + k))
        rows.append((t, "A", 20.0 + k, 19.0 + k))
        rows.append((t, "B", 30.0, 30.0) if t == 1800 else (t, "B", 30.0 + k, 29.0 + k))  # ask == bid once
    path = tmp_path / "snap_run5.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("tick_ts,name,best_ask,best_bid\n")
        for t, name, ask, bid in rows:
            f.write(f"{t},{name},{ask},{bid}\n")
    quotes, stats = maker_run.load_quotes(tmp_path, 1)
    assert stats["inverted_dropped"] == 0
    c_market = sm.market_return_at(quotes, "X", 0.0, 3600.0, min_titles=1)

    by_tick: dict[int, dict[str, TickQuote]] = {}
    for t, name, ask, bid in rows:
        by_tick.setdefault(t, {})[name] = TickQuote(title=name, best_ask=ask, best_bid=bid, ask_count=1,
                                                   bid_count=1, offer_id=name, created_at=0)
    trade = [{"title": "X", "buy_price": 1.0, "sell_price": 1.0, "fee_rate": 0.0,
              "acquired_at": 0.0, "exit_ts": 3600, "market_return": None}]
    sm.attach_market_returns(trade, sorted(by_tick.items()), min_titles=1)
    assert trade[0]["market_titles"] == 2 and c_market is not None
    assert trade[0]["market_return"] == pytest.approx(c_market)


def test_holm_adjustment_by_hand() -> None:
    """p = 0.01, 0.03, 0.04 with m = 3: 0.03, then 2 x 0.03 = 0.06, then 1 x 0.04 = 0.04, kept at least 0.06."""
    assert sm._holm([0.01, 0.03, 0.04]) == pytest.approx([0.03, 0.06, 0.06])
    assert sm._holm([0.5, 0.2]) == pytest.approx([0.5, 0.4])


def test_counter_reset_at_each_repricing_loses_a_buy_that_needs_two_hits_in_one_day() -> None:
    """Careful needs two suitable target trades. One per day, never two in a day: the counter that
    survives re-pricing buys on day 2, the reset counter never buys. Descriptive run only."""
    from backtest import maker_scheme as ms

    DAY = ms.DAY
    t = np.arange(0, 12 * DAY, DAY, dtype=float)
    ask = np.full(t.shape, 20.0)
    bid = np.full(t.shape, 10.0)
    target_t = np.array([1000.0, DAY + 1000.0, 2 * DAY + 1000.0])  # sales into a target, below our 10.01
    target_p = np.array([9.5, 9.5, 9.5])
    empty = np.array([], dtype=float)
    item = ms.Item("X", t, ask, bid, target_t, target_p, empty, empty)
    base = dict(threshold=0.06, careful=True, fee=0.10)
    kept = ms.Rules(**base)
    reset = ms.Rules(**base, reset_seen_on_repricing=True)
    unresolved_kept: list = []
    _, deals_kept = ms.simulate(item, 0.0, 5 * DAY, kept, unresolved_kept)
    unresolved_reset: list = []
    orders_reset, deals_reset = ms.simulate(item, 0.0, 5 * DAY, reset, unresolved_reset)
    assert len(deals_kept) + len(unresolved_kept) == 1  # bought on day 2
    assert deals_reset == [] and unresolved_reset == [] and orders_reset >= 1  # never bought


def test_descriptive_lines_sit_beside_the_verdict_and_change_nothing_in_it() -> None:
    """Same runs with and without the reset run: cells and verdicts are identical; only 'descriptive' differs."""
    trades = [_trade(f"T{i}", 1.0, 1.1 + 0.001 * i, 0.02 * (i % 3 - 1)) for i in range(60)]
    run = {"no_capital_limit": True, "closed_trades": trades, "open_positions": [], "shares": {}}
    plain = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=200)
    with_reset = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=200,
                                        reset_runs={"end": run, "start": run})
    assert plain["cells"] == with_reset["cells"] and plain["verdicts"] == with_reset["verdicts"]
    assert plain["descriptive"]["careful_reset"] is None
    assert with_reset["descriptive"]["careful_reset"]["end"]["M2"]["titles"] == plain["cells"]["A|end|by_title|M2"]["titles"]
    assert set(plain["descriptive"]["holm_main_cells"]) == {"A|end|by_title|M1", "A|end|by_title|M2"}
    assert plain["descriptive"]["market_beside_M2"]["A"]["trades_with_market"] == 60


def test_no_verdict_without_rho_of_the_raw_returns() -> None:
    """Without rho_raw M2 has no known interval width, so the report gives no verdict and says why."""
    trades = [_trade(f"T{i}", 1.0, 1.1 + 0.001 * i, 0.02 * (i % 3 - 1)) for i in range(60)]
    run = {"no_capital_limit": True, "closed_trades": trades, "open_positions": [], "shares": {}}
    rep = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=None, n_boot=100)
    verdict = rep["verdicts"]["A"]
    assert verdict["may_trade"] == "no"
    assert "rho of the raw returns (for M2, market included) is not given" in verdict["why"]


def test_reachable_m2_interval_uses_rho_of_raw_returns_and_m1_uses_rho() -> None:
    """The 100-cheapest line for M2 takes rho_raw, as the main M2 cell does; M1 keeps rho."""
    trades = [_trade(f"T{i}", 1.0, 1.1 + 0.001 * i, 0.0) for i in range(100)]
    for i, t in enumerate(trades):
        t["row_id"] = i
    buys = [{"row_id": i, "scan_rank": 1} for i in range(100)]
    run = {"no_capital_limit": True, "closed_trades": trades, "open_positions": [], "shares": {}, "buy_trades": buys}
    narrow = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.0, n_boot=500)
    wide = sm.build_signal_report({"A": {"end": run, "start": run}}, rho=0.0, rho_raw=0.5, n_boot=500)

    def width(rep: dict, metric: str) -> float:
        r = rep["reachable_by_the_bot_descriptive"]["A"][metric]
        return r["ci_high"] - r["ci_low"]

    assert width(wide, "M2") > width(narrow, "M2")
    assert width(wide, "M1") == pytest.approx(width(narrow, "M1"))
