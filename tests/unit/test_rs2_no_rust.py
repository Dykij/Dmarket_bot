"""Tests for rs2: verify Rust removal and Python PyNaCl/parser characterization."""

from __future__ import annotations

from pathlib import Path

import pytest
from nacl.signing import SigningKey

import src.api.dmarket_parser as dp
from src.api.dmarket_api_client.core import DMarketAPIClient


def test_t1_no_has_rust_parser_attr() -> None:
    assert not hasattr(dp, "HAS_RUST_PARSER")


def test_t2_client_has_no_rust_signer_attrs() -> None:
    client = DMarketAPIClient("0" * 64, "0" * 64)
    assert not hasattr(client, "_has_rust_signer")
    assert not hasattr(client, "_rust_signer")


def test_t3_no_dmarket_parser_rs_in_src() -> None:
    src_root = Path(__file__).resolve().parents[2] / "src"
    hits = [
        str(p.relative_to(src_root))
        for p in src_root.rglob("*.py")
        if "dmarket_parser_rs" in p.read_text(encoding="utf-8")
    ]
    assert hits == [], f"Found dmarket_parser_rs references in src: {hits}"


def test_t4_signature_characterization() -> None:
    sk = SigningKey(bytes([7]) * 32)
    pub_hex = sk.verify_key.encode().hex()
    priv_hex = sk.encode().hex()
    client = DMarketAPIClient(pub_hex, priv_hex)

    combos = [
        (
            "GET",
            "/exchange/v1/customized-fees?gameId=a8db&limit=20&offset=0",
            "",
            "1796000000",
            "0d96565bca7cb7343b2952e4ce6ac4fec559d75897a94f14e3354ddb9b2aeabd041a7f852d237bd870be09340aff5b934d85769beb3fa0083e98a2b3fa236e0f",
        ),
        (
            "POST",
            "/marketplace-api/v1/aggregated-prices",
            '{"limit":100,"filter":{"game":"a8db"}}',
            "1796000001",
            "287e6b2f8a913e117b593099a73cd4806c83a89988e16a7392a4887eaabc1af195e908ebf570e207802f7b59cb733c6a1ef3b322e1d7592ccc734ac64b236f06",
        ),
        (
            "GET",
            "/account/v1/balance",
            "",
            "1796000002",
            "962bb79525b063e024fc2bd7b9e2360ad05c58039f8943e1a13c9bded2daf01cadcfe27c1276a64ed45f2a3e31aea037c72348ef08e917f17fa30c57428a7200",
        ),
    ]
    for method, path, body, ts, expected_hex in combos:
        assert client._generate_signature(method, path, body, ts) == expected_hex


def test_t5_parse_aggregated_prices_string_cents_to_usd() -> None:
    raw = '{"aggregatedPrices": [{"title": "T", "orderBestPrice": {"Amount": "1550"}, "offerBestPrice": {"Amount": "2575"}}]}'
    res = dp.parse_aggregated_prices(raw)
    assert len(res) == 1
    assert res[0]["best_bid"] == pytest.approx(15.5)
    assert res[0]["best_ask"] == pytest.approx(25.75)
