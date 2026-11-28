from dataclasses import dataclass
from time import perf_counter

from openai import OpenAI

from sentineliq.config import get_settings

EMBEDDING_DIMENSIONS = 1536


@dataclass(frozen=True, slots=True)
class EmbeddingMetrics:
    api_calls: int = 0
    texts_embedded: int = 0
    total_latency_ms: float = 0.0


class EmbeddingService:
    def __init__(self) -> None:
        settings = get_settings()

        if settings.openai_api_key is None:
            raise RuntimeError("SENTINELIQ_OPENAI_API_KEY is required for embeddings")

        self._client = OpenAI(api_key=settings.openai_api_key)
        self._model = settings.embedding_model

        self._api_calls = 0
        self._texts_embedded = 0
        self._total_latency_ms = 0.0

    @property
    def model(self) -> str:
        return self._model

    def metrics(self) -> EmbeddingMetrics:
        return EmbeddingMetrics(
            api_calls=self._api_calls,
            texts_embedded=self._texts_embedded,
            total_latency_ms=self._total_latency_ms,
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        started = perf_counter()

        response = self._client.embeddings.create(
            model=self._model,
            input=texts,
            dimensions=EMBEDDING_DIMENSIONS,
        )

        latency_ms = (perf_counter() - started) * 1000.0

        embeddings = [item.embedding for item in response.data]

        if len(embeddings) != len(texts):
            raise RuntimeError("Embedding response count does not match input count")

        self._api_calls += 1
        self._texts_embedded += len(texts)
        self._total_latency_ms += latency_ms

        return embeddings

    def embed_documents(
        self,
        texts: list[str],
    ) -> list[list[float]]:
        return self.embed_texts(texts)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]
