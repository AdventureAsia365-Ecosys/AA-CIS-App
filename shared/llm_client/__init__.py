from .client import LLMClient
from .models import LLMRequest, LLMResponse

__all__ = ["LLMClient", "LLMRequest", "LLMResponse"]
from .column_mapper import detect_column_mapping, build_dynamic_column_map

__all__ = ["LLMClient", "LLMRequest", "LLMResponse",
           "detect_column_mapping", "build_dynamic_column_map"]

# AA-842: OpenTelemetry spans of the gateway's calls (off unless the cis.llm.tracing_* settings turn them on).
from . import tracing as _tracing  # noqa: E402

_tracing.instrument(LLMClient)
