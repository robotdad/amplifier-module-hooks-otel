"""Span management for Amplifier sessions."""

import time
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from .config import OTelConfig


@dataclass
class SpanContext:
    """Tracks spans for a single session."""

    session_id: str
    root_span: Span | None = None
    current_execution: Span | None = None
    current_llm: Span | None = None
    current_tool: Span | None = None
    tool_stack: list[Span] = field(default_factory=list)  # For nested tools
    turn_count: int = 0

    # Timing
    llm_start_time: float | None = None
    tool_start_time: float | None = None


class SpanManager:
    """Manages OTel spans for Amplifier sessions.

    Maintains a span stack per session to handle:
    - Root session span
    - Execution (turn) spans
    - LLM call spans
    - Tool spans (can be nested for task tool)
    """

    def __init__(self, config: OTelConfig):
        self.config = config
        self.tracer = trace.get_tracer(
            "amplifier",
            config.service_version,
        )
        self._sessions: dict[str, SpanContext] = {}

    def _truncate(self, value: Any) -> str:
        """Truncate value to max attribute length."""
        s = str(value)
        if len(s) > self.config.max_attribute_length:
            return s[: self.config.max_attribute_length] + "...[truncated]"
        return s

    def _get_context(self, session_id: str) -> SpanContext:
        """Get or create span context for session."""
        if session_id not in self._sessions:
            self._sessions[session_id] = SpanContext(session_id=session_id)
        return self._sessions[session_id]

    # -------------------------------------------------------------------------
    # Session lifecycle
    # -------------------------------------------------------------------------

    def start_session(
        self,
        session_id: str,
        parent_id: str | None = None,
        user_id: str | None = None,
        team_id: str | None = None,
        resumed: bool = False,
    ) -> Span:
        """Start root span for a session."""
        ctx = self._get_context(session_id)

        attributes = {
            "session.id": session_id,
            "session.resumed": resumed,
            "amplifier.user.id": user_id or self.config.user_id,
        }

        if parent_id:
            attributes["session.parent_id"] = parent_id

        if team_id or self.config.team_id:
            attributes["amplifier.team.id"] = team_id or self.config.team_id

        # Create root span
        ctx.root_span = self.tracer.start_span(
            "amplifier.session",
            kind=SpanKind.SERVER,
            attributes=attributes,
        )

        return ctx.root_span

    def end_session(
        self,
        session_id: str,
        status: str = "completed",
        error: str | None = None,
    ) -> None:
        """End root span for a session."""
        ctx = self._sessions.get(session_id)
        if not ctx or not ctx.root_span:
            return

        ctx.root_span.set_attribute("session.status", status)
        ctx.root_span.set_attribute("session.turns", ctx.turn_count)

        if error:
            ctx.root_span.set_status(Status(StatusCode.ERROR, error))
            ctx.root_span.set_attribute("error.message", self._truncate(error))
        else:
            ctx.root_span.set_status(Status(StatusCode.OK))

        ctx.root_span.end()
        del self._sessions[session_id]

    def fork_session(
        self,
        parent_session_id: str,
        child_session_id: str,
    ) -> Span | None:
        """Create a linked span for a forked session."""
        parent_ctx = self._sessions.get(parent_session_id)

        # Get parent span context for linking
        links = []
        if parent_ctx and parent_ctx.root_span:
            parent_span_ctx = parent_ctx.root_span.get_span_context()
            links.append(trace.Link(parent_span_ctx))

        # Create child session context
        child_ctx = self._get_context(child_session_id)
        child_ctx.root_span = self.tracer.start_span(
            "amplifier.session",
            kind=SpanKind.SERVER,
            links=links,
            attributes={
                "session.id": child_session_id,
                "session.parent_id": parent_session_id,
                "session.forked": True,
            },
        )

        return child_ctx.root_span

    # -------------------------------------------------------------------------
    # Execution (turn) lifecycle
    # -------------------------------------------------------------------------

    def start_execution(self, session_id: str) -> Span | None:
        """Start a span for an execution turn."""
        ctx = self._sessions.get(session_id)
        if not ctx or not ctx.root_span:
            return None

        ctx.turn_count += 1

        with trace.use_span(ctx.root_span, end_on_exit=False):
            ctx.current_execution = self.tracer.start_span(
                "amplifier.execution",
                kind=SpanKind.INTERNAL,
                attributes={
                    "turn.number": ctx.turn_count,
                },
            )

        return ctx.current_execution

    def end_execution(self, session_id: str) -> None:
        """End the current execution span."""
        ctx = self._sessions.get(session_id)
        if not ctx or not ctx.current_execution:
            return

        ctx.current_execution.end()
        ctx.current_execution = None

    # -------------------------------------------------------------------------
    # LLM call lifecycle
    # -------------------------------------------------------------------------

    def start_llm_call(
        self,
        session_id: str,
        provider: str,
        model: str | None = None,
    ) -> Span | None:
        """Start a span for an LLM call."""
        ctx = self._sessions.get(session_id)
        if not ctx:
            return None

        ctx.llm_start_time = time.perf_counter()

        # Parent is execution span if exists, else root
        parent = ctx.current_execution or ctx.root_span
        if not parent:
            return None

        with trace.use_span(parent, end_on_exit=False):
            ctx.current_llm = self.tracer.start_span(
                "amplifier.llm",
                kind=SpanKind.CLIENT,
                attributes={
                    "llm.provider": provider,
                    "llm.model": model or "unknown",
                },
            )

        return ctx.current_llm

    def end_llm_call(
        self,
        session_id: str,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str | None = None,
    ) -> None:
        """End the current LLM span with usage metrics."""
        ctx = self._sessions.get(session_id)
        if not ctx or not ctx.current_llm:
            return

        # Calculate latency
        if ctx.llm_start_time:
            latency_ms = (time.perf_counter() - ctx.llm_start_time) * 1000
            ctx.current_llm.set_attribute("llm.latency_ms", latency_ms)
            ctx.llm_start_time = None

        # Token usage
        if input_tokens is not None:
            ctx.current_llm.set_attribute("llm.input_tokens", input_tokens)
        if output_tokens is not None:
            ctx.current_llm.set_attribute("llm.output_tokens", output_tokens)

        # Status
        if error:
            ctx.current_llm.set_status(Status(StatusCode.ERROR, error))
            ctx.current_llm.set_attribute("error.message", self._truncate(error))
        else:
            ctx.current_llm.set_status(Status(StatusCode.OK))

        ctx.current_llm.end()
        ctx.current_llm = None

    # -------------------------------------------------------------------------
    # Tool lifecycle
    # -------------------------------------------------------------------------

    def start_tool(
        self,
        session_id: str,
        tool_name: str,
        tool_input: dict | None = None,
    ) -> Span | None:
        """Start a span for a tool execution."""
        ctx = self._sessions.get(session_id)
        if not ctx:
            return None

        ctx.tool_start_time = time.perf_counter()

        # Parent is current tool (nested), execution, or root
        parent = ctx.current_tool or ctx.current_execution or ctx.root_span
        if not parent:
            return None

        # Push current tool onto stack before creating new one
        if ctx.current_tool:
            ctx.tool_stack.append(ctx.current_tool)

        with trace.use_span(parent, end_on_exit=False):
            ctx.current_tool = self.tracer.start_span(
                "amplifier.tool",
                kind=SpanKind.INTERNAL,
                attributes={
                    "tool.name": tool_name,
                    "tool.input": self._truncate(tool_input) if tool_input else "",
                },
            )

        return ctx.current_tool

    def end_tool(
        self,
        session_id: str,
        tool_name: str,
        success: bool = True,
        result: Any = None,
        error: str | None = None,
    ) -> None:
        """End the current tool span."""
        ctx = self._sessions.get(session_id)
        if not ctx or not ctx.current_tool:
            return

        # Calculate latency
        if ctx.tool_start_time:
            latency_ms = (time.perf_counter() - ctx.tool_start_time) * 1000
            ctx.current_tool.set_attribute("tool.latency_ms", latency_ms)
            ctx.tool_start_time = None

        ctx.current_tool.set_attribute("tool.success", success)

        if result is not None:
            ctx.current_tool.set_attribute("tool.result", self._truncate(result))

        if error:
            ctx.current_tool.set_status(Status(StatusCode.ERROR, error))
            ctx.current_tool.set_attribute("error.message", self._truncate(error))
        else:
            ctx.current_tool.set_status(Status(StatusCode.OK))

        ctx.current_tool.end()

        # Pop previous tool from stack
        ctx.current_tool = ctx.tool_stack.pop() if ctx.tool_stack else None

    # -------------------------------------------------------------------------
    # Span events
    # -------------------------------------------------------------------------

    def add_event(
        self,
        session_id: str,
        event_name: str,
        attributes: dict[str, Any] | None = None,
        span_type: str = "current",  # current, llm, tool, execution, session
    ) -> None:
        """Add an event to the appropriate span."""
        ctx = self._sessions.get(session_id)
        if not ctx:
            return

        # Select target span
        span = None
        if span_type == "llm" and ctx.current_llm:
            span = ctx.current_llm
        elif span_type == "tool" and ctx.current_tool:
            span = ctx.current_tool
        elif span_type == "execution" and ctx.current_execution:
            span = ctx.current_execution
        elif span_type == "session" and ctx.root_span:
            span = ctx.root_span
        else:
            # "current" - pick most specific active span
            span = ctx.current_tool or ctx.current_llm or ctx.current_execution or ctx.root_span

        if span:
            span.add_event(event_name, attributes=attributes or {})

    # -------------------------------------------------------------------------
    # Context propagation
    # -------------------------------------------------------------------------

    def get_trace_context(self, session_id: str) -> trace.SpanContext | None:
        """Get the trace context for propagation to child sessions."""
        ctx = self._sessions.get(session_id)
        if ctx and ctx.root_span:
            return ctx.root_span.get_span_context()
        return None
