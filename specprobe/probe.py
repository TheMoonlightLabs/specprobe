"""Deterministic OpenAPI 3.x parser, HTTP endpoint prober, and SLA verifier."""

from __future__ import annotations

import hashlib
import json
import math
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

from .schema import validate_json_schema


@dataclass(frozen=True)
class EndpointSpec:
    method: str
    path: str
    expected_status: int
    schema: dict[str, Any] | None = None
    operation_id: str | None = None


@dataclass(frozen=True)
class ProbeResult:
    method: str
    path: str
    ok: bool
    status: int | None
    latency_ms: float
    errors: list[str] = field(default_factory=list)
    sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SlaReport:
    base_url: str
    ok: bool
    total_probes: int
    passed_probes: int
    p95_ms: float
    max_p95_ms: float
    results: list[ProbeResult]

    def to_dict(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "ok": self.ok,
            "total_probes": self.total_probes,
            "passed_probes": self.passed_probes,
            "p95_ms": round(self.p95_ms, 2),
            "max_p95_ms": self.max_p95_ms,
            "results": [r.to_dict() for r in self.results],
        }


def parse_openapi(spec: dict[str, Any]) -> list[EndpointSpec]:
    """Extract testable GET/HEAD/POST endpoints (without required path params) from OpenAPI 3.x."""
    endpoints: list[EndpointSpec] = []
    paths = spec.get("paths", {})
    for path, methods in paths.items():
        if "{" in path or not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            m = method.upper()
            if m not in {"GET", "HEAD"} or not isinstance(op, dict):
                continue
            responses = op.get("responses", {})
            expected_status = 200
            schema = None
            for code_str in ("200", "201", "204"):
                if code_str in responses:
                    expected_status = int(code_str)
                    resp_obj = responses[code_str]
                    content = resp_obj.get("content", {})
                    json_ct = content.get("application/json", {})
                    if isinstance(json_ct, dict) and isinstance(json_ct.get("schema"), dict):
                        schema = json_ct["schema"]
                    break
            endpoints.append(
                EndpointSpec(
                    method=m,
                    path=path,
                    expected_status=expected_status,
                    schema=schema,
                    operation_id=op.get("operationId"),
                )
            )
    return endpoints


def probe_endpoint(
    base_url: str,
    method: str,
    path: str,
    *,
    expected_status: int = 200,
    schema: dict[str, Any] | None = None,
    root_spec: dict[str, Any] | None = None,
    timeout_s: float = 5.0,
) -> ProbeResult:
    """Probe a single HTTP endpoint and validate status + JSON schema."""
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    req = urllib.request.Request(url, method=method.upper(), headers={"Accept": "application/json"})
    t0 = time.perf_counter()
    status: int | None = None
    body_bytes = b""
    errors: list[str] = []

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            status = resp.status
            body_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        body_bytes = exc.read()
    except Exception as exc:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(method=method.upper(), path=path, ok=False, status=None, latency_ms=round(latency_ms, 2), errors=[str(exc)])

    latency_ms = (time.perf_counter() - t0) * 1000.0
    sha = hashlib.sha256(body_bytes).hexdigest()

    if status != expected_status:
        errors.append(f"expected status {expected_status}, got {status}")

    if schema is not None and method.upper() != "HEAD":
        try:
            payload = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc:
            errors.append(f"invalid JSON response: {exc}")
        else:
            val_errs = validate_json_schema(payload, schema, root=root_spec or schema)
            errors.extend(str(e) for e in val_errs)

    return ProbeResult(
        method=method.upper(),
        path=path,
        ok=len(errors) == 0,
        status=status,
        latency_ms=round(latency_ms, 2),
        errors=errors,
        sha256=sha,
    )


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def probe_sla(
    base_url: str,
    spec: dict[str, Any],
    *,
    max_p95_ms: float = 500.0,
    runs: int = 3,
    timeout_s: float = 5.0,
) -> SlaReport:
    """Run deterministic contract + latency SLA verification across all OpenAPI GET/HEAD endpoints."""
    endpoints = parse_openapi(spec)
    results: list[ProbeResult] = []
    for _ in range(max(1, runs)):
        for ep in endpoints:
            results.append(
                probe_endpoint(
                    base_url,
                    ep.method,
                    ep.path,
                    expected_status=ep.expected_status,
                    schema=ep.schema,
                    root_spec=spec,
                    timeout_s=timeout_s,
                )
            )
    latencies = [r.latency_ms for r in results]
    p95 = _percentile(latencies, 95.0)
    passed = sum(1 for r in results if r.ok)
    ok = len(results) > 0 and passed == len(results) and p95 <= max_p95_ms
    return SlaReport(
        base_url=base_url,
        ok=ok,
        total_probes=len(results),
        passed_probes=passed,
        p95_ms=round(p95, 2),
        max_p95_ms=max_p95_ms,
        results=results,
    )
