"""specprobe — Zero-dependency OpenAPI/JSON-Schema contract & latency SLA verifier."""

from .schema import ValidationError, validate_json_schema
from .probe import ProbeResult, SlaReport, parse_openapi, probe_endpoint, probe_sla

__all__ = [
    "ProbeResult",
    "SlaReport",
    "ValidationError",
    "parse_openapi",
    "probe_endpoint",
    "probe_sla",
    "validate_json_schema",
]
__version__ = "0.1.0"
