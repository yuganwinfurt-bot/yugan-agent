import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from yugan_agent.config import Settings
from yugan_agent.model_catalog import catalog, strength_parameters
from yugan_agent.support_models import install_support_model_routes


@pytest.mark.parametrize("level", ["low", "standard", "high"])
def test_every_catalog_model_strength_is_explicit(level):
    for spec in catalog()["providers"]:
        for model in spec["models"]:
            profile = {"vendor_id": spec["id"], "model": model["id"], "strength": level}
            if model.get("effort"):
                assert strength_parameters(profile) == model["effort"][level]
                assert "temperature" not in strength_parameters(profile)
            elif level == "standard":
                assert strength_parameters(profile) == {}
            else:
                with pytest.raises(ValueError, match="强度"):
                    strength_parameters(profile)


@pytest.mark.parametrize("spec", [p for p in catalog()["providers"] if p["models"]])
def test_support_relay_strength_protocol_and_failed_update_preservation(spec, monkeypatch):
    requests = []
    original = httpx.AsyncClient

    def respond(request):
        requests.append(request)
        if spec["provider"] == "anthropic":
            return httpx.Response(200, json={"content": [{"type": "text", "text": "客服回答"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "客服回答"}}]})

    class MockClient(original):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr("yugan_agent.support_models.httpx.AsyncClient", MockClient)
    app = FastAPI()

    class Auth:
        def role(self, request):
            return "admin"

    install_support_model_routes(
        app, Settings(support_service_token=SecretStr("test-bridge-token")), Auth(), lambda: None
    )
    model = spec["models"][0]
    profile = {
        "vendor_id": spec["id"],
        "vendor": spec["vendor"],
        "provider": spec["provider"],
        "model": model["id"],
        "endpoint": spec["endpoint"],
        "api_key": "test-only-key",
        "strength": "high" if model.get("effort") else "standard",
    }
    with TestClient(app, client=("127.0.0.1", 50100)) as client:
        result = client.post("/api/support-model/active", json=profile)
        assert result.status_code == 200
        assert "test-only-key" not in result.text
        bad = {**profile, "model": "yuganWinfurt"}
        assert client.post("/api/support-model/active", json=bad).status_code == 422
        assert app.state.support_model["model"] == model["id"]
        response = client.post(
            "/api/support-model/completions",
            json={"messages": [{"role": "user", "content": "你好"}]},
            headers={"x-support-token": "test-bridge-token"},
        )
        assert response.status_code == 200
        assert response.json()["content"] == "客服回答"
    sent = json.loads(requests[0].content)
    for key, value in strength_parameters(profile).items():
        assert sent[key] == value
    if spec["provider"] == "anthropic":
        assert requests[0].url.path == "/v1/messages"
        assert requests[0].headers["x-api-key"] == "test-only-key"
    else:
        assert requests[0].url.path.endswith("/chat/completions")


def test_legacy_model_stays_compatible_without_invented_effort():
    profile = {"model": "legacy-private-model", "endpoint": "https://example.test/v1"}
    assert strength_parameters(profile) == {}
