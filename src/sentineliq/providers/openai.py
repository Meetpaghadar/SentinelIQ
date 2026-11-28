from time import perf_counter

from openai import OpenAI

from sentineliq.config import get_settings
from sentineliq.contracts import (
    GenerationRequest,
    GenerationResult,
)


class OpenAIGenerationProvider:
    def __init__(self) -> None:
        settings = get_settings()

        if settings.openai_api_key is None:
            raise RuntimeError("SENTINELIQ_OPENAI_API_KEY is required")

        self._client = OpenAI(api_key=settings.openai_api_key)
        self._model = settings.generation_model

    def generate(
        self,
        request: GenerationRequest,
    ) -> GenerationResult:
        started = perf_counter()

        response = self._client.responses.create(
            model=self._model,
            instructions=request.instructions,
            input=request.input_text,
        )

        latency_ms = (perf_counter() - started) * 1000.0

        input_tokens: int | None = None
        output_tokens: int | None = None

        usage = getattr(response, "usage", None)

        if usage is not None:
            input_tokens = getattr(usage, "input_tokens", None)
            output_tokens = getattr(usage, "output_tokens", None)

        return GenerationResult(
            text=response.output_text,
            provider="openai",
            model=self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            cost_usd=None,
        )
