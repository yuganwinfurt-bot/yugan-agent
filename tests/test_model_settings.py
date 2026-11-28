import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from yugan_agent.api import create_app
from yugan_agent.config import Settings
from yugan_agent.models import Message
from yugan_agent.providers import OpenAIProvider
from yugan_agent.settings_store import new_profile, resolve_target


def test_provider_is_inferred_from_base_url_not_key():
    deepseek = resolve_target("", "")
    assert (deepseek.vendor, deepseek.provider, deepseek.model, deepseek.thinking) == (
        "DeepSeek",
        "compatible",
        "deepseek-flash",
        "disabled",
    )
    assert resolve_target("https://api.openai.com/v1", "gpt-4.1-mini").provider == "openai"
    assert resolve_target("https://api.anthropic.com", "claude-haiku-4-5").provider == "anthropic"
    assert resolve_target("https://dashscope.aliyuncs.com", "").model == "qwen-plus"
    assert resolve_target("https://open.bigmodel.cn/api/paas/v4", "glm-4").vendor == "智谱 GLM"
    kimi = resolve_target("https://api.moonshot.cn/v1", "kimi-k3")
    assert (kimi.vendor, kimi.provider, kimi.model) == ("Kimi", "compatible", "kimi-k3")
    assert new_profile("Kimi K3", "test-key", kimi).public()["effort_supported"] is True
    assert (
        new_profile(
            "Kimi K2.6", "test-key", resolve_target("https://api.moonshot.cn/v1", "kimi-k2.6")
        ).public()["effort_supported"]
        is False
    )
    local = resolve_target("http://127.0.0.1:11434/v1", "qwen3.5:9b")
    assert (local.vendor, local.provider, local.base_url) == (
        "Ollama",
        "compatible",
        "http://127.0.0.1:11434/v1",
    )
    assert new_profile("本地", "", local).public()["mode"] == "local"
    with pytest.raises(ValueError):
        resolve_target("http://example.com/v1", "model")
    with pytest.raises(ValueError):
        resolve_target("https://api.openai.com/v1", "")
    with pytest.raises(ValueError):
        resolve_target("https://api.moonshot.cn/v1/chat/completions", "kimi-k3")


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/settings/model"),
        ("POST", "/api/settings/models"),
        ("PUT", "/api/settings/models/test"),
        ("POST", "/api/settings/models/test/activate"),
        ("DELETE", "/api/settings/models/test"),
        ("GET", "/api/settings/local-models"),
    ],
)
def test_model_storage_is_browser_only_and_never_saves_keys(tmp_path, method, path):
    env_path = tmp_path / ".env"
    before = "YUGAN_WORKSPACE=./workspace\nYUGAN_PROVIDER=mock\n"
    env_path.write_text(before, encoding="utf-8")
    settings = Settings(
        provider="mock",
        workspace=tmp_path / "workspace",
        database=tmp_path / "memory.db",
        log_file=tmp_path / "events.jsonl",
    )
    with TestClient(create_app(settings, env_path=env_path)) as client:
        response = client.request(method, path, json={"api_key": "test-only-secret"})
        assert response.status_code == 410
        assert "test-only-secret" not in response.text
        assert client.get("/api/settings/models").json() == {
            "active_model_id": None,
            "models": [],
            "storage": "browser",
        }
    assert env_path.read_text(encoding="utf-8") == before
    assert not (tmp_path / ".yugan/model_profiles.json").exists()


@pytest.mark.asyncio
async def test_local_ollama_request_bypasses_environment_proxy(monkeypatch):
    requests = []
    clients = []
    original_client = httpx.AsyncClient

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "qwen3.5:9b",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "本地回答"},
                    }
                ],
            },
        )

    class MockLocalClient(original_client):
        def __init__(self, **kwargs):
            clients.append(kwargs)
            super().__init__(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr("yugan_agent.providers.httpx.AsyncClient", MockLocalClient)
    provider = OpenAIProvider(
        Settings(
            provider="compatible",
            model="qwen3.5:9b",
            base_url="http://127.0.0.1:11434/v1",
            api_key=SecretStr("ollama"),
        )
    )
    try:
        result = await provider.complete([Message(role="user", content="你好")], [])
    finally:
        await provider.close()
    assert result.content == "本地回答"
    assert clients[0]["trust_env"] is False
    assert requests[0].url.path == "/v1/chat/completions"
