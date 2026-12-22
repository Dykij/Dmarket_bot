"""Collected sales and fees for the backtest: known answers, no look-ahead, dedupe across runs."""

from __future__ import annotations

import gzip
import json
from pathlib import Path


from backtest.collected_data import (
    FeesTimeline,
    SaleRow,
    build_sales_index,
    load_collected_dir,
    parse_sales_rows,
)
from backtest.fake_client import FakeDMarketClient

DAY = 86400


def _row(name: str, date: int, price: str, tx: str = "Offer") -> SaleRow:
    return SaleRow(name=name, date=date, price=float(price), tx=tx)


# --- parsing -----------------------------------------------------------------


def test_parse_reads_dollars_and_counts_bad_rows():
    lines = [
        "name,date,price,type",
        "AK | X,1000,11.94,Offer",
        "AK | X,1001,0,Offer",          # price must be > 0
        "AK | X,abc,5.00,Offer",        # date must be numeric
        "AK | X,1003,nan,Target",       # not finite
        "AK | X,1004,8.33,Target",
    ]
    rows, bad = parse_sales_rows(lines)
    assert [(r.date, r.price, r.tx) for r in rows] == [(1000, 11.94, "Offer"), (1004, 8.33, "Target")]
    assert bad == 3


# --- index: visibility and dedupe ---------------------------------------------


def test_sale_is_hidden_until_its_run_ended():
    # sale happened at 100, first collected by the run that ended at 500
    idx = build_sales_index([(500, "r1", [_row("X", 100, "10")], None)])
    assert idx.sales_for("X", at=499) == []
    got = idx.sales_for("X", at=500)
    assert [s["price"] for s in got] == [10.0]


def test_sale_dated_after_query_time_is_never_returned():
    idx = build_sales_index([(500, "r1", [_row("X", 600, "10")], None)])
    assert idx.sales_for("X", at=700) != []  # visible once date <= at and collected
    assert idx.sales_for("X", at=550) == []  # collected at 500 but dated 600: not yet happened


def test_overlapping_runs_do_not_double_count_but_identical_sales_in_one_run_do():
    s = _row("X", 100, "10")
    s2 = _row("X", 200, "12")
    runs = [
        (500, "r1", [s], None),          # run 1 saw S once
        (1000, "r2", [s, s, s2], None),  # run 2 overlaps: S seen twice, S2 is new
    ]
    idx = build_sales_index(runs)
    # at 600 only run 1 is known: one S
    assert len(idx.sales_for("X", at=600)) == 1
    # at 1000 run 2 is known: S counted 2 times (two sales in one run), S2 once, no third S
    got = idx.sales_for("X", at=1000)
    assert sorted(x["date"] for x in got) == [100, 100, 200]


def test_newest_first_and_limit_and_days_window():
    rows = [_row("X", t, "1") for t in (100, 200, 300)]
    idx = build_sales_index([(400, "r1", rows, None)])
    assert [x["date"] for x in idx.sales_for("X", at=400, limit=2)] == [300, 200]
    # days window: at=400, days=0 keeps nothing older than 400
    assert idx.sales_for("X", at=400, days=0) == []


def test_side_mapping_matches_bot_convention():
    idx = build_sales_index([(10, "r", [_row("X", 1, "2", "Offer"), _row("X", 2, "2", "Target")], None)])
    sides = {x["date"]: x["side"] for x in idx.sales_for("X", at=10)}
    assert sides == {1: 1, 2: -1}


# --- fees --------------------------------------------------------------------


def test_fees_use_latest_run_that_ended_before_query():
    f1 = {"defaultFee": {"fraction": "0.1"}, "reducedFees": []}
    f2 = {"defaultFee": {"fraction": "0.05"}, "reducedFees": []}
    tl = FeesTimeline([(100, f1), (200, f2)])
    assert tl.at(50) is None
    assert tl.at(150) == f1
    assert tl.at(200) == f2


# --- loader from files -------------------------------------------------------


def _write_run(root: Path, run_id: int, start: int, end_iso: str, duration_s: float, sales: list[str], fees: dict | None):
    d = root / "2026" / "12" / "20"
    d.mkdir(parents=True, exist_ok=True)
    tag = f"run{run_id}-a1"
    (d / f"run_{tag}.json").write_text(json.dumps({
        "run_id": str(run_id), "tag": tag, "exit_code": 0, "duration_s": duration_s,
        "end_utc": end_iso,
    }), encoding="utf-8")
    body = "name,date,price,type\n" + "".join(sales)
    with gzip.open(d / f"sales_{tag}.csv.gz", "wt", encoding="utf-8") as f:
        f.write(body)
    if fees is not None:
        (d / f"fees_{tag}.json").write_text(json.dumps({"fees": fees, "fees_error": ""}), encoding="utf-8")


def test_loader_reads_files_dedupes_and_skips_pilot(tmp_path: Path):
    from datetime import datetime, timezone

    end1 = datetime(2026, 12, 20, 1, 0, tzinfo=timezone.utc)
    end2 = datetime(2026, 12, 20, 7, 0, tzinfo=timezone.utc)
    pilot_end = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
    fees = {"defaultFee": {"fraction": "0.1"}, "reducedFees": []}
    t1 = int(end1.timestamp())
    t2 = int(end2.timestamp())
    d0 = t1 - 3600          # a sale an hour before run 1 ended
    d1 = t2 - 1800          # a sale half an hour before run 2 ended
    _write_run(tmp_path, 37779348800, 0, pilot_end.isoformat(), 900.0,
               [f"X,{d0},99.00,Offer\n"], fees)        # pilot: 15 min, must be skipped
    _write_run(tmp_path, 37779348900, 0, end1.isoformat(), 20700.0,
               [f"X,{d0},10.00,Offer\n"], fees)
    _write_run(tmp_path, 37779349000, 0, end2.isoformat(), 20700.0,
               [f"X,{d0},10.00,Offer\n", f"X,{d0},10.00,Offer\n", f"X,{d1},12.00,Target\n"], fees)
    idx, fees_tl, stats = load_collected_dir(tmp_path, min_run_id=37779348000, min_duration_s=20700.0)
    assert stats["runs_used"] == 2
    assert stats["runs_skipped_short"] == 1
    assert [x["price"] for x in idx.sales_for("X", at=t1)] == [10.0]
    got = idx.sales_for("X", at=t2)
    assert sorted(x["price"] for x in got) == [10.0, 10.0, 12.0]  # 99.00 pilot row never appears
    assert fees_tl.at(t1 - 1) is None
    assert fees_tl.at(t1) == fees


# --- client integration ------------------------------------------------------


async def test_client_returns_visible_sales_and_fees_only():
    idx = build_sales_index([(500, "r1", [_row("X", 100, "10")], None)])
    tl = FeesTimeline([(500, {"defaultFee": {"fraction": "0.05"}, "reducedFees": []})])
    client = FakeDMarketClient(lambda: 0.0, sales_index=idx, fees_timeline=tl)

    client.set_tick(499, {})
    assert await client.get_last_sales("a8db", "X", days=7, limit=20) == []
    fees_before = await client.get_customized_fees_all("a8db")
    assert fees_before == {"defaultFee": {}, "reducedFees": []}

    client.set_tick(500, {})
    sales = await client.get_last_sales("a8db", "X", days=7, limit=20)
    assert [s["price"] for s in sales] == [10.0]
    assert (await client.get_customized_fees_all("a8db"))["defaultFee"]["fraction"] == "0.05"


async def test_client_without_collected_data_keeps_old_behaviour():
    client = FakeDMarketClient(lambda: 0.0)
    assert await client.get_last_sales("a8db", "X") == []
    assert (await client.get_customized_fees_all("a8db"))["defaultFee"]["fraction"] == "0.1"
