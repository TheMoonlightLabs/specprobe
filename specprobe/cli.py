"""CLI entrypoint for specprobe."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .probe import probe_sla


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="specprobe", description="Deterministic OpenAPI/JSON-Schema & SLA verifier")
    sub = parser.add_subparsers(dest="command", required=True)

    chk = sub.add_parser("check", help="Verify a live base URL against an OpenAPI JSON spec")
    chk.add_argument("spec", type=Path, help="Path to OpenAPI 3.x JSON file")
    chk.add_argument("--base-url", required=True, help="Target base URL (e.g. https://api.example.com)")
    chk.add_argument("--max-p95-ms", type=float, default=500.0, help="Max allowed p95 latency in ms (default: 500)")
    chk.add_argument("--runs", type=int, default=3, help="Number of probe passes (default: 3)")
    chk.add_argument("--timeout", type=float, default=5.0, help="Per-request timeout in seconds (default: 5)")
    chk.add_argument("--header", action="append", help="Custom request header in 'Key: Value' format (can be specified multiple times)")
    chk.add_argument("--json", action="store_true", help="Output machine-readable JSON report")

    args = parser.parse_args(argv)
    if args.command == "check":
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        headers = {}
        if args.header:
            for h in args.header:
                if ":" in h:
                    k, v = h.split(":", 1)
                    headers[k.strip()] = v.strip()
        report = probe_sla(
            args.base_url,
            spec,
            max_p95_ms=args.max_p95_ms,
            runs=args.runs,
            timeout_s=args.timeout,
            headers=headers if headers else None,
        )
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            status = "PASS" if report.ok else "FAIL"
            print(f"[{status}] {report.passed_probes}/{report.total_probes} probes passed | p95={report.p95_ms}ms (max {report.max_p95_ms}ms)")
            for r in report.results:
                if not r.ok:
                    print(f"  FAIL {r.method} {r.path}: {'; '.join(r.errors)}")
        return 0 if report.ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
