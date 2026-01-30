"""Event handlers for Amplifier events."""

import time
from typing import Any

from amplifier_core.models import HookResult

from .config import OTelConfig
from .metrics import MetricsManager
from .spans import SpanManager


class OTelHandlers:
    """Event handlers that map Amplifier events to OTel spans/metrics."""

    def __init__(
        self,
        config: OTelConfig,
        span_manager: SpanManager,
        metrics_manager: MetricsManager | None = None,
    ):
        self.config = config
        self.spans = span_manager
        self.metrics = metrics_manager

        # Track timing for sessions
        self._session_start_times: dict[str, float] = {}

        # Track LLM context for metrics (provider/model by session)
        self._llm_context: dict[str, dict[str, str]] = {}

    # -------------------------------------------------------------------------
    # Session lifecycle
    # -------------------------------------------------------------------------

    async def on_session_start(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle session:start event."""
        session_id = data.get("session_id", "unknown")
        parent_id = data.get("parent_id")

        self._session_start_times[session_id] = time.time()

        self.spans.start_session(
            session_id=session_id,
            parent_id=parent_id,
            user_id=self.config.user_id,
            team_id=self.config.team_id,
            resumed=False,
        )

        if self.metrics and self.config.capture.metrics:
            self.metrics.record_session_started(
                user_id=self.config.user_id,
                team_id=self.config.team_id,
                resumed=False,
            )

        return HookResult(action="continue")

    async def on_session_resume(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle session:resume event."""
        session_id = data.get("session_id", "unknown")
        parent_id = data.get("parent_id")

        self._session_start_times[session_id] = time.time()

        self.spans.start_session(
            session_id=session_id,
            parent_id=parent_id,
            user_id=self.config.user_id,
            team_id=self.config.team_id,
            resumed=True,
        )

        if self.metrics and self.config.capture.metrics:
            self.metrics.record_session_started(
                user_id=self.config.user_id,
                team_id=self.config.team_id,
                resumed=True,
            )

        return HookResult(action="continue")

    async def on_session_end(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle session:end or execution:end event."""
        session_id = data.get("session_id", "unknown")
        status = data.get("status", "completed")
        error = data.get("error")

        self.spans.end_session(session_id=session_id, status=status, error=error)

        # Record session duration metric
        if self.metrics and self.config.capture.metrics:
            start_time = self._session_start_times.pop(session_id, None)
            if start_time:
                duration_s = time.time() - start_time
                self.metrics.record_session_duration(
                    duration_s=duration_s,
                    user_id=self.config.user_id,
                    status=status,
                )

        # Cleanup
        self._llm_context.pop(session_id, None)

        return HookResult(action="continue")

    async def on_session_fork(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle session:fork event."""
        parent_session_id = data.get("parent", data.get("session_id", "unknown"))
        child_session_id = data.get("child_session_id", data.get("session_id"))

        if child_session_id and child_session_id != parent_session_id:
            self.spans.fork_session(
                parent_session_id=parent_session_id,
                child_session_id=child_session_id,
            )

        return HookResult(action="continue")

    # -------------------------------------------------------------------------
    # Execution (turn) lifecycle
    # -------------------------------------------------------------------------

    async def on_execution_start(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle execution:start event."""
        session_id = data.get("session_id", "unknown")
        self.spans.start_execution(session_id)
        return HookResult(action="continue")

    async def on_execution_end(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle execution:end event."""
        session_id = data.get("session_id", "unknown")
        self.spans.end_execution(session_id)

        if self.metrics and self.config.capture.metrics:
            self.metrics.record_turn_completed(user_id=self.config.user_id)

        return HookResult(action="continue")

    # -------------------------------------------------------------------------
    # LLM calls
    # -------------------------------------------------------------------------

    async def on_provider_request(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle provider:request event."""
        session_id = data.get("session_id", "unknown")
        provider = data.get("provider", "unknown")
        model = data.get("model", "unknown")

        # Store context for metrics on response
        self._llm_context[session_id] = {"provider": provider, "model": model}

        self.spans.start_llm_call(
            session_id=session_id,
            provider=provider,
            model=model,
        )

        return HookResult(action="continue")

    async def on_provider_response(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle provider:response event."""
        session_id = data.get("session_id", "unknown")

        # Extract usage data
        usage = data.get("usage", {}) or {}
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")

        self.spans.end_llm_call(
            session_id=session_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

        # Record metrics
        if self.metrics and self.config.capture.metrics:
            llm_ctx = self._llm_context.get(session_id, {})
            provider = llm_ctx.get("provider", "unknown")
            model = llm_ctx.get("model", "unknown")

            if input_tokens is not None and output_tokens is not None:
                self.metrics.record_tokens(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    provider=provider,
                    model=model,
                    user_id=self.config.user_id,
                    team_id=self.config.team_id,
                )

        return HookResult(action="continue")

    async def on_provider_error(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle provider:error event."""
        session_id = data.get("session_id", "unknown")
        error = data.get("error", "Unknown error")

        self.spans.end_llm_call(
            session_id=session_id,
            error=str(error),
        )

        return HookResult(action="continue")

    # -------------------------------------------------------------------------
    # Tool execution
    # -------------------------------------------------------------------------

    async def on_tool_pre(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle tool:pre event."""
        session_id = data.get("session_id", "unknown")
        tool_name = data.get("tool_name", "unknown")
        tool_input = data.get("tool_input", {})

        self.spans.start_tool(
            session_id=session_id,
            tool_name=tool_name,
            tool_input=tool_input,
        )

        return HookResult(action="continue")

    async def on_tool_post(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle tool:post event."""
        session_id = data.get("session_id", "unknown")
        tool_name = data.get("tool_name", "unknown")
        tool_result = data.get("tool_result")

        self.spans.end_tool(
            session_id=session_id,
            tool_name=tool_name,
            success=True,
            result=tool_result,
        )

        return HookResult(action="continue")

    async def on_tool_error(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle tool:error event."""
        session_id = data.get("session_id", "unknown")
        tool_name = data.get("tool_name", "unknown")
        error = data.get("error", "Unknown error")

        self.spans.end_tool(
            session_id=session_id,
            tool_name=tool_name,
            success=False,
            error=str(error),
        )

        return HookResult(action="continue")

    # -------------------------------------------------------------------------
    # Span events (streaming, approvals, context)
    # -------------------------------------------------------------------------

    async def on_content_block_start(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle content_block:start event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="streaming.start",
            attributes={"block_type": data.get("type", "unknown")},
            span_type="llm",
        )
        return HookResult(action="continue")

    async def on_content_block_end(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle content_block:end event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="streaming.end",
            attributes={},
            span_type="llm",
        )
        return HookResult(action="continue")

    async def on_approval_required(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle approval:required event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="approval.requested",
            attributes={"reason": data.get("reason", "")},
            span_type="tool",
        )
        return HookResult(action="continue")

    async def on_approval_granted(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle approval:granted event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="approval.granted",
            attributes={},
            span_type="tool",
        )
        return HookResult(action="continue")

    async def on_approval_denied(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle approval:denied event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="approval.denied",
            attributes={"reason": data.get("reason", "")},
            span_type="tool",
        )
        return HookResult(action="continue")

    async def on_context_compaction(self, event: str, data: dict[str, Any]) -> HookResult:
        """Handle context:compaction event - add span event."""
        if not self.config.capture.span_events:
            return HookResult(action="continue")

        session_id = data.get("session_id", "unknown")
        self.spans.add_event(
            session_id=session_id,
            event_name="context.compacted",
            attributes={
                "messages_before": data.get("messages_before", 0),
                "messages_after": data.get("messages_after", 0),
            },
            span_type="session",
        )
        return HookResult(action="continue")
