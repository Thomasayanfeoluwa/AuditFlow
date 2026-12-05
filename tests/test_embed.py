"""Unit tests for app/retrieval/embed.py."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from app.retrieval.embed import (
    EmbeddingError,
    embed_documents,
    embed_query,
    embed_texts,
    l2_normalize,
)


def test_l2_normalize_produces_unit_vector():
    vec = l2_normalize([3.0, 4.0])
    assert math.isclose(vec[0], 0.6, rel_tol=1e-6)
    assert math.isclose(vec[1], 0.8, rel_tol=1e-6)
    assert math.isclose(sum(x * x for x in vec), 1.0, rel_tol=1e-6)


def test_l2_normalize_handles_zero_vector():
    assert l2_normalize([0.0, 0.0, 0.0]) == [0.0, 0.0, 0.0]


def test_embed_empty_list_returns_empty_batch():
    batch = embed_documents([], provider="gemini")
    assert batch.vectors == []
    assert batch.latency_ms == 0.0


def test_embed_unsupported_provider_raises():
    with pytest.raises(EmbeddingError, match="Unsupported"):
        embed_texts(["hello"], provider="unknown_ai")


def test_gemini_2_omits_task_type_and_normalizes(monkeypatch):
    captured: dict = {}

    class FakeModels:
        def embed_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[3.0, 4.0] + [0.0] * 1534)]
            )

    class FakeClient:
        def __init__(self, api_key):
            captured["api_key"] = api_key
            self.models = FakeModels()

    monkeypatch.setattr("app.retrieval.embed.settings.gemini_api_key", "fake-key")
    monkeypatch.setattr("app.retrieval.embed.genai.Client", FakeClient)

    batch = embed_documents(["invoice text"], provider="gemini", model="gemini-embedding-2")
    assert captured["model"] == "gemini-embedding-2"
    assert getattr(captured["config"], "task_type", None) is None
    assert captured["config"].output_dimensionality == 1536
    assert len(batch.vectors[0]) == 1536
    assert math.isclose(batch.vectors[0][0], 0.6, rel_tol=1e-6)


def test_gemini_001_sets_task_type_for_query_and_document(monkeypatch):
    seen_configs = []

    class FakeModels:
        def embed_content(self, *, model, contents, config):
            seen_configs.append(config)
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[1.0] * 1536)]
            )

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr("app.retrieval.embed.settings.gemini_api_key", "fake-key")
    monkeypatch.setattr("app.retrieval.embed.genai.Client", FakeClient)

    embed_documents(["doc"], provider="gemini", model="gemini-embedding-001")
    embed_query("q", provider="gemini", model="gemini-embedding-001")
    assert seen_configs[0].task_type == "RETRIEVAL_DOCUMENT"
    assert seen_configs[1].task_type == "RETRIEVAL_QUERY"


def test_gemini_missing_key_raises(monkeypatch):
    monkeypatch.setattr("app.retrieval.embed.settings.gemini_api_key", "")
    with pytest.raises(EmbeddingError, match="GEMINI_API_KEY"):
        embed_query("test", provider="gemini")


def test_nvidia_sends_passage_and_query_input_types(monkeypatch):
    seen_payloads = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "data": [{"index": 0, "embedding": [3.0, 4.0] + [0.0] * 1022}],
                "usage": {"prompt_tokens": 7},
            }

    def fake_post(url, headers, json, timeout):
        seen_payloads.append(json)
        return FakeResponse()

    monkeypatch.setattr("app.retrieval.embed.settings.nvidia_nim_api_key", "nv-key")
    monkeypatch.setattr("app.retrieval.embed.httpx.post", fake_post)

    doc_batch = embed_documents(["doc"], provider="nvidia")
    q_batch = embed_query("question", provider="nvidia")

    assert seen_payloads[0]["input_type"] == "passage"
    assert seen_payloads[1]["input_type"] == "query"
    assert doc_batch.dimensions == 1024
    assert doc_batch.input_tokens == 7
    assert math.isclose(q_batch.vectors[0][0], 0.6, rel_tol=1e-6)


def test_nvidia_429_raises_embedding_error(monkeypatch):
    class FakeResponse:
        status_code = 429
        text = "rate limit exceeded"

    monkeypatch.setattr("app.retrieval.embed.settings.nvidia_nim_api_key", "nv-key")
    monkeypatch.setattr("app.retrieval.embed.httpx.post", lambda *a, **kw: FakeResponse())

    with pytest.raises(EmbeddingError, match="HTTP 429"):
        embed_query("test", provider="nvidia")


def test_local_embedder_mocked_and_normalized(monkeypatch):
    class FakeFastEmbed:
        def embed(self, texts):
            return [[0.0, 3.0, 4.0] + [0.0] * 381 for _ in texts]

    monkeypatch.setattr(
        "app.retrieval.embed._get_local_embedder", lambda model: FakeFastEmbed()
    )

    batch = embed_documents(["a", "b"], provider="local")
    assert batch.dimensions == 384
    assert len(batch.vectors) == 2
    assert math.isclose(batch.vectors[0][1], 0.6, rel_tol=1e-6)
    assert math.isclose(batch.vectors[0][2], 0.8, rel_tol=1e-6)
