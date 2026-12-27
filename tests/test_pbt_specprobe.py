"""Property-based test & invariant suite for specprobe (zero external dependencies)."""

from __future__ import annotations

import random
import string
import unittest

from specprobe.probe import parse_openapi
from specprobe.schema import validate_json_schema


def _rand_str(rng: random.Random, min_len: int = 0, max_len: int = 16) -> str:
    n = rng.randint(min_len, max_len)
    return "".join(rng.choice(string.ascii_letters + string.digits + "_-") for _ in range(n))


class TestSpecprobePBT(unittest.TestCase):
    """Seeded property-based invariants for validate_json_schema and parse_openapi."""

    def test_valid_generated_objects_always_pass(self) -> None:
        schema = {
            "type": "object",
            "required": ["id", "score", "active", "tags"],
            "properties": {
                "id": {"type": "integer", "minimum": 0, "maximum": 10000},
                "score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                "active": {"type": "boolean"},
                "tags": {"type": "array", "items": {"type": "string"}},
            },
        }
        rng = random.Random(42)
        for _ in range(250):
            inst = {
                "id": rng.randint(0, 10000),
                "score": rng.uniform(0.0, 1.0),
                "active": rng.choice([True, False]),
                "tags": [_rand_str(rng, 1, 10) for _ in range(rng.randint(0, 6))],
            }
            errs = validate_json_schema(inst, schema)
            self.assertEqual(errs, [], f"Valid instance failed: {inst!r} -> {errs}")

    def test_bool_never_accepted_as_integer_or_number(self) -> None:
        for t in ("integer", "number"):
            schema = {"type": t}
            for b in (True, False):
                errs = validate_json_schema(b, schema)
                self.assertGreater(len(errs), 0, f"Bool {b} must not satisfy type={t}")

    def test_missing_required_field_always_fails(self) -> None:
        required_keys = ["a", "b", "c", "d"]
        schema = {
            "type": "object",
            "required": required_keys,
            "properties": {k: {"type": "integer"} for k in required_keys},
        }
        rng = random.Random(101)
        for _ in range(150):
            drop_k = rng.choice(required_keys)
            inst = {k: rng.randint(-100, 100) for k in required_keys if k != drop_k}
            errs = validate_json_schema(inst, schema)
            self.assertGreater(len(errs), 0, f"Missing required key {drop_k!r} should fail")

    def test_validation_is_deterministic_across_repeated_runs(self) -> None:
        schema = {
            "type": "object",
            "required": ["status", "count"],
            "properties": {
                "status": {"type": "string", "enum": ["ok", "degraded", "down"]},
                "count": {"type": "integer", "minimum": 0},
            },
        }
        rng = random.Random(7)
        for _ in range(150):
            inst = {
                "status": rng.choice(["ok", "degraded", "down", "invalid", 123, None]),
                "count": rng.choice([-5, 0, 10, "NaN", True]),
            }
            e1 = [str(e) for e in validate_json_schema(inst, schema)]
            e2 = [str(e) for e in validate_json_schema(inst, schema)]
            self.assertEqual(e1, e2, "Validation must be strictly deterministic")

    def test_circular_ref_terminates_with_error(self) -> None:
        schema = {
            "$defs": {"loop": {"$ref": "#/$defs/loop"}},
            "$ref": "#/$defs/loop",
        }
        errs = validate_json_schema({}, schema)
        self.assertGreater(len(errs), 0)
        self.assertTrue(any("Circular" in e.message for e in errs))

    def test_parse_openapi_skips_templated_paths_and_non_get_head(self) -> None:
        rng = random.Random(99)
        for _ in range(50):
            paths = {}
            expected_count = 0
            for i in range(rng.randint(1, 10)):
                templated = rng.choice([True, False])
                p = f"/items/{{id{i}}}" if templated else f"/v1/res{i}"
                method = rng.choice(["get", "head", "post", "delete"])
                paths[p] = {method: {"responses": {"200": {"description": "ok"}}}}
                if not templated and method in ("get", "head"):
                    expected_count += 1
            eps = parse_openapi({"openapi": "3.0.0", "paths": paths})
            self.assertEqual(len(eps), expected_count)
            for ep in eps:
                self.assertNotIn("{", ep.path)
                self.assertIn(ep.method, ("GET", "HEAD"))


if __name__ == "__main__":
    unittest.main()
