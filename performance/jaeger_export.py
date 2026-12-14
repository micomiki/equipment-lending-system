"""Export Jaeger 2.x v3 traces as legacy Jaeger JSON for the analysis notebook.

Uses Jaeger's HTTP /api/v3/traces query endpoint (RFC3339 time bounds),
then converts OTLP resourceSpans to the {data:[{traceID,processes,spans}]} format
expected by Performance_Analysis.ipynb. Retains actual measured durations.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen


def _timestamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _attribute_value(attribute):
    value = attribute.get("value") or {}
    for key in ("stringValue", "intValue", "boolValue", "doubleValue"):
        if key in value:
            return value[key]
    return ""


def _unwrap_chunks(body):
    """Handle JSON wrapper and optional newline-separated streaming responses."""
    try:
        messages = [json.loads(body)]
    except json.JSONDecodeError:
        messages = [json.loads(line) for line in body.splitlines() if line.strip()]
    collected = []
    for message in messages:
        if isinstance(message, dict) and message.get("error"):
            raise ValueError(f"Jaeger API error: {message['error']}")
        data = message.get("result", message) if isinstance(message, dict) else {}
        if isinstance(data, dict):
            collected.extend(data.get("resourceSpans") or [])
    return collected


def _legacy_traces(resource_spans):
    """Convert OTLP spans from Jaeger v3 into legacy Jaeger-style traces."""
    traces = {}
    for rs in resource_spans:
        attrs = {a.get("key"): _attribute_value(a) for a in (rs.get("resource") or {}).get("attributes", [])}
        service = str(attrs.get("service.name") or "unknown")
        for scope in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                tid = span.get("traceId")
                if not tid:
                    continue
                entry = traces.setdefault(tid, {"traceID": tid, "processes": {}, "spans": []})
                process_id = next(
                    (k for k, v in entry["processes"].items() if v["serviceName"] == service), None
                )
                if process_id is None:
                    process_id = f"p{len(entry['processes']) + 1}"
                    entry["processes"][process_id] = {"serviceName": service, "tags": []}
                try:
                    start_ns = int(span.get("startTimeUnixNano") or 0)
                    end_ns = int(span.get("endTimeUnixNano") or 0)
                    duration_us = max(0, end_ns - start_ns) / 1000
                except (TypeError, ValueError):
                    duration_us = 0
                    start_ns = 0
                kind = str(span.get("kind", "")).upper()
                if kind in ("SPAN_KIND_SERVER", "SERVER", "2"):
                    span_kind = "server"
                elif kind in ("SPAN_KIND_CLIENT", "CLIENT", "3"):
                    span_kind = "client"
                else:
                    span_kind = kind.lower()
                tags = [{"key": "span.kind", "value": span_kind}]
                for attr in span.get("attributes", []) or []:
                    tags.append({"key": attr.get("key"), "value": _attribute_value(attr)})
                entry["spans"].append({
                    "traceID": tid,
                    "spanID": span.get("spanId", ""),
                    "operationName": span.get("name", ""),
                    "processID": process_id,
                    "startTime": int(start_ns / 1000),
                    "duration": duration_us,
                    "tags": tags,
                })
    return list(traces.values())


def export_jaeger(base_url, start_s, end_s, limit, destination):
    """Query Jaeger v3, save notebook-compatible JSON and return trace count.

    Errors are captured to the export file so Locust results aren't lost.
    """
    destination = Path(destination)
    params = urlencode({
        "query.serviceName": "loan-service",
        "query.startTimeMin": _timestamp(start_s - 3),
        "query.startTimeMax": _timestamp(end_s + 8),
        "query.searchDepth": limit,
    })
    url = f"{base_url.rstrip('/')}/api/v3/traces?{params}"
    try:
        with urlopen(url, timeout=90) as response:
            body = response.read().decode("utf-8")
        resource_spans = _unwrap_chunks(body)
        traces = _legacy_traces(resource_spans)
        result = {"data": traces, "_source": "Jaeger v3 OTLP -> Jaeger legacy JSON", "_query_url": url}
        print(f"  Jaeger v3: exported {len(traces)} trace(s)", flush=True)
    except Exception as error:  # noqa: BLE001 - never hide underlying Locust measurement
        print(f"  Jaeger export failed: {error}", flush=True)
        result = {"data": [], "_export_error": str(error), "_query_url": url}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return len(result.get("data", []))
