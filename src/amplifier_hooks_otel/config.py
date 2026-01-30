"""Configuration model for OTel hook module."""

from dataclasses import dataclass, field
from typing import Literal

ExporterType = Literal["console", "otlp-http", "otlp-grpc", "file"]


@dataclass
class CaptureConfig:
    """What telemetry signals to capture."""

    traces: bool = True
    metrics: bool = True
    span_events: bool = True


@dataclass
class OTelConfig:
    """Configuration for the OpenTelemetry hook module."""

    # Service identification
    service_name: str = "amplifier"
    service_version: str = "0.1.0"

    # User/team identification (for team tracking)
    user_id: str = ""  # Falls back to $USER if empty
    team_id: str = ""  # Optional team grouping

    # Exporter configuration
    exporter: ExporterType = "console"
    endpoint: str = "http://localhost:4318"  # OTLP HTTP default
    headers: dict[str, str] = field(default_factory=dict)

    # For file exporter
    file_path: str = "/tmp/amplifier-traces.json"

    # Sampling (1.0 = 100%, 0.1 = 10%)
    sampling_rate: float = 1.0

    # What to capture
    capture: CaptureConfig = field(default_factory=CaptureConfig)

    # Attribute limits (prevent huge payloads)
    max_attribute_length: int = 1000

    # Batching configuration
    batch_delay_ms: int = 5000
    max_batch_size: int = 512

    # Debug mode (verbose logging)
    debug: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "OTelConfig":
        """Create config from dictionary (e.g., from YAML)."""
        capture_data = data.pop("capture", {})
        capture = CaptureConfig(**capture_data) if capture_data else CaptureConfig()

        return cls(capture=capture, **data)
