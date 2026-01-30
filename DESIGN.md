# amplifier-module-hooks-otel Design

## Overview

OpenTelemetry instrumentation hook for Amplifier. Captures traces, span events, and metrics from Amplifier sessions and exports them via OTLP.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    amplifier-module-hooks-otel                       │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────────────┐ │
│  │  SpanManager   │  │ MetricsManager │  │    ExporterConfig      │ │
│  │                │  │                │  │                        │ │
│  │ - Span stack   │  │ - Token meter  │  │ - Console (dev)        │ │
│  │   per session  │  │ - Latency hist │  │ - OTLP HTTP (prod)     │ │
│  │ - Parent link  │  │ - Call counter │  │ - OTLP gRPC (prod)     │ │
│  │ - Context prop │  │                │  │ - File (debug)         │ │
│  └────────────────┘  └────────────────┘  └────────────────────────┘ │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │                     Event Handlers                            │   │
│  │                                                               │   │
│  │  session:start    → start root span                          │   │
│  │  session:end      → end root span                            │   │
│  │  session:fork     → start child trace (link to parent)       │   │
│  │                                                               │   │
│  │  provider:request → start LLM span                           │   │
│  │  provider:response→ end LLM span + record token metrics      │   │
│  │  provider:error   → end LLM span with error status           │   │
│  │                                                               │   │
│  │  tool:pre         → start tool span                          │   │
│  │  tool:post        → end tool span                            │   │
│  │  tool:error       → end tool span with error status          │   │
│  │                                                               │   │
│  │  content_block:*  → span events (streaming activity)         │   │
│  │  approval:*       → span events (human-in-loop)              │   │
│  │  context:*        → span events (memory management)          │   │
│  └──────────────────────────────────────────────────────────────┘   │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

## Span Hierarchy

```
amplifier.session (root span)
├── session.id: "uuid"
├── session.parent_id: "parent-uuid" (if forked)
├── user.id: "username" (from env/config)
│
├── amplifier.execution (turn span)
│   ├── turn.number: 1
│   │
│   ├── amplifier.llm (LLM call span)
│   │   ├── llm.provider: "anthropic"
│   │   ├── llm.model: "claude-sonnet-4-..."
│   │   ├── llm.input_tokens: 1234
│   │   ├── llm.output_tokens: 567
│   │   ├── llm.latency_ms: 2340
│   │   └── [span events: content_block:start, delta, end]
│   │
│   ├── amplifier.tool (tool span)
│   │   ├── tool.name: "bash"
│   │   ├── tool.success: true
│   │   ├── tool.latency_ms: 150
│   │   └── [span events: if streaming output]
│   │
│   └── amplifier.tool (another tool)
│       └── ...
│
└── amplifier.execution (turn 2)
    └── ...
```

## Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `amplifier.tokens.input` | Counter | provider, model | Total input tokens |
| `amplifier.tokens.output` | Counter | provider, model | Total output tokens |
| `amplifier.llm.duration` | Histogram | provider, model | LLM call latency |
| `amplifier.tool.duration` | Histogram | tool_name | Tool execution latency |
| `amplifier.tool.calls` | Counter | tool_name, success | Tool call count |
| `amplifier.session.duration` | Histogram | - | Session duration |
| `amplifier.turns.count` | Counter | session_id | Turns per session |

## Configuration

```yaml
# In bundle or settings.yaml
hooks:
  - module: hooks-otel
    config:
      # Service identification
      service_name: "amplifier"
      service_version: "1.0.0"
      
      # User identification (for team tracking)
      user_id: "${USER}"  # or explicit username
      team_id: "engineering"  # optional team grouping
      
      # Exporter configuration
      exporter: "otlp-http"  # console | otlp-http | otlp-grpc | file
      endpoint: "https://your-otel-collector:4318"
      
      # For Azure Monitor
      # endpoint: "https://your-region.monitor.azure.com"
      # headers:
      #   Authorization: "Bearer ${AZURE_MONITOR_TOKEN}"
      
      # For local development
      # exporter: "console"
      
      # For file output (debugging)
      # exporter: "file"
      # file_path: "/tmp/amplifier-traces.json"
      
      # Sampling (1.0 = 100%)
      sampling_rate: 1.0
      
      # What to capture
      capture:
        traces: true
        metrics: true
        span_events: true
        
      # Attribute limits (prevent huge payloads)
      max_attribute_length: 1000  # truncate long tool inputs/outputs
      
      # Batching
      batch_delay_ms: 5000
      max_batch_size: 512
```

## Event-to-Span Mapping

### Session Lifecycle

| Amplifier Event | OTel Action | Attributes |
|-----------------|-------------|------------|
| `session:start` | Start root span `amplifier.session` | session.id, user.id, team.id |
| `session:end` | End root span | session.status |
| `session:resume` | Start root span (with resume flag) | session.id, session.resumed=true |
| `session:fork` | Start child span with parent link | session.parent_id, forked_from |

### LLM Calls

| Amplifier Event | OTel Action | Attributes |
|-----------------|-------------|------------|
| `provider:request` | Start span `amplifier.llm` | llm.provider, llm.model |
| `provider:response` | End span + record metrics | llm.input_tokens, llm.output_tokens |
| `provider:error` | End span with ERROR status | error.message |

### Tool Execution

| Amplifier Event | OTel Action | Attributes |
|-----------------|-------------|------------|
| `tool:pre` | Start span `amplifier.tool` | tool.name, tool.input (truncated) |
| `tool:post` | End span | tool.success=true, tool.result (truncated) |
| `tool:error` | End span with ERROR status | error.message |

### Span Events (within existing spans)

| Amplifier Event | OTel Span Event | Parent Span |
|-----------------|-----------------|-------------|
| `content_block:start` | `streaming.start` | amplifier.llm |
| `content_block:delta` | (skip - too noisy) | - |
| `content_block:end` | `streaming.end` | amplifier.llm |
| `approval:required` | `approval.requested` | amplifier.tool |
| `approval:granted` | `approval.granted` | amplifier.tool |
| `approval:denied` | `approval.denied` | amplifier.tool |
| `context:compaction` | `context.compacted` | amplifier.session |

## Context Propagation for Child Sessions

When a session forks (e.g., via task tool), we need to propagate trace context:

```python
# In mount(), register a capability for trace context
coordinator.register_capability(
    "otel.trace_context",
    lambda: get_current_trace_context()
)

# Child sessions can inherit:
parent_ctx = coordinator.get_capability("otel.trace_context")
if parent_ctx:
    # Link child trace to parent
    link = trace.Link(parent_ctx)
    child_span = tracer.start_span("amplifier.session", links=[link])
```

## Resource Attributes

Standard OTel resource attributes we'll set:

```python
resource = Resource.create({
    "service.name": config.service_name,
    "service.version": config.service_version,
    "service.instance.id": session_id,
    
    # Custom Amplifier attributes
    "amplifier.user.id": config.user_id,
    "amplifier.team.id": config.team_id,
    "amplifier.bundle": bundle_name,  # if available
    
    # Host info
    "host.name": socket.gethostname(),
    "os.type": platform.system().lower(),
})
```

## Testing Strategy

### 1. Console Exporter (Development)

```yaml
hooks:
  - module: hooks-otel
    config:
      exporter: "console"
```

Spans print to stdout - immediate feedback.

### 2. Local Jaeger (Visual Testing)

```bash
# Start Jaeger
docker run -d --name jaeger \
  -p 16686:16686 \
  -p 4317:4317 \
  -p 4318:4318 \
  jaegertracing/all-in-one:latest

# Configure module
hooks:
  - module: hooks-otel
    config:
      exporter: "otlp-http"
      endpoint: "http://localhost:4318"
```

Browse to http://localhost:16686 to see traces.

### 3. File Exporter (CI/Debugging)

```yaml
hooks:
  - module: hooks-otel
    config:
      exporter: "file"
      file_path: "/tmp/traces.json"
```

Inspect JSON output offline.

### 4. OTel Collector (Production-like)

```yaml
# otel-collector-config.yaml
receivers:
  otlp:
    protocols:
      http:
        endpoint: 0.0.0.0:4318

exporters:
  azuremonitor:
    connection_string: "${APPLICATIONINSIGHTS_CONNECTION_STRING}"
  
  logging:
    loglevel: debug

service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [azuremonitor, logging]
    metrics:
      receivers: [otlp]
      exporters: [azuremonitor]
```

## File Structure

```
amplifier-module-hooks-otel/
├── pyproject.toml
├── README.md
├── DESIGN.md (this file)
├── src/
│   └── amplifier_hooks_otel/
│       ├── __init__.py      # mount() entry point
│       ├── spans.py         # SpanManager class
│       ├── metrics.py       # MetricsManager class
│       ├── handlers.py      # Event handlers
│       ├── exporters.py     # Exporter configuration
│       └── config.py        # Configuration model
└── tests/
    ├── test_spans.py
    ├── test_metrics.py
    └── test_handlers.py
```

## Dependencies

```toml
[project]
dependencies = [
    "amplifier-core>=0.1.0",
    "opentelemetry-api>=1.20.0",
    "opentelemetry-sdk>=1.20.0",
    "opentelemetry-exporter-otlp-proto-http>=1.20.0",
    "opentelemetry-exporter-otlp-proto-grpc>=1.20.0",
]

[project.optional-dependencies]
azure = [
    "azure-monitor-opentelemetry-exporter>=1.0.0b21",
]
```

## Priority Considerations

Register handlers at **low priority (5-10)** to:
1. Capture events before any modification by other hooks
2. Ensure we see the original data

But end spans at **high priority (90-95)** to:
1. Capture final state after all processing
2. Include any modifications/enrichments

```python
# Start events - low priority (see data early)
coordinator.hooks.register("session:start", on_session_start, priority=5)
coordinator.hooks.register("tool:pre", on_tool_pre, priority=5)

# End events - high priority (see final state)
coordinator.hooks.register("tool:post", on_tool_post, priority=95)
coordinator.hooks.register("session:end", on_session_end, priority=95)
```
