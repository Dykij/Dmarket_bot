"""sigma and rho on synthetic prices whose true values are known."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from backtest import price_dispersion as pdisp

T0 = 1_800_000_000
DAY = 86400


def _prices(n: int, windows: int, sd_week: float, rho: float, seed: int, market_sd: float = 0.0,
            groups: int = 4) -> dict[str, dict[int, float]]:
    """Weekly log-free returns: common market + shock of the price group (share rho) + own noise."""
    rng = np.random.default_rng(seed)
    base = [1.0, 3.0, 7.0, 15.0]
    level = {f"T{i:03d}": base[i % groups] for i in range(n)}
    out = {t: {T0: p} for t, p in level.items()}
    for w in range(1, windows + 1):
        market = rng.normal(0, market_sd)
        shock = rng.normal(0, 1, groups)
        for i, t in enumerate(level):
            own = np.sqrt(rho) * shock[i % groups] + np.sqrt(1 - rho) * rng.normal()
            level[t] *= 1 + market + sd_week * own
            out[t][T0 + w * 7 * DAY] = level[t]
    return out


def test_known_sigma_is_recovered_and_the_market_does_not_enter() -> None:
    calm = pdisp.estimate(_prices(300, 40, 0.02, 0.0, 1), T0)
    wild = pdisp.estimate(_prices(300, 40, 0.02, 0.0, 1, market_sd=0.03), T0)
    assert calm["week"]["sigma_window"] == pytest.approx(0.02, rel=0.05)
    assert wild["week"]["sigma_window"] == pytest.approx(0.02, rel=0.05)
    assert calm["week"]["rho"] < 0.01


@pytest.mark.parametrize("rho", [0.1, 0.3])
def test_known_correlation_is_recovered(rho: float) -> None:
    # Four groups: a quarter of every group shock stays in the mean of the market and is subtracted.
    seen = np.mean([pdisp.estimate(_prices(200, 40, 0.02, rho, s), T0)["week"]["rho"] for s in range(6)])
    expected = 0.75 * rho / (1 - 0.25 * rho)
    assert seen == pytest.approx(expected, rel=0.25)


def test_average_correlation_of_all_titles_would_be_blind() -> None:
    """After the market mean is subtracted the average over ALL pairs is -1/(n-1) whatever the truth."""
    r = pdisp.window_returns(_prices(100, 30, 0.02, 0.4, 2), T0, 7 * DAY)
    x = pdisp.excess(r)
    c = np.corrcoef(x)
    n = len(c)
    off = (c.sum() - n) / (n * (n - 1))
    assert off == pytest.approx(-1 / (n - 1), abs=0.01)
    assert pdisp.estimate(_prices(100, 30, 0.02, 0.4, 2), T0)["week"]["rho"] > 0.15


def test_missing_prices_are_not_interpolated() -> None:
    prices = {"A": {T0: 1.0, T0 + 7 * DAY: 1.1}, "B": {T0: 1.0, T0 + 14 * DAY: 2.0}, "C": {T0: 2.0, T0 + 7 * DAY: 2.0}}
    r = pdisp.window_returns(prices, T0, 7 * DAY)
    assert r["A"] == {0: pytest.approx(0.1)}
    assert r["B"] == {}  # no price at the end of window 0 and at the start of window 1
    assert r["C"] == {0: 0.0}


def test_weeks_do_not_overlap_when_prices_are_daily() -> None:
    prices = {"A": {T0 + d * DAY: 1.0 + d for d in range(15)}}  # 1, 2 ... 15
    assert pdisp.window_returns(prices, T0, 7 * DAY)["A"] == {0: pytest.approx(7.0), 1: pytest.approx(15 / 8 - 1)}


def test_title_mean_spread_by_hand() -> None:
    """Weekly changes 0, 10%, 20% against the others: -15%, 0, +15% -> sample spread 15%."""
    prices = {t: {T0: 1.0, T0 + 7 * DAY: 1.0 + r} for t, r in (("A", 0.0), ("B", 0.1), ("C", 0.2))}
    assert pdisp.estimate(prices, T0)["week"]["sigma_title_mean"] == pytest.approx(0.15)


def test_the_larger_correlation_is_used() -> None:
    """Groups move together over a week and not from day to day (noise cancels within the week)."""
    rng = np.random.default_rng(4)
    weekly = _prices(80, 8, 0.05, 0.6, 4)
    prices = {t: dict(p) for t, p in weekly.items()}
    for p in prices.values():
        for w in range(8):
            for d in range(1, 7):
                p[T0 + (7 * w + d) * DAY] = p[T0 + 7 * w * DAY] * (1 + rng.normal(0, 0.05))
    res = pdisp.estimate(prices, T0)
    assert res["day"]["rho"] < res["week"]["rho"] == res["rho"]


def test_smallest_visible_effect_by_hand() -> None:
    # (1.96 + 0.8416) * 0.15 / sqrt(300) = 2.43%; with rho 0.02 n_eff = 300 / 6.98
    assert pdisp.detectable_effect(0.15, 300, 0.0) == pytest.approx(0.0243, abs=1e-4)
    assert pdisp.detectable_effect(0.15, 300, 0.02) == pytest.approx(0.0641, abs=1e-4)


def _write(tmp_path: Path, prices: dict[str, dict[int, float]]) -> Path:
    folder = tmp_path / "snaps"
    folder.mkdir()
    with gzip.open(folder / "snap_run50521726132-a1.csv.gz", "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tick_ts", "recv_ts", "name", "best_ask", "best_bid", "ask_count", "bid_count"])
        for name, points in prices.items():
            for ts, p in points.items():
                w.writerow([ts, ts, name, p * 1.02, p * 0.98, 5, 5])
        w.writerow([T0, T0, "INVERTED", 1.0, 2.0, 5, 5])
    return folder


def test_edge_takes_the_first_quote_of_the_next_hour_only(tmp_path: Path) -> None:
    snaps = _write(tmp_path, {"A": {T0 + 300: 1.0, T0 + 600: 5.0, T0 + DAY + 3600: 2.0}, "B": {T0 + 3900: 1.0}})
    prices = pdisp.load_mid_prices(snaps, 50521726132, T0, T0 + 2 * DAY)
    assert prices == {"A": {T0: pytest.approx(1.0), T0 + DAY: pytest.approx(2.0)}}


def test_command_line_writes_one_hashed_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    snaps = _write(tmp_path, _prices(60, 4, 0.05, 0.0, 3))
    out = tmp_path / "sigma.json"
    args = ["--snapshots-dir", str(snaps), "--window-start-ts", str(T0), "--window-end-ts", str(T0 + 28 * DAY),
            "--output-json", str(out), "--synthetic"]
    assert pdisp.main(args) == 0
    res = json.loads(out.read_text(encoding="utf-8"))
    assert res["synthetic"] is True and res["titles"] == 60 and res["week"]["windows"] == 4
    assert res["week"]["sigma_window"] == pytest.approx(0.05, rel=0.2)
    assert hashlib.sha256(out.read_bytes()).hexdigest() in capsys.readouterr().out
    with pytest.raises(FileExistsError):
        pdisp.main(args)


def test_real_data_needs_the_approved_criteria(tmp_path: Path) -> None:
    snaps = _write(tmp_path, _prices(5, 1, 0.05, 0.0, 3))
    criteria = tmp_path / "criteria.md"
    criteria.write_text("approved", encoding="utf-8")
    base = ["--snapshots-dir", str(snaps), "--window-start-ts", str(T0), "--window-end-ts", str(T0 + 7 * DAY),
            "--output-json", str(tmp_path / "o.json")]
    with pytest.raises(SystemExit):
        pdisp.main(base)
    with pytest.raises(SystemExit):
        pdisp.main([*base, "--criteria", str(criteria), "--criteria-sha256", "0" * 64])
    assert not (tmp_path / "o.json").exists()
