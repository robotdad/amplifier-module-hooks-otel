"""Exporter configuration for OTel hook module."""

import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)

from .config import OTelConfig


def setup_tracing(config: OTelConfig) -> None:
    """Configure OpenTelemetry tracing with the specified exporter."""
    # Build resource attributes
    resource = Resource.create(
        {
            "service.name": config.service_name,
            "service.version": config.service_version,
            "amplifier.user.id": config.user_id or os.environ.get("USER", "unknown"),
            "amplifier.team.id": config.team_id,
        }
    )

    # Create tracer provider
    provider = TracerProvider(resource=resource)

    # Configure exporter based on config
    if config.exporter == "console":
        # Console exporter - immediate output, good for development
        exporter = ConsoleSpanExporter()
        processor = SimpleSpanProcessor(exporter)

    elif config.exporter == "otlp-http":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(
            endpoint=f"{config.endpoint}/v1/traces",
            headers=config.headers or None,
        )
        processor = BatchSpanProcessor(
            exporter,
            max_queue_size=config.max_batch_size,
            schedule_delay_millis=config.batch_delay_ms,
        )

    elif config.exporter == "otlp-grpc":
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(
            endpoint=config.endpoint,
            headers=config.headers or None,
        )
        processor = BatchSpanProcessor(
            exporter,
            max_queue_size=config.max_batch_size,
            schedule_delay_millis=config.batch_delay_ms,
        )

    elif config.exporter == "file":
        # File exporter - write spans to JSON file
        import json

        from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

        class FileSpanExporter(SpanExporter):
            """Simple file-based span exporter for debugging."""

            def __init__(self, file_path: str):
                self.file_path = file_path
                # Ensure file exists
                open(file_path, "a").close()

            def export(self, spans):
                with open(self.file_path, "a") as f:
                    for span in spans:
                        record = {
                            "name": span.name,
                            "trace_id": format(span.context.trace_id, "032x"),
                            "span_id": format(span.context.span_id, "016x"),
                            "parent_span_id": (
                                format(span.parent.span_id, "016x") if span.parent else None
                            ),
                            "start_time": span.start_time,
                            "end_time": span.end_time,
                            "attributes": dict(span.attributes) if span.attributes else {},
                            "status": span.status.status_code.name,
                            "events": [
                                {
                                    "name": e.name,
                                    "timestamp": e.timestamp,
                                    "attributes": dict(e.attributes) if e.attributes else {},
                                }
                                for e in span.events
                            ],
                        }
                        f.write(json.dumps(record) + "\n")
                return SpanExportResult.SUCCESS

            def shutdown(self):
                pass

        exporter = FileSpanExporter(config.file_path)
        processor = SimpleSpanProcessor(exporter)

    else:
        raise ValueError(f"Unknown exporter type: {config.exporter}")

    provider.add_span_processor(processor)
    trace.set_tracer_provider(provider)

    if config.debug:
        print(f"[otel] Configured {config.exporter} exporter")
        if config.exporter in ("otlp-http", "otlp-grpc"):
            print(f"[otel] Endpoint: {config.endpoint}")


def setup_metrics(config: OTelConfig) -> None:
    """Configure OpenTelemetry metrics with the specified exporter."""
    from opentelemetry import metrics
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import (
        ConsoleMetricExporter,
        PeriodicExportingMetricReader,
    )

    if config.exporter == "console":
        reader = PeriodicExportingMetricReader(
            ConsoleMetricExporter(),
            export_interval_millis=config.batch_delay_ms,
        )
    elif config.exporter in ("otlp-http", "otlp-grpc"):
        if config.exporter == "otlp-http":
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
                OTLPMetricExporter,
            )

            exporter = OTLPMetricExporter(
                endpoint=f"{config.endpoint}/v1/metrics",
                headers=config.headers or None,
            )
        else:
            from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
                OTLPMetricExporter,
            )

            exporter = OTLPMetricExporter(
                endpoint=config.endpoint,
                headers=config.headers or None,
            )

        reader = PeriodicExportingMetricReader(
            exporter,
            export_interval_millis=config.batch_delay_ms,
        )
    else:
        # File exporter doesn't support metrics yet, use console
        reader = PeriodicExportingMetricReader(
            ConsoleMetricExporter(),
            export_interval_millis=config.batch_delay_ms,
        )

    # Build resource
    resource = Resource.create(
        {
            "service.name": config.service_name,
            "service.version": config.service_version,
            "amplifier.user.id": config.user_id or os.environ.get("USER", "unknown"),
            "amplifier.team.id": config.team_id,
        }
    )

    provider = MeterProvider(resource=resource, metric_readers=[reader])
    metrics.set_meter_provider(provider)

    if config.debug:
        print(f"[otel] Metrics configured with {config.exporter} exporter")
