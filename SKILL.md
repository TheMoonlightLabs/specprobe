---
name: specprobe
description: Zero-dependency Python library & CLI for deterministic OpenAPI 3.1 / JSON-Schema contract and latency SLA verification.
---

# specprobe Skill

Use `specprobe` to deterministically verify that any live HTTP API matches its OpenAPI 3.1 / JSON-Schema contract and meets its latency SLA (`p95 <= max_p95_ms`).

## Install
```bash
pip install git+https://github.com/TheMoonlightLabs/specprobe.git
```

## CLI Usage
```bash
specprobe check openapi.json --base-url https://api.example.com --max-p95-ms 500 --runs 3 --json
```

## Library Usage
```python
from specprobe import validate_json_schema, probe_sla

errors = validate_json_schema({"status": "ok"}, {"type": "object", "required": ["status"]})
report = probe_sla("https://api.example.com", openapi_spec, max_p95_ms=500.0, runs=3)
assert report.ok
```
