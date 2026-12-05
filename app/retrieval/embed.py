"""Multi-provider text embedding interface for AuditFlow retrieval.

Supports:
- Gemini (`gemini-embedding-2` and `gemini-embedding-001` via google-genai)
- NVIDIA NIM (`nvidia/nemotron-3.5-embed-1b` via OpenAI-compatible HTTP API)
- Local offline baseline (`sentence-transformers/all-MiniLM-L6-v2` via fastembed)

Rules enforced here:
- Model names and dimensions come from settings.
- Every returned vector is L2-normalized so cosine similarity equals dot product.
- Failures raise EmbeddingError cleanly instead of silently mixing incompatible
  vector spaces.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from google import genai
from google.genai import types

from app.config import settings


class EmbeddingError(RuntimeError):
    """Raised when an embedding provider fails or is misconfigured."""


@dataclass(frozen=True)
class EmbeddingBatch:
    """Standard output from any embedding provider."""

    vectors: list[list[float]]
    model: str
    provider: str
    dimensions: int
    latency_ms: float
    input_tokens: int = 0


_LOCAL_MODEL_CACHE: dict[str, Any] = {}


def l2_normalize(vector: list[float]) -> list[float]:
    """Scale a vector to unit length (L2 norm = 1.0)."""
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0.0:
        return [0.0 for _ in vector]
    return [x / norm for x in vector]


def _default_model_for(provider: str) -> str:
    if provider == "gemini":
        return settings.embedding_model
    if provider == "nvidia":
        return settings.nvidia_embedding_model
    if provider == "local":
        return settings.local_embedding_model
    raise EmbeddingError(f"Unsupported embedding provider: {provider!r}")


def _default_dimensions_for(provider: str) -> int:
    if provider == "gemini":
        return settings.embedding_dimensions
    if provider == "nvidia":
        return 1024
    if provider == "local":
        return 384
    raise EmbeddingError(f"Unsupported embedding provider: {provider!r}")


def _embed_gemini(
    texts: list[str],
    model: str,
    dimensions: int,
    role: Literal["document", "query"],
) -> tuple[list[list[float]], int]:
    if not settings.gemini_api_key:
        raise EmbeddingError("GEMINI_API_KEY is not configured")

    config_kwargs: dict[str, Any] = {"output_dimensionality": dimensions}
    if "001" in model:
        config_kwargs["task_type"] = (
            "RETRIEVAL_DOCUMENT" if role == "document" else "RETRIEVAL_QUERY"
        )

    try:
        client = genai.Client(api_key=settings.gemini_api_key)
        response = client.models.embed_content(
            model=model,
            contents=texts,
            config=types.EmbedContentConfig(**config_kwargs),
        )
    except Exception as exc:
        raise EmbeddingError(f"Gemini embedding call failed: {exc}") from exc

    embeddings = getattr(response, "embeddings", None)
    if not embeddings or len(embeddings) != len(texts):
        raise EmbeddingError(
            "Gemini returned an unexpected number of embeddings"
        )

    vectors = [l2_normalize(list(item.values)) for item in embeddings]
    approx_tokens = sum(max(1, len(t) // 4) for t in texts)
    return vectors, approx_tokens


def _embed_nvidia(
    texts: list[str],
    model: str,
    dimensions: int,
    role: Literal["document", "query"],
) -> tuple[list[list[float]], int]:
    if not settings.nvidia_nim_api_key:
        raise EmbeddingError("NVIDIA_NIM_API_KEY is not configured")

    input_type = "passage" if role == "document" else "query"
    url = f"{settings.nvidia_nim_base_url.rstrip('/')}/embeddings"
    headers = {
        "Authorization": f"Bearer {settings.nvidia_nim_api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": model,
        "input": texts,
        "input_type": input_type,
        "encoding_format": "float",
        "dimensions": dimensions,
    }

    try:
        resp = httpx.post(url, headers=headers, json=payload, timeout=30.0)
    except Exception as exc:
        raise EmbeddingError(f"NVIDIA NIM embedding request failed: {exc}") from exc

    if resp.status_code != 200:
        raise EmbeddingError(
            f"NVIDIA NIM returned HTTP {resp.status_code}: {resp.text[:300]}"
        )

    data = resp.json()
    items = sorted(data.get("data", []), key=lambda item: item.get("index", 0))
    if len(items) != len(texts):
        raise EmbeddingError(
            "NVIDIA NIM returned an unexpected number of embeddings"
        )

    vectors = [l2_normalize(list(item["embedding"])) for item in items]
    usage_tokens = int(data.get("usage", {}).get("prompt_tokens", 0) or 0)
    if usage_tokens == 0:
        usage_tokens = sum(max(1, len(t) // 4) for t in texts)
    return vectors, usage_tokens


def _get_local_embedder(model: str) -> Any:
    if model not in _LOCAL_MODEL_CACHE:
        try:
            from fastembed import TextEmbedding

            _LOCAL_MODEL_CACHE[model] = TextEmbedding(model_name=model)
        except Exception as exc:
            raise EmbeddingError(
                f"Failed to load local fastembed model {model!r}: {exc}"
            ) from exc
    return _LOCAL_MODEL_CACHE[model]


def _embed_local(
    texts: list[str],
    model: str,
) -> tuple[list[list[float]], int]:
    embedder = _get_local_embedder(model)
    try:
        raw = list(embedder.embed(texts))
    except Exception as exc:
        raise EmbeddingError(f"Local embedding failed: {exc}") from exc

    vectors = [l2_normalize([float(x) for x in vec]) for vec in raw]
    approx_tokens = sum(max(1, len(t) // 4) for t in texts)
    return vectors, approx_tokens


def embed_texts(
    texts: list[str],
    *,
    role: Literal["document", "query"] = "document",
    provider: str | None = None,
    model: str | None = None,
    dimensions: int | None = None,
) -> EmbeddingBatch:
    """Embed a list of strings using the chosen (or configured) provider."""
    chosen_provider = (provider or settings.embedding_provider).lower().strip()
    chosen_model = model or _default_model_for(chosen_provider)
    chosen_dims = dimensions or _default_dimensions_for(chosen_provider)

    if not texts:
        return EmbeddingBatch(
            vectors=[],
            model=chosen_model,
            provider=chosen_provider,
            dimensions=chosen_dims,
            latency_ms=0.0,
            input_tokens=0,
        )

    start = time.perf_counter()
    if chosen_provider == "gemini":
        vectors, tokens = _embed_gemini(
            texts, chosen_model, chosen_dims, role
        )
    elif chosen_provider == "nvidia":
        vectors, tokens = _embed_nvidia(
            texts, chosen_model, chosen_dims, role
        )
    elif chosen_provider == "local":
        vectors, tokens = _embed_local(texts, chosen_model)
        chosen_dims = len(vectors[0]) if vectors else chosen_dims
    else:
        raise EmbeddingError(f"Unsupported embedding provider: {chosen_provider!r}")

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return EmbeddingBatch(
        vectors=vectors,
        model=chosen_model,
        provider=chosen_provider,
        dimensions=chosen_dims,
        latency_ms=elapsed_ms,
        input_tokens=tokens,
    )


def embed_documents(
    texts: list[str],
    *,
    provider: str | None = None,
    model: str | None = None,
    dimensions: int | None = None,
) -> EmbeddingBatch:
    """Convenience wrapper for indexing document chunks."""
    return embed_texts(
        texts,
        role="document",
        provider=provider,
        model=model,
        dimensions=dimensions,
    )


def embed_query(
    query: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    dimensions: int | None = None,
) -> EmbeddingBatch:
    """Convenience wrapper for embedding a single search query."""
    return embed_texts(
        [query],
        role="query",
        provider=provider,
        model=model,
        dimensions=dimensions,
    )
