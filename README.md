# amplifier-module-hooks-otel

OpenTelemetry instrumentation hook for Amplifier. Captures traces, span events, and metrics from Amplifier sessions for team-wide observability.

## Features

- **Distributed Tracing** - Full trace hierarchy: session → turns → LLM calls → tool executions
- **Span Events** - Streaming activity, approval gates, context compaction
- **Metrics** - Token usage, latencies, call counts, session duration
- **Multiple Exporters** - Console (dev), OTLP HTTP/gRPC (prod), File (debug)
- **Team Tracking** - User and team attributes for filtering/grouping

## Installation

```bash
# From git (development)
uv pip install git+https://github.com/microsoft/amplifier-module-hooks-otel

# With Azure Monitor support
uv pip install "git+https://github.com/microsoft/amplifier-module-hooks-otel[azure]"
```

## Quick Start

### Local Development (Console Output)

```yaml
# In your bundle or settings.yaml
hooks:
  - module: hooks-otel
    config:
      exporter: "console"
      debug: true
```

Run Amplifier and you'll see spans printed to stdout:

```
{
    "name": "amplifier.session",
    "context": {"trace_id": "0x...", "span_id": "0x..."},
    "attributes": {"session.id": "abc-123", "amplifier.user.id": "alice"},
    ...
}
```

### Local Testing with Jaeger

```bash
# Start Jaeger (all-in-one)
docker run -d --name jaeger \
  -p 16686:16686 \
  -p 4317:4317 \
  -p 4318:4318 \
  jaegertracing/all-in-one:latest
```

```yaml
hooks:
  - module: hooks-otel
    config:
      exporter: "otlp-http"
      endpoint: "http://localhost:4318"
      debug: true
```

Browse to http://localhost:16686 to see your traces!

### Production (Azure Monitor)

```yaml
hooks:
  - module: hooks-otel
    config:
      service_name: "amplifier"
      user_id: "${USER}"
      team_id: "engineering"
      exporter: "otlp-http"
      endpoint: "${OTEL_EXPORTER_OTLP_ENDPOINT}"
      headers:
        Authorization: "Bearer ${AZURE_MONITOR_TOKEN}"
```

## Configuration Reference

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `service_name` | string | `"amplifier"` | Service name in traces |
| `service_version` | string | `"0.1.0"` | Service version |
| `user_id` | string | `$USER` | User identifier for team tracking |
| `team_id` | string | `""` | Team identifier for grouping |
| `exporter` | string | `"console"` | `console`, `otlp-http`, `otlp-grpc`, `file` |
| `endpoint` | string | `"http://localhost:4318"` | OTLP endpoint URL |
| `headers` | dict | `{}` | HTTP headers for OTLP (e.g., auth) |
| `file_path` | string | `"/tmp/amplifier-traces.json"` | Path for file exporter |
| `sampling_rate` | float | `1.0` | Sampling rate (1.0 = 100%) |
| `capture.traces` | bool | `true` | Enable trace collection |
| `capture.metrics` | bool | `true` | Enable metrics collection |
| `capture.span_events` | bool | `true` | Enable span events |
| `max_attribute_length` | int | `1000` | Max length for attributes |
| `batch_delay_ms` | int | `5000` | Batch export delay |
| `max_batch_size` | int | `512` | Max spans per batch |
| `debug` | bool | `false` | Enable debug output |

## What Gets Captured

### Traces (Spans)

```
amplifier.session (root)
├── session.id, user.id, team.id
│
├── amplifier.execution (per turn)
│   ├── turn.number
│   │
│   ├── amplifier.llm
│   │   ├── llm.provider, llm.model
│   │   ├── llm.input_tokens, llm.output_tokens
│   │   └── llm.latency_ms
│   │
│   └── amplifier.tool
│       ├── tool.name, tool.input
│       ├── tool.success, tool.result
│       └── tool.latency_ms
```

### Span Events

| Event | When | Attributes |
|-------|------|------------|
| `streaming.start` | LLM starts streaming | block_type |
| `streaming.end` | LLM stops streaming | - |
| `approval.requested` | Tool needs approval | reason |
| `approval.granted` | User approved | - |
| `approval.denied` | User denied | reason |
| `context.compacted` | Memory compaction | messages_before, messages_after |

### Metrics

| Metric | Type | Labels |
|--------|------|--------|
| `amplifier.tokens.input` | Counter | provider, model, user_id, team_id |
| `amplifier.tokens.output` | Counter | provider, model, user_id, team_id |
| `amplifier.llm.duration` | Histogram | provider, model, success |
| `amplifier.tool.duration` | Histogram | tool_name, success |
| `amplifier.tool.calls` | Counter | tool_name, success |
| `amplifier.session.duration` | Histogram | user_id, status |
| `amplifier.sessions.started` | Counter | user_id, team_id, resumed |
| `amplifier.turns.completed` | Counter | user_id |

## Testing Strategies

### 1. Console Exporter (Immediate Feedback)

Best for quick verification during development:

```yaml
exporter: "console"
debug: true
```

### 2. File Exporter (Offline Analysis)

Good for CI or batch analysis:

```yaml
exporter: "file"
file_path: "/tmp/traces.jsonl"
```

Then inspect: `cat /tmp/traces.jsonl | jq .`

### 3. Local Jaeger (Visual Traces)

Best for understanding trace hierarchy:

```bash
docker run -d --name jaeger \
  -p 16686:16686 -p 4318:4318 \
  jaegertracing/all-in-one:latest
```

### 4. OTel Collector (Production-like)

Test the full pipeline locally:

```yaml
# otel-collector-config.yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 0.0.0.0:4318

exporters:
  logging:
    loglevel: debug

service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [logging]
```

```bash
docker run -v $(pwd)/otel-collector-config.yaml:/etc/otel-config.yaml \
  -p 4318:4318 \
  otel/opentelemetry-collector:latest \
  --config /etc/otel-config.yaml
```

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Amplifier                                │
│                                                                  │
│   Events: session:start, provider:request, tool:pre, etc.       │
│                              │                                   │
│                              ▼                                   │
│   ┌─────────────────────────────────────────────────────────┐   │
│   │                  hooks-otel module                       │   │
│   │                                                          │   │
│   │   SpanManager ──► OTel Tracer ──► TracerProvider        │   │
│   │   MetricsManager ──► OTel Meter ──► MeterProvider       │   │
│   │                                          │               │   │
│   │                                          ▼               │   │
│   │                                   SpanProcessor          │   │
│   │                                          │               │   │
│   └──────────────────────────────────────────│───────────────┘   │
│                                              │                   │
└──────────────────────────────────────────────│───────────────────┘
                                               │
                                               ▼
                                    ┌─────────────────┐
                                    │    Exporter     │
                                    │                 │
                                    │ • Console       │
                                    │ • OTLP HTTP     │
                                    │ • OTLP gRPC     │
                                    │ • File          │
                                    └─────────────────┘
                                               │
                                               ▼
                                    ┌─────────────────┐
                                    │    Backend      │
                                    │                 │
                                    │ • Azure Monitor │
                                    │ • Jaeger        │
                                    │ • Grafana Tempo │
                                    │ • Datadog       │
                                    └─────────────────┘
```

## Combining with Existing Hooks

This module works alongside existing Amplifier hooks:

```yaml
hooks:
  # Secrets redaction (runs first, priority ~5)
  - module: hooks-redaction
    config:
      patterns: ["API_KEY", "SECRET"]
  
  # OTel instrumentation (captures redacted data)
  - module: hooks-otel
    config:
      exporter: "otlp-http"
      endpoint: "http://collector:4318"
  
  # Local logging (runs last)
  - module: hooks-logging
```

The hooks-redaction module will redact sensitive data BEFORE it reaches the OTel module, ensuring secrets don't leak to your observability backend.

## License

MIT
