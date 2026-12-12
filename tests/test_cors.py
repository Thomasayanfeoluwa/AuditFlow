"""Tests for CORS origin parsing, Vercel preview matching, and unauthorized-origin rejection."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.main import _parse_cors_origins


def _make_cors_client(raw_origins: str) -> TestClient:
    exact, origin_regex = _parse_cors_origins(raw_origins)
    test_app = FastAPI()
    test_app.add_middleware(
        CORSMiddleware,
        allow_origins=exact,
        allow_origin_regex=origin_regex,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @test_app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return TestClient(test_app)


def test_parse_cors_origins_separates_exact_and_wildcard() -> None:
    raw = (
        "http://localhost:5173/,"
        "https://ledgewise-ai.vercel.app,"
        "https://ledgewise-*-thomasayanfeoluwa.vercel.app,"
        "*"
    )
    exact, regex = _parse_cors_origins(raw)
    assert exact == ["http://localhost:5173", "https://ledgewise-ai.vercel.app"]
    assert regex is not None


def test_cors_allows_prod_and_vercel_previews_and_rejects_unknown_origins() -> None:
    raw = (
        "http://localhost:5173,"
        "https://ledgewise-ai.vercel.app,"
        "https://ledgewise-*-thomasayanfeoluwa.vercel.app"
    )
    client = _make_cors_client(raw)

    allowed_origins = [
        "http://localhost:5173",
        "https://ledgewise-ai.vercel.app",
        "https://ledgewise-21qyhplsv-thomasayanfeoluwa.vercel.app",
        "https://ledgewise-ai-git-feature-preview-thomasayanfeoluwa.vercel.app",
    ]
    for origin in allowed_origins:
        res = client.get("/health", headers={"Origin": origin})
        assert res.status_code == 200
        assert res.headers.get("access-control-allow-origin") == origin

        preflight = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == origin

    rejected_origins = [
        "https://evil.example.com",
        "https://attacker.vercel.app",
        "https://ledgewise-evil.attacker-thomasayanfeoluwa.vercel.app",
        "https://ledgewise-ai.vercel.app.evil.com",
        "http://ledgewise-ai.vercel.app",
    ]
    for origin in rejected_origins:
        res = client.get("/health", headers={"Origin": origin})
        assert res.status_code == 200
        assert "access-control-allow-origin" not in res.headers

        preflight = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in preflight.headers
