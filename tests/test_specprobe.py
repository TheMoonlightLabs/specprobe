import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from specprobe import parse_openapi, probe_sla, validate_json_schema


class TestSchemaValidation(unittest.TestCase):
    def test_valid_object_with_ref(self):
        spec = {
            "components": {
                "schemas": {
                    "Health": {
                        "type": "object",
                        "required": ["status", "uptime_s"],
                        "properties": {
                            "status": {"const": "ok"},
                            "uptime_s": {"type": "number", "minimum": 0},
                        },
                        "additionalProperties": False,
                    }
                }
            }
        }
        errs = validate_json_schema({"status": "ok", "uptime_s": 12.5}, {"$ref": "#/components/schemas/Health"}, root=spec)
        self.assertEqual(errs, [])

    def test_invalid_fields_and_additional_props(self):
        schema = {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "integer", "minimum": 1}},
            "additionalProperties": False,
        }
        errs = validate_json_schema({"id": 0, "extra": True}, schema)
        self.assertEqual(len(errs), 2)

    def test_extended_schema_keywords(self):
        # exclusiveMinimum, exclusiveMaximum, multipleOf
        num_schema = {
            "type": "number",
            "exclusiveMinimum": 10.0,
            "exclusiveMaximum": 20.0,
            "multipleOf": 2.5,
        }
        self.assertEqual(validate_json_schema(15.0, num_schema), [])
        errs1 = validate_json_schema(10.0, num_schema)
        self.assertTrue(any("exclusiveMinimum" in str(e) for e in errs1))
        errs2 = validate_json_schema(20.0, num_schema)
        self.assertTrue(any("exclusiveMaximum" in str(e) for e in errs2))
        errs3 = validate_json_schema(12.0, num_schema)
        self.assertTrue(any("multipleOf" in str(e) for e in errs3))

    def test_array_unique_items(self):
        arr_schema = {"type": "array", "uniqueItems": True}
        self.assertEqual(validate_json_schema([1, 2, 3], arr_schema), [])
        errs = validate_json_schema([1, 2, 1], arr_schema)
        self.assertEqual(len(errs), 1)
        self.assertIn("unique", str(errs[0]))

    def test_additional_properties_schema(self):
        # typed additionalProperties
        obj_schema = {
            "type": "object",
            "additionalProperties": {"type": "integer", "minimum": 0},
        }
        self.assertEqual(validate_json_schema({"a": 1, "b": 2}, obj_schema), [])
        errs = validate_json_schema({"a": "not_an_int"}, obj_schema)
        self.assertEqual(len(errs), 1)

    def test_min_max_properties(self):
        obj_schema = {"type": "object", "minProperties": 2, "maxProperties": 3}
        self.assertEqual(validate_json_schema({"a": 1, "b": 2}, obj_schema), [])
        self.assertEqual(len(validate_json_schema({"a": 1}, obj_schema)), 1)
        self.assertEqual(len(validate_json_schema({"a": 1, "b": 2, "c": 3, "d": 4}, obj_schema)), 1)

    def test_schema_not_keyword(self):
        not_schema = {"not": {"type": "string"}}
        self.assertEqual(validate_json_schema(123, not_schema), [])
        self.assertEqual(len(validate_json_schema("hello", not_schema)), 1)

    def test_ref_with_sibling_constraints(self):
        root = {
            "definitions": {
                "BaseItem": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                }
            }
        }
        schema = {
            "$ref": "#/definitions/BaseItem",
            "required": ["extra"],
        }
        # missing 'extra' should fail via sibling schema
        errs = validate_json_schema({"name": "foo"}, schema, root=root)
        self.assertEqual(len(errs), 1)
        self.assertIn("extra", str(errs[0]))
        # both present should pass
        self.assertEqual(validate_json_schema({"name": "foo", "extra": 1}, schema, root=root), [])


class TestLiveProbe(unittest.TestCase):
    def test_probe_sla_against_local_server(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    body = json.dumps({"status": "ok"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            spec = {
                "openapi": "3.1.0",
                "paths": {
                    "/health": {
                        "get": {
                            "responses": {
                                "200": {
                                    "content": {
                                        "application/json": {
                                            "schema": {
                                                "type": "object",
                                                "required": ["status"],
                                                "properties": {"status": {"const": "ok"}},
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                },
            }
            eps = parse_openapi(spec)
            self.assertEqual(len(eps), 1)
            report = probe_sla(f"http://127.0.0.1:{port}", spec, max_p95_ms=1000.0, runs=2)
            self.assertTrue(report.ok)
            self.assertEqual(report.passed_probes, 2)

            # Test custom header passing
            report_hdr = probe_sla(
                f"http://127.0.0.1:{port}",
                spec,
                max_p95_ms=1000.0,
                runs=1,
                headers={"X-Custom-Auth": "secret123"},
            )
            self.assertTrue(report_hdr.ok)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
