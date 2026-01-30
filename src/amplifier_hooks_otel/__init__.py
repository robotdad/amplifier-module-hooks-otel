"""OpenTelemetry instrumentation hook for Amplifier.

This module provides distributed tracing, metrics, and span events for
Amplifier sessions, enabling team-wide observability and data mining.

Usage in bundle configuration:

    hooks:
      - module: hooks-otel
        config:
          service_name: "amplifier"
          user_id: "${USER}"
          team_id: "engineering"
          exporter: "otlp-http"
          endpoint: "http://localhost:4318"

For local development/testing:

    hooks:
      - module: hooks-otel
        config:
          exporter: "console"  # Prints spans to stdout
          debug: true
"""

from collections.abc import Callable
from typing import Any

from amplifier_core import ModuleCoordinator

from .config import OTelConfig
from .exporters import setup_metrics, setup_tracing
from .handlers import OTelHandlers
from .metrics import MetricsManager
from .spans import SpanManager

__version__ = "0.1.0"

# Events to register handlers for (with priorities)
# Lower priority = earlier execution (see events early)
# Higher priority = later execution (see final state)
EVENT_REGISTRATIONS: list[tuple[str, str, int]] = [
    # Session lifecycle - see early
    ("session:start", "on_session_start", 5),
    ("session:resume", "on_session_resume", 5),
    ("session:fork", "on_session_fork", 5),
    # Session end - see late (capture final state)
    ("session:end", "on_session_end", 95),
    ("execution:end", "on_execution_end", 95),
    # Execution - see early
    ("execution:start", "on_execution_start", 5),
    # Provider (LLM) - see early for request, late for response
    ("provider:request", "on_provider_request", 5),
    ("provider:response", "on_provider_response", 95),
    ("provider:error", "on_provider_error", 95),
    # Tools - see early for pre, late for post
    ("tool:pre", "on_tool_pre", 5),
    ("tool:post", "on_tool_post", 95),
    ("tool:error", "on_tool_error", 95),
    # Span events (within existing spans)
    ("content_block:start", "on_content_block_start", 50),
    ("content_block:end", "on_content_block_end", 50),
    ("approval:required", "on_approval_required", 50),
    ("approval:granted", "on_approval_granted", 50),
    ("approval:denied", "on_approval_denied", 50),
    ("context:compaction", "on_context_compaction", 50),
]


async def mount(coordinator: ModuleCoordinator, config: dict[str, Any]) -> Callable[[], None]:
    """Mount the OpenTelemetry hook module.

    Args:
        coordinator: The Amplifier coordinator providing hook registration
        config: Module configuration dictionary

    Returns:
        Cleanup function to unregister handlers
    """
    # Parse configuration
    otel_config = OTelConfig.from_dict(config.copy())

    # Set up exporters
    if otel_config.capture.traces:
        setup_tracing(otel_config)

    if otel_config.capture.metrics:
        setup_metrics(otel_config)

    # Create managers
    span_manager = SpanManager(otel_config)
    metrics_manager = MetricsManager(otel_config) if otel_config.capture.metrics else None

    # Create handlers
    handlers = OTelHandlers(
        config=otel_config,
        span_manager=span_manager,
        metrics_manager=metrics_manager,
    )

    # Register event handlers
    unregister_funcs: list[Callable[[], None]] = []

    for event_name, handler_name, priority in EVENT_REGISTRATIONS:
        handler = getattr(handlers, handler_name, None)
        if handler:
            unregister = coordinator.hooks.register(
                event=event_name,
                handler=handler,
                priority=priority,
                name=f"otel-{handler_name}",
            )
            unregister_funcs.append(unregister)

    # Register trace context capability for child session propagation
    coordinator.register_capability(
        "otel.trace_context",
        lambda sid=coordinator.session_id: span_manager.get_trace_context(sid),
    )

    # Declare our observable events
    coordinator.register_contributor(
        "observability.events",
        "hooks-otel",
        lambda: ["otel:span_created", "otel:span_ended", "otel:metrics_recorded"],
    )

    if otel_config.debug:
        print(f"[otel] Mounted with {len(unregister_funcs)} event handlers")
        print(f"[otel] Exporter: {otel_config.exporter}")
        print(f"[otel] User: {otel_config.user_id}, Team: {otel_config.team_id}")

    def cleanup() -> None:
        """Unregister all handlers on unmount."""
        for unregister in unregister_funcs:
            unregister()
        if otel_config.debug:
            print("[otel] Unmounted, handlers unregistered")

    return cleanup
