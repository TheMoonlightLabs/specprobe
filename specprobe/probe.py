"""Deterministic OpenAPI 3.x parser, HTTP endpoint prober, and SLA verifier."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

from .schema import validate_json_schema

DEFAULT_MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect blocked ({code} -> {newurl})", headers, fp)


def _validate_target_url(url: str, *, allow_private: bool = False) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"blocked unsupported URL scheme: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise ValueError("URL missing hostname")
    if allow_private:
        return
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for {host!r}: {exc}") from exc
    for _, _, _, _, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ValueError(f"SSRF blocked: {host!r} resolves to non-public IP {ip}")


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
    allow_private: bool = True,
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    follow_redirects: bool = False,
    headers: dict[str, str] | None = None,
) -> ProbeResult:
    """Probe a single HTTP endpoint and validate status + JSON schema."""
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    t0 = time.perf_counter()
    try:
        _validate_target_url(url, allow_private=allow_private)
    except ValueError as exc:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(method=method.upper(), path=path, ok=False, status=None, latency_ms=round(latency_ms, 2), errors=[str(exc)])

    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, method=method.upper(), headers=req_headers)
    opener = urllib.request.build_opener() if follow_redirects else urllib.request.build_opener(_NoRedirectHandler())
    status: int | None = None
    body_bytes = b""
    errors: list[str] = []

    try:
        with opener.open(req, timeout=timeout_s) as resp:
            status = resp.status
            body_bytes = resp.read(max_response_bytes + 1)
            if len(body_bytes) > max_response_bytes:
                errors.append(f"response body exceeded max_response_bytes ({max_response_bytes})")
                body_bytes = body_bytes[:max_response_bytes]
    except urllib.error.HTTPError as exc:
        status = exc.code
        body_bytes = exc.read(max_response_bytes) if exc.fp else b""
    except Exception as exc:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return ProbeResult(method=method.upper(), path=path, ok=False, status=None, latency_ms=round(latency_ms, 2), errors=[str(exc)])

    latency_ms = (time.perf_counter() - t0) * 1000.0
    sha = hashlib.sha256(body_bytes).hexdigest()

    if status != expected_status:
        errors.append(f"expected status {expected_status}, got {status}")

    # Validate schema if response status matches expected or is 2xx
    if schema is not None and method.upper() != "HEAD":
        if not body_bytes and expected_status != 204:
            errors.append("expected JSON response body but received empty body")
        elif body_bytes:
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
    headers: dict[str, str] | None = None,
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
                    headers=headers,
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
