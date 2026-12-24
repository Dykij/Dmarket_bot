"""Minimal validator for the DMarket OpenAPI subset in tests/fixtures/dmarket_spec_v2.json."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SPEC: dict[str, Any] = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "dmarket_spec_v2.json").read_text(encoding="utf-8")
)
# Not in the fixture yet: taken by hand on 2026-12-24 from a public copy of the spec
# (artifacts.apis.io/dmarket/openapi/dmarket-buy-items-api-openapi.yml, MarketAPI_GetTargetsByTitle).
# Remove it when the fixture is regenerated from the full spec.
_STRING = {"type": "string"}
SPEC["paths"]["/marketplace-api/v1/targets-by-title/{game_id}/{title}"] = {"get": {
    "parameters": [],
    "responses": {"200": {"content": {"application/json": {"schema": {"type": "object", "properties": {
        "orders": {"type": "array", "items": {"type": "object", "properties": {
            "amount": {"type": "string", "format": "uint64"}, "price": _STRING, "title": _STRING,
            "attributes": {"type": "object"},
        }}},
    }}}}}},
}}
_INT_FORMATS = ("int32", "int64", "uint64")


def operation(method: str, path: str) -> dict[str, Any] | None:
    for template, operations in SPEC["paths"].items():
        if re.fullmatch(re.sub(r"\\{\w+\\}", "[^/]+", re.escape(template)), path):
            return operations.get(method.lower())
    return None


def _resolve(schema: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        schema = SPEC["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    return schema


def validate(value: Any, schema: dict[str, Any], *, strict: bool, at: str = "$") -> list[str]:
    """Return mismatches. strict=True also rejects fields absent from the spec (for requests)."""
    schema = _resolve(schema)
    if value is None and not strict:
        return []  # live answers send null for empty optional fields (inventory read 2026-11-15)
    if "allOf" in schema:
        return [e for sub in schema["allOf"] for e in validate(value, sub, strict=False, at=at)]
    kind = schema.get("type") or ("object" if "properties" in schema else None)
    # 64-bit integers are strings in the spec; protobuf JSON accepts a number as input too
    is_int = schema.get("format") in _INT_FORMATS or kind == "integer"
    if is_int:
        if isinstance(value, bool) or not str(value).lstrip("-").isdigit():
            return [f"{at}: {value!r} is not an integer"]
        number = int(value)
        if number < schema.get("minimum", number) or number > schema.get("maximum", number):
            return [f"{at}: {number} is out of range"]
        return []
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{at}: expected object, got {type(value).__name__}"]
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        errors = [f"{at}.{k}: required field is missing" for k in schema.get("required", []) if value.get(k) is None]
        for key, item in value.items():
            if key in props:
                errors += validate(item, props[key], strict=strict, at=f"{at}.{key}")
            elif isinstance(extra, dict):
                errors += validate(item, extra, strict=strict, at=f"{at}.{key}")
            elif strict:
                errors.append(f"{at}.{key}: field is not in the spec")
        return errors
    if kind == "array":
        if not isinstance(value, list):
            return [f"{at}: expected array, got {type(value).__name__}"]
        return [e for i, v in enumerate(value) for e in validate(v, schema["items"], strict=strict, at=f"{at}[{i}]")]
    expected = {"string": str, "boolean": bool, "number": (int, float)}.get(kind or "")
    if expected and not isinstance(value, expected):
        return [f"{at}: expected {kind}, got {type(value).__name__} {value!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at}: {value!r} is not one of {schema['enum']}"]
    return []


def request_errors(method: str, path: str, query: dict[str, str], body: Any) -> list[str]:
    op = operation(method, path)
    if op is None:
        return [f"{method} {path}: not in the spec"]
    params = {p["name"]: p for p in op["parameters"]}
    errors = [f"query {n}: required" for n, p in params.items() if p.get("required") and n not in query]
    for name, value in query.items():
        if name not in params:
            errors.append(f"query {name}: not in the spec")
        else:
            errors += validate(value, params[name]["schema"], strict=True, at=f"query {name}")
    if "requestBody" in op:
        content = next(iter(op["requestBody"]["content"].values()))
        errors += validate(body, content["schema"], strict=True, at="body")
    elif body is not None:
        errors.append("body: the endpoint takes no body")
    return errors


def response_errors(method: str, path: str, payload: Any) -> list[str]:
    op = operation(method, path)
    assert op is not None, f"{method} {path} is not in the spec"
    content = next(iter(op["responses"]["200"]["content"].values()))
    return validate(payload, content["schema"], strict=False)
