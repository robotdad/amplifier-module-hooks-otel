"""Metrics collection for Amplifier sessions."""

from opentelemetry import metrics

from .config import OTelConfig


class MetricsManager:
    """Manages OTel metrics for Amplifier sessions.

    Collects:
    - Token usage (input/output by provider/model)
    - Latencies (LLM calls, tool executions)
    - Call counts (tools, LLM calls)
    - Session metrics (duration, turns)
    """

    def __init__(self, config: OTelConfig):
        self.config = config
        self.meter = metrics.get_meter(
            "amplifier",
            config.service_version,
        )

        # Token counters
        self.input_tokens = self.meter.create_counter(
            "amplifier.tokens.input",
            description="Total input tokens consumed",
            unit="tokens",
        )
        self.output_tokens = self.meter.create_counter(
            "amplifier.tokens.output",
            description="Total output tokens generated",
            unit="tokens",
        )

        # Latency histograms
        self.llm_duration = self.meter.create_histogram(
            "amplifier.llm.duration",
            description="LLM call duration",
            unit="ms",
        )
        self.tool_duration = self.meter.create_histogram(
            "amplifier.tool.duration",
            description="Tool execution duration",
            unit="ms",
        )
        self.session_duration = self.meter.create_histogram(
            "amplifier.session.duration",
            description="Session duration",
            unit="s",
        )

        # Call counters
        self.tool_calls = self.meter.create_counter(
            "amplifier.tool.calls",
            description="Number of tool calls",
            unit="calls",
        )
        self.llm_calls = self.meter.create_counter(
            "amplifier.llm.calls",
            description="Number of LLM calls",
            unit="calls",
        )

        # Session counters
        self.sessions_started = self.meter.create_counter(
            "amplifier.sessions.started",
            description="Number of sessions started",
            unit="sessions",
        )
        self.turns_completed = self.meter.create_counter(
            "amplifier.turns.completed",
            description="Number of turns completed",
            unit="turns",
        )

    def record_tokens(
        self,
        input_tokens: int,
        output_tokens: int,
        provider: str,
        model: str,
        user_id: str = "",
        team_id: str = "",
    ) -> None:
        """Record token usage metrics."""
        labels = {
            "provider": provider,
            "model": model,
            "user_id": user_id or self.config.user_id,
            "team_id": team_id or self.config.team_id,
        }
        self.input_tokens.add(input_tokens, labels)
        self.output_tokens.add(output_tokens, labels)

    def record_llm_duration(
        self,
        duration_ms: float,
        provider: str,
        model: str,
        success: bool = True,
    ) -> None:
        """Record LLM call duration."""
        labels = {
            "provider": provider,
            "model": model,
            "success": str(success).lower(),
        }
        self.llm_duration.record(duration_ms, labels)
        self.llm_calls.add(1, labels)

    def record_tool_duration(
        self,
        duration_ms: float,
        tool_name: str,
        success: bool = True,
    ) -> None:
        """Record tool execution duration."""
        labels = {
            "tool_name": tool_name,
            "success": str(success).lower(),
        }
        self.tool_duration.record(duration_ms, labels)
        self.tool_calls.add(1, labels)

    def record_session_started(
        self,
        user_id: str = "",
        team_id: str = "",
        resumed: bool = False,
    ) -> None:
        """Record session start."""
        labels = {
            "user_id": user_id or self.config.user_id,
            "team_id": team_id or self.config.team_id,
            "resumed": str(resumed).lower(),
        }
        self.sessions_started.add(1, labels)

    def record_session_duration(
        self,
        duration_s: float,
        user_id: str = "",
        status: str = "completed",
    ) -> None:
        """Record session duration."""
        labels = {
            "user_id": user_id or self.config.user_id,
            "status": status,
        }
        self.session_duration.record(duration_s, labels)

    def record_turn_completed(
        self,
        user_id: str = "",
    ) -> None:
        """Record a completed turn."""
        labels = {
            "user_id": user_id or self.config.user_id,
        }
        self.turns_completed.add(1, labels)
