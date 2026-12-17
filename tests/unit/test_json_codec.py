"""The DMarket client signs and sends one and the same JSON text."""

from __future__ import annotations

import importlib
import sys

import pytest

from src.api.dmarket_api_client import json_codec

BODY = {"offers": [{"offerId": "o-1", "priceCents": 1234, "name": "★ Нож | Doppler (Factory New)"}], "n": None}


@pytest.fixture(params=[(), ("msgspec",), ("msgspec", "orjson")], ids=["msgspec", "orjson", "stdlib"])
def codec(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    for name in request.param:
        monkeypatch.setitem(sys.modules, name, None)  # makes `import name` raise ImportError
    yield importlib.reload(json_codec)
    monkeypatch.undo()
    importlib.reload(json_codec)


def test_every_encoder_gives_the_same_text(codec) -> None:
    assert codec._dumps(BODY) == (
        '{"offers":[{"offerId":"o-1","priceCents":1234,"name":"★ Нож | Doppler (Factory New)"}],"n":null}'
    )


def test_bytes_and_text_decode_alike(codec) -> None:
    text = codec._dumps(BODY)
    assert codec._loads(text) == codec._loads(text.encode()) == BODY


@pytest.mark.parametrize("broken", [b"{", "", b"<html>502</html>"])
def test_broken_answer_raises(codec, broken) -> None:
    with pytest.raises(Exception):  # noqa: B017  (each library has its own error class)
        codec._loads(broken)
