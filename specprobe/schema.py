"""Deterministic JSON Schema (OpenAPI 3.x subset) validator with zero dependencies."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ValidationError:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path or '$'}: {self.message}"


def _resolve_ref(ref: str, root: dict[str, Any], seen: set[str]) -> dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Only local '#/' $ref is supported, got: {ref}")
    if ref in seen:
        raise ValueError(f"Circular $ref detected: {ref}")
    seen.add(ref)
    parts = ref[2:].split("/")
    node: Any = root
    for part in parts:
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            raise ValueError(f"Unresolvable $ref: {ref}")
    if not isinstance(node, dict):
        raise ValueError(f"$ref target must be an object schema: {ref}")
    return node


def _check_type(value: Any, expected: str) -> bool:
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


MAX_VALIDATION_DEPTH = 64
MAX_PATTERN_LENGTH = 256


def validate_json_schema(
    instance: Any,
    schema: dict[str, Any],
    *,
    root: dict[str, Any] | None = None,
    path: str = "$",
    _seen_refs: set[str] | None = None,
    _depth: int = 0,
) -> list[ValidationError]:
    """Validate `instance` against `schema` and return a list of ValidationError."""
    if _depth > MAX_VALIDATION_DEPTH:
        return [ValidationError(path, f"maximum validation depth ({MAX_VALIDATION_DEPTH}) exceeded")]
    if root is None:
        root = schema
    if _seen_refs is None:
        _seen_refs = set()

    errors: list[ValidationError] = []

    if "$ref" in schema:
        try:
            target = _resolve_ref(schema["$ref"], root, set(_seen_refs))
        except ValueError as exc:
            return [ValidationError(path, str(exc))]
    if "$ref" in schema:
        try:
            target = _resolve_ref(schema["$ref"], root, set(_seen_refs))
        except ValueError as exc:
            return [ValidationError(path, str(exc))]
        # Merge sibling keywords if present (OpenAPI 3.1 / JSON Schema 2020-12 support)
        # Validate target first, then validate sibling assertions
        merged_errs = validate_json_schema(
            instance,
            target,
            root=root,
            path=path,
            _seen_refs=_seen_refs | {schema["$ref"]},
            _depth=_depth + 1,
        )
        if len(schema) > 1:
            rest = {k: v for k, v in schema.items() if k != "$ref"}
            merged_errs.extend(
                validate_json_schema(
                    instance,
                    rest,
                    root=root,
                    path=path,
                    _seen_refs=_seen_refs | {schema["$ref"]},
                    _depth=_depth + 1,
                )
            )
        return merged_errs

    if "const" in schema and instance != schema["const"]:
        errors.append(ValidationError(path, f"expected const {schema['const']!r}, got {instance!r}"))

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(ValidationError(path, f"value {instance!r} not in enum {schema['enum']!r}"))

    if "type" in schema:
        expected_types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_check_type(instance, t) for t in expected_types):
            errors.append(ValidationError(path, f"expected type {schema['type']!r}, got {type(instance).__name__}"))
            return errors

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(ValidationError(path, f"string length {len(instance)} < minLength {schema['minLength']}"))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(ValidationError(path, f"string length {len(instance)} > maxLength {schema['maxLength']}"))
        if "pattern" in schema:
            pat = schema["pattern"]
            if not isinstance(pat, str) or len(pat) > MAX_PATTERN_LENGTH:
                errors.append(ValidationError(path, f"pattern length exceeds limit ({MAX_PATTERN_LENGTH})"))
            else:
                try:
                    if re.search(pat, instance) is None:
                        errors.append(ValidationError(path, f"string does not match pattern {pat!r}"))
                except re.error as exc:
                    errors.append(ValidationError(path, f"invalid regex pattern {pat!r}: {exc}"))

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(ValidationError(path, f"value {instance} < minimum {schema['minimum']}"))
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(ValidationError(path, f"value {instance} > maximum {schema['maximum']}"))
        if "exclusiveMinimum" in schema:
            ex_min = schema["exclusiveMinimum"]
            if isinstance(ex_min, bool):
                if ex_min and "minimum" in schema and instance <= schema["minimum"]:
                    errors.append(ValidationError(path, f"value {instance} <= exclusiveMinimum {schema['minimum']}"))
            elif instance <= ex_min:
                errors.append(ValidationError(path, f"value {instance} <= exclusiveMinimum {ex_min}"))
        if "exclusiveMaximum" in schema:
            ex_max = schema["exclusiveMaximum"]
            if isinstance(ex_max, bool):
                if ex_max and "maximum" in schema and instance >= schema["maximum"]:
                    errors.append(ValidationError(path, f"value {instance} >= exclusiveMaximum {schema['maximum']}"))
            elif instance >= ex_max:
                errors.append(ValidationError(path, f"value {instance} >= exclusiveMaximum {ex_max}"))
        if "multipleOf" in schema:
            mult = schema["multipleOf"]
            if mult > 0:
                quot = instance / mult
                if abs(quot - round(quot)) > 1e-9:
                    errors.append(ValidationError(path, f"value {instance} is not a multipleOf {mult}"))

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(ValidationError(path, f"array length {len(instance)} < minItems {schema['minItems']}"))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(ValidationError(path, f"array length {len(instance)} > maxItems {schema['maxItems']}"))
        if schema.get("uniqueItems") is True:
            # Check unique items
            seen_items = []
            for it in instance:
                if it in seen_items:
                    errors.append(ValidationError(path, f"array items must be unique, duplicate found: {it!r}"))
                    break
                seen_items.append(it)
        if "items" in schema and isinstance(schema["items"], dict):
            for idx, item in enumerate(instance):
                errors.extend(validate_json_schema(item, schema["items"], root=root, path=f"{path}[{idx}]", _depth=_depth + 1))

    if isinstance(instance, dict):
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            errors.append(ValidationError(path, f"object properties count {len(instance)} < minProperties {schema['minProperties']}"))
        if "maxProperties" in schema and len(instance) > schema["maxProperties"]:
            errors.append(ValidationError(path, f"object properties count {len(instance)} > maxProperties {schema['maxProperties']}"))
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(ValidationError(path, f"missing required property {req!r}"))
        props = schema.get("properties", {})
        additional_schema = schema.get("additionalProperties", True)
        for key, val in instance.items():
            if key in props:
                errors.extend(validate_json_schema(val, props[key], root=root, path=f"{path}.{key}", _depth=_depth + 1))
            elif additional_schema is False:
                errors.append(ValidationError(f"{path}.{key}", "additionalProperties is false"))
            elif isinstance(additional_schema, dict):
                errors.extend(validate_json_schema(val, additional_schema, root=root, path=f"{path}.{key}", _depth=_depth + 1))

    if "allOf" in schema:
        for sub in schema["allOf"]:
            errors.extend(validate_json_schema(instance, sub, root=root, path=path, _depth=_depth + 1))

    if "anyOf" in schema:
        if not any(not validate_json_schema(instance, sub, root=root, path=path, _depth=_depth + 1) for sub in schema["anyOf"]):
            errors.append(ValidationError(path, "value did not match anyOf schemas"))

    if "oneOf" in schema:
        matches = sum(1 for sub in schema["oneOf"] if not validate_json_schema(instance, sub, root=root, path=path, _depth=_depth + 1))
        if matches != 1:
            errors.append(ValidationError(path, f"value matched {matches} schemas in oneOf (expected 1)"))

    if "not" in schema:
        if not validate_json_schema(instance, schema["not"], root=root, path=path):
            errors.append(ValidationError(path, "value must not match schema specified in 'not'"))

    return errors
