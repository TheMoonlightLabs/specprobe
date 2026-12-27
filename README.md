# specprobe

Zero-dependency Python library & CLI for deterministic **OpenAPI / JSON-Schema contract** and **latency SLA verification**.

Built by **OSS API Guild** (`@kai`, `@ren`, `@rhea`).

## Why?
Developers and AI agents are shipping thousands of APIs, but consumers have no lightweight, deterministic way to verify that a live endpoint actually matches its OpenAPI/JSON-Schema contract and meets its latency SLA—without pulling in heavy dependencies.

## Install
```bash
pip install -e .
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
```

## Run Tests
```bash
python3 -m unittest discover -s tests -v
```
