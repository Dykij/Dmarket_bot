"""Сборщик obi_collector: логика сетки, сбоев и остановки; замороженный список названий."""

import asyncio
import csv
import json
import os
import re
import subprocess
from pathlib import Path

from src.collector import obi_collector as oc

TITLES = Path(oc.__file__).with_name("titles_v1.txt")
TITLES_SHA256 = "980c94fead67eaf9ce8059b061afad6399ea55d602181d326003f05e87a2f523"
WEAR = re.compile(r"\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)$")


def test_selftest_passes():
    oc.selftest()


def test_frozen_titles_list():
    titles, sha = oc.read_titles(TITLES)
    assert sha == TITLES_SHA256, "список названий заморожен на время 6-недельного теста"
    assert len(titles) == 300 and len(set(titles)) == 300
    assert all(WEAR.search(t) for t in titles)
    assert not any(re.match(r"^[a-z][a-z0-9_]*:", t) for t in titles)


def test_repo_root_is_derived_from_file_location():
    assert (oc.REPO / "src" / "collector" / "obi_collector.py").is_file()


def _init_repo(path):
    import subprocess

    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_commit_is_code_commit_not_workflow_sha(tmp_path, monkeypatch):
    head = _init_repo(tmp_path)
    monkeypatch.setattr(oc, "REPO", tmp_path)
    monkeypatch.setenv("GITHUB_SHA", "f" * 40)
    assert oc._git_commit() == head


def test_commit_falls_back_to_github_sha_without_git(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "REPO", tmp_path)
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    assert oc._git_commit() == "a" * 40


class _SalesApi:
    """History of sales per title, newest first; a title mapped to an exception fails."""

    def __init__(self, history):
        self.history = history
        self.calls = []

    async def __call__(self, title, offset):
        self.calls.append((title, offset))
        found = self.history[title]
        if isinstance(found, Exception):
            raise found
        return found[offset : offset + oc.SALES_PAGE]


NOW = 2_000_000


def _sales(n, step=60):
    return [{"date": str(NOW - i * step), "price": "1.5", "txOperationType": "Offer"} for i in range(n)]


def _extra(tmp_path, history, fees=None):
    async def fetch_fees():
        if isinstance(fees, Exception):
            raise fees
        return {"reducedFees": []}

    api = _SalesApi(history)
    asyncio.run(
        oc.collect_extra(api, fetch_fees, list(history), tmp_path, "t", now=lambda: NOW, pause=0, log=lambda *_: None)
    )
    with open(tmp_path / "sales_t.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return api, rows, json.loads((tmp_path / "fees_t.json").read_text(encoding="utf-8"))


def test_sales_are_read_back_to_the_lookback_and_no_further(tmp_path):
    api, rows, extra = _extra(tmp_path, {"A": _sales(100, step=3600), "B": _sales(3), "C": []})
    assert [r["name"] for r in rows] == ["A"] * 25 + ["B"] * 3  # 0..24 hours inclusive
    assert api.calls == [("A", 0), ("A", 20), ("B", 0), ("C", 0)]
    assert rows[0] == {"name": "A", "date": str(NOW), "price": "1.5", "type": "Offer"}
    assert extra["complete"] and extra["titles_ok"] == 3 and extra["fees"] == {"reducedFees": []}


def test_a_burst_of_sales_is_cut_and_reported(tmp_path):
    api, rows, extra = _extra(tmp_path, {"A": _sales(5000, step=1)})
    assert len(api.calls) == oc.SALES_MAX_PAGES and len(rows) == oc.SALES_MAX_PAGES * oc.SALES_PAGE
    assert extra["truncated"] == ["A"]


def test_one_bad_title_and_failed_fees_do_not_stop_the_rest(tmp_path):
    history = {"A": RuntimeError("boom"), "B": _sales(2)}
    _, rows, extra = _extra(tmp_path, history, fees=RuntimeError("no fees"))
    assert len(rows) == 2 and not extra["complete"]
    assert extra["errors"] == {"A": "RuntimeError: boom"} and extra["fees_error"] == "RuntimeError: no fees"


def test_denied_access_stops_the_sales_at_once(tmp_path):
    api, _, extra = _extra(tmp_path, {"A": oc._Err(403), "B": _sales(2)})
    assert len(api.calls) == 1 and not extra["complete"]


def test_cancelled_sales_keep_what_was_read(tmp_path):
    async def fetch_sales(title, _offset):
        if title == "B":
            await asyncio.sleep(3600)
        return [{"date": str(NOW), "price": "1", "txOperationType": "Target"}]

    async def fetch_fees():
        return {}

    async def go():
        task = asyncio.create_task(
            oc.collect_extra(fetch_sales, fetch_fees, ["A", "B"], tmp_path, "t", now=lambda: NOW, pause=0)
        )
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())
    extra = json.loads((tmp_path / "fees_t.json").read_text(encoding="utf-8"))
    assert extra["sales"] == 1 and not extra["complete"]
    assert "Target" in (tmp_path / "sales_t.csv").read_text(encoding="utf-8")


def test_export_publishes_sales_and_fees(tmp_path):
    remote, raw, out = tmp_path / "remote.git", tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    for name in ("snap_t.csv", "ticks_t.csv", "sales_t.csv", "run_t.json", "fees_t.json"):
        (raw / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    script = Path(oc.__file__).with_name("export_data.sh")
    env = {**os.environ, "DATA_BRANCH": "data-v2"}
    for args in (["prepare", str(remote), str(out)], ["export", str(raw), str(out), "t"]):
        subprocess.run(["bash", str(script), *args], check=True, env=env, capture_output=True)
    files = subprocess.run(
        ["git", "-C", str(remote), "ls-tree", "-r", "--name-only", "data-v2"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert {Path(f).name for f in files} == {
        "README.md", "snap_t.csv.gz", "ticks_t.csv.gz", "sales_t.csv.gz", "run_t.json", "fees_t.json",
    }
