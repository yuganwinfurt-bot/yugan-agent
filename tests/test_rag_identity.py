import asyncio

import httpx
from fastapi.testclient import TestClient
from starlette.requests import Request

from yugan_agent import api, rag_bridge
from yugan_agent.auth import COOKIE_NAME, hash_password
from yugan_agent.config import Settings


def test_cookie_forwarding_is_local_and_session_only(monkeypatch):
    request = Request(
        {
            "type": "http",
            "headers": [(b"cookie", b"yugan_session=signed-session; unrelated=private-data")],
        }
    )
    monkeypatch.setattr(rag_bridge, "RAG_URL", "http://127.0.0.1:8000")
    assert rag_bridge.identity_headers(request) == {"Cookie": "yugan_session=signed-session"}
    monkeypatch.setattr(rag_bridge, "RAG_URL", "https://untrusted.example/rag")
    assert rag_bridge.identity_headers(request) == {}


def test_catalog_and_retrieval_use_the_same_identity(monkeypatch):
    calls = []

    async def handle(request):
        calls.append(request.headers.get("cookie"))
        path = request.url.path
        payload = (
            {"matches": []}
            if path.endswith("retrieve")
            else [{"id": "private", "name": "客服工单系统"}]
            if path.endswith("knowledge-bases")
            else []
        )
        return httpx.Response(200, json=payload)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        rag_bridge.httpx,
        "AsyncClient",
        lambda **kwargs: original(**kwargs, transport=httpx.MockTransport(handle)),
    )
    result = asyncio.run(
        rag_bridge.retrieve(
            "售后规则",
            rag_bridge.RagSelection(mode="custom", knowledge_base_ids=["private"]),
            headers={"Cookie": "yugan_session=signed-session"},
        )
    )
    assert result["knowledge_base_names"] == ["客服工单系统"]
    assert calls == ["yugan_session=signed-session"] * 3


def test_only_admin_can_publish_shared_model_and_forward_rag_identity(tmp_path, monkeypatch):
    settings = Settings(
        workspace=tmp_path / "workspace",
        database=tmp_path / "memory.db",
        log_file=tmp_path / "events.jsonl",
        admin_username="qa-admin",
        admin_password_hash=hash_password("test-only-password"),
        auth_signing_secret="test-only-signing-secret-" * 3,
    )
    application = api.create_app(settings, env_path=tmp_path / ".env")
    seen = []

    async def catalog(**kwargs):
        seen.append(kwargs.get("headers", {}))
        return {"projects": [], "knowledge_bases": []}

    monkeypatch.setattr(api, "rag_catalog", catalog)
    with TestClient(
        application, base_url="http://127.0.0.1:8020", client=("127.0.0.1", 50000)
    ) as client:
        client.get("/api/auth/status")
        application.state.support_model = {"name": "existing"}
        assert client.post("/api/support-model/active", json={}).status_code == 403
        assert application.state.support_model == {"name": "existing"}
        assert client.get("/api/rag/catalog").status_code == 200
        assert seen[-1] == {}
        assert (
            client.post(
                "/api/auth/login", json={"username": "qa-admin", "password": "test-only-password"}
            ).status_code
            == 200
        )
        assert client.get("/api/rag/catalog").status_code == 200
        assert seen[-1]["Cookie"].startswith(COOKIE_NAME + "=")
        response = client.post(
            "/api/support-model/active",
            json={
                "model": "qwen3.5:9b",
                "mode": "server",
                "endpoint": "configured",
            },
        )
        assert response.status_code == 200
