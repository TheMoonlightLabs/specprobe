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
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
