"""Strict checking of Claude's JSON against the schema it was asked for.

Structured outputs constrain the answer, but nothing Claude sends is trusted: the answer is
checked again here. Only the keywords below are understood, and a schema using any other is
refused when it is checked, so no constraint is ever silently ignored.

Objects (``properties``, ``required``, no other keys), arrays (``items``), strings, integers,
numbers, booleans, and ``enum``.
"""

from collections.abc import Mapping
from typing import Any, cast

from fplbot.explain.api import JsonSchema

_UNDERSTOOD = frozenset(
    {"type", "properties", "required", "additionalProperties", "items", "enum", "description"}
)


def conforms(value: object, schema: JsonSchema) -> bool:
    if unknown := set(schema) - _UNDERSTOOD:
        raise ValueError(f"unsupported schema keywords: {sorted(unknown)}")
    if "enum" in schema and not any(
        value == option and type(value) is type(option) for option in schema["enum"]
    ):
        return False
    match schema.get("type"):
        case "object":
            if schema.get("additionalProperties") is not False:
                raise ValueError("a strict object schema sets additionalProperties to false")
            if not isinstance(value, dict):
                return False
            items = cast(dict[str, Any], value)
            properties: Mapping[str, JsonSchema] = schema.get("properties", {})
            return set(schema.get("required", ())) <= items.keys() <= properties.keys() and all(
                conforms(item, properties[key]) for key, item in items.items()
            )
        case "array":
            return isinstance(value, list) and all(
                conforms(item, schema["items"]) for item in cast(list[object], value)
            )
        case "string":
            return isinstance(value, str)
        case "integer":
            return type(value) is int
        case "number":
            return type(value) in (int, float)
        case "boolean":
            return isinstance(value, bool)
        case None if "enum" in schema:
            return True
        case other:
            raise ValueError(f"unsupported schema type: {other}")
