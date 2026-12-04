"""Zero-dependency JSON Schema validator enforcing MyAstro runtime contracts.

Validates canonical charts, dated query contexts, focused evidence packs,
source-first methods, synthesis findings, and consultation journal events.
Supports historical files via `schema_version` compatibility handling.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS_DIR = ROOT / "schemas"

SCHEMA_FILES = {
    "chart": "chart.schema.json",
    "context": "context.schema.json",
    "evidence": "evidence.schema.json",
    "method": "method.schema.json",
    "synthesis": "synthesis.schema.json",
    "event": "event.schema.json",
}


@functools.lru_cache(maxsize=16)
def load_schema(kind: str) -> dict[str, Any]:
    filename = SCHEMA_FILES.get(kind)
    if not filename:
        raise ValueError(f"Unknown schema kind: {kind!r}")
    path = SCHEMAS_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def _resolve_ref(root: dict[str, Any], ref: str) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported external $ref: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _check_format(value: str, fmt: str) -> bool:
    if fmt == "date":
        try:
            return dt.date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False
    if fmt == "date-time":
        try:
            dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            return True
        except ValueError:
            return False
    return True


def _validate_node(value: Any, schema: dict[str, Any], root: dict[str, Any], loc: str, errors: list[str]) -> None:
    if "$ref" in schema:
        _validate_node(value, _resolve_ref(root, schema["$ref"]), root, loc, errors)
        return

    if "allOf" in schema:
        for sub in schema["allOf"]:
            _validate_node(value, sub, root, loc, errors)

    if "anyOf" in schema:
        branch_ok = False
        for sub in schema["anyOf"]:
            sub_errors: list[str] = []
            _validate_node(value, sub, root, loc, sub_errors)
            if not sub_errors:
                branch_ok = True
                break
        if not branch_ok:
            errors.append(f"{loc}: value does not satisfy any allowed schema variant")
            return

    if "const" in schema and value != schema["const"]:
        errors.append(f"{loc}: expected constant {schema['const']!r}, got {value!r}")
        return

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{loc}: {value!r} not in allowed enum {schema['enum']!r}")
        return

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_matches_type(value, t) for t in allowed):
            errors.append(f"{loc}: expected type {expected_type}, got {type(value).__name__}")
            return

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{loc}: string shorter than minLength {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{loc}: string longer than maxLength {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{loc}: string {value[:60]!r} does not match pattern {schema['pattern']!r}")
        if "format" in schema and not _check_format(value, schema["format"]):
            errors.append(f"{loc}: string {value!r} is not a valid {schema['format']}")

    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{loc}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{loc}: {value} > maximum {schema['maximum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errors.append(f"{loc}: {value} >= exclusiveMaximum {schema['exclusiveMaximum']}")

    elif isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{loc}: array has {len(value)} items, minItems is {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{loc}: array has {len(value)} items, maxItems is {schema['maxItems']}")
        if schema.get("uniqueItems"):
            encoded = [json.dumps(x, sort_keys=True, ensure_ascii=False) for x in value]
            if len(encoded) != len(set(encoded)):
                errors.append(f"{loc}: array items must be unique")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                _validate_node(item, item_schema, root, f"{loc}[{idx}]", errors)
                if len(errors) >= 25:
                    return

    elif isinstance(value, dict):
        for req in schema.get("required", ()):
            if req not in value:
                errors.append(f"{loc}: missing required property {req!r}")
        props = schema.get("properties") or {}
        extra_schema = schema.get("additionalProperties", True)
        for key, val in value.items():
            if key in props:
                _validate_node(val, props[key], root, f"{loc}.{key}", errors)
            elif extra_schema is False:
                errors.append(f"{loc}: unexpected property {key!r}")
            elif isinstance(extra_schema, dict):
                _validate_node(val, extra_schema, root, f"{loc}.{key}", errors)
            if len(errors) >= 25:
                return


def validate_document(kind: str, document: Any, *, allow_legacy: bool = True) -> list[str]:
    """Validate `document` against `schemas/{kind}.schema.json` and return error messages."""
    schema = load_schema(kind)
    if allow_legacy and isinstance(document, dict):
        # Support historical v1 charts/contexts lacking v2 provenance fields.
        meta = document.get("__meta__")
        if kind in ("chart", "context") and isinstance(meta, dict) and meta.get("schema_version") == 1:
            schema = {
                **schema,
                "properties": {
                    **schema.get("properties", {}),
                    "__meta__": {
                        **schema["properties"]["__meta__"],
                        "required": [
                            r for r in schema["properties"]["__meta__"].get("required", ())
                            if r not in ("compatibility_patches", "calculation_version", "dasha_year_duration")
                        ],
                    },
                },
            }
    errors: list[str] = []
    _validate_node(document, schema, schema, kind, errors)
    return errors


def enforce_schema(kind: str, document: Any, *, allow_legacy: bool = True) -> None:
    """Raise ValueError when `document` violates the named schema contract."""
    errors = validate_document(kind, document, allow_legacy=allow_legacy)
    if errors:
        joined = "; ".join(errors[:6])
        raise ValueError(f"Schema validation failed for {kind}: {joined}")
