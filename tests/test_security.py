"""Security hardening tests for specprobe (SSRF, redirect block, response cap, depth & regex limits)."""

from __future__ import annotations

import unittest
from specprobe.probe import probe_endpoint
from specprobe.schema import MAX_PATTERN_LENGTH, MAX_VALIDATION_DEPTH, validate_json_schema


class TestSpecprobeSecurity(unittest.TestCase):
    def test_blocks_file_scheme(self) -> None:
        res = probe_endpoint("file:///etc", "GET", "/passwd", allow_private=True)
        self.assertFalse(res.ok)
        self.assertTrue(any("blocked unsupported URL scheme" in e for e in res.errors))

    def test_blocks_private_ip_when_allow_private_false(self) -> None:
        res = probe_endpoint("http://127.0.0.1:9", "GET", "/health", allow_private=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("SSRF blocked" in e for e in res.errors))

    def test_blocks_metadata_ip_when_allow_private_false(self) -> None:
        res = probe_endpoint("http://169.254.169.254", "GET", "/latest/meta-data/", allow_private=False)
        self.assertFalse(res.ok)
        self.assertTrue(any("SSRF blocked" in e for e in res.errors))

    def test_schema_max_depth_prevents_recursion_dos(self) -> None:
        nested: dict = {"v": 1}
        schema: dict = {"type": "object", "properties": {"v": {"type": "integer"}}}
        for _ in range(MAX_VALIDATION_DEPTH + 10):
            nested = {"child": nested}
            schema = {"type": "object", "properties": {"child": schema}}
        errs = validate_json_schema(nested, schema)
        self.assertTrue(any("maximum validation depth" in str(e) for e in errs))

    def test_schema_rejects_oversized_and_invalid_regex(self) -> None:
        errs_long = validate_json_schema("abc", {"type": "string", "pattern": "a" * (MAX_PATTERN_LENGTH + 1)})
        self.assertTrue(any("pattern length exceeds limit" in str(e) for e in errs_long))

        errs_bad = validate_json_schema("abc", {"type": "string", "pattern": "[unclosed"})
        self.assertTrue(any("invalid regex pattern" in str(e) for e in errs_bad))


if __name__ == "__main__":
    unittest.main()
