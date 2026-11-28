"""Shared, reviewed model capabilities for browser settings and the support relay."""

import json
from functools import lru_cache
from importlib.resources import files
from urllib.parse import urlsplit


@lru_cache
def catalog() -> dict:
    return json.loads(files("yugan_agent").joinpath("web/model-catalog.json").read_text("utf-8"))


def provider_for(profile: dict) -> dict:
    providers = catalog()["providers"]
    vendor_id = profile.get("vendor_id")
    if vendor_id:
        return next((item for item in providers if item["id"] == vendor_id), {})
    host = urlsplit(profile.get("endpoint", "")).hostname
    return next((item for item in providers if host in item["hosts"]), providers[-1])


def strength_parameters(profile: dict) -> dict:
    spec = provider_for(profile)
    cap = next((item for item in spec.get("models", []) if item["id"] == profile["model"]), {})
    strength = profile.get("strength") or "standard"
    strength = {"auto": "standard", "medium": "standard", "max": "high"}.get(strength, strength)
    if strength not in {"low", "standard", "high"}:
        raise ValueError("当前模型不支持所选推理强度")
    if not cap.get("effort"):
        if strength != "standard":
            raise ValueError("当前模型不支持所选推理强度")
        return {}
    return cap["effort"][strength]


def validate_relay_profile(profile: dict) -> None:
    """Reject malformed new profiles without invalidating imported legacy profiles."""
    spec = provider_for(profile)
    if profile.get("vendor_id"):
        if not spec:
            raise ValueError("请选择 AI 厂商")
        if spec["id"] != "custom" and not any(
            item["id"] == profile["model"] for item in spec["models"]
        ):
            raise ValueError("当前厂商不支持所选模型")
        if profile["provider"] != spec["provider"]:
            raise ValueError("厂商与请求协议不匹配")
    if profile["mode"] == "server":
        return
    url = urlsplit(profile["endpoint"])
    local = url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not url.hostname
        or (url.scheme != "https" and not (local and url.scheme == "http"))
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("模型接口地址无效")
    key = profile["api_key"]
    if profile["mode"] != "local" and not key:
        raise ValueError("API Key 不能为空")
    if any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("API Key 含空格、换行或非法字符")
    strength_parameters(profile)
