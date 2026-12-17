"""JSON encoder and decoder of the DMarket client.

The body is signed and sent as the same text, so the request and the signature must use one encoder.
msgspec is the fastest; orjson and the standard library are fallbacks with the same compact output.
"""

from __future__ import annotations

import json
from typing import Any

try:
    import msgspec

    def _dumps(obj: Any) -> str:
        return msgspec.json.encode(obj).decode("utf-8")

    def _loads(data: bytes | str) -> Any:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return msgspec.json.decode(data)
except ImportError:
    try:
        import orjson

        def _dumps(obj: Any) -> str:
            return orjson.dumps(obj).decode("utf-8")

        def _loads(data: bytes | str) -> Any:
            if isinstance(data, str):
                data = data.encode("utf-8")
            return orjson.loads(data)
    except ImportError:

        def _dumps(obj: Any) -> str:
            return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)

        def _loads(data: bytes | str) -> Any:
            if isinstance(data, bytes):
                data = data.decode("utf-8")
            return json.loads(data)
