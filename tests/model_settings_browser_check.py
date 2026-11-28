"""Run real Chromium UI against an isolated app; all cloud requests use fake responses."""

import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from magnetic_strength_browser_check import check_slider, select_level_by_pointer
from playwright.sync_api import expect, sync_playwright

from yugan_agent.api import create_app
from yugan_agent.config import Settings


def main():
    with tempfile.TemporaryDirectory(prefix="yugan-model-ui-") as folder:
        temp = Path(folder)
        settings = Settings(
            provider="mock",
            workspace=temp / "workspace",
            database=temp / "memory.db",
            log_file=temp / "events.jsonl",
        )
        app = create_app(settings, env_path=temp / ".env")
        origin = "http://127.0.0.1:18020"
        with TestClient(app, base_url=origin, client=("127.0.0.1", 51000)) as client:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    headless=True,
                )
                context = browser.new_context(viewport={"width": 1366, "height": 768})
                page = context.new_page()
                errors, requests = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                mode = {"status": 200}

                def route_request(route):
                    request = route.request
                    if request.url.startswith(origin):
                        parsed = urlsplit(request.url)
                        if parsed.path == "/api/models/server-ollama":
                            route.fulfill(json={"models": ["test-ollama"], "connected": True})
                            return
                        response = client.request(
                            request.method,
                            parsed.path + ("?" + parsed.query if parsed.query else ""),
                            content=request.post_data_buffer,
                            headers={
                                k: v
                                for k, v in request.headers.items()
                                if k in {"content-type", "origin", "authorization"}
                            },
                        )
                        route.fulfill(
                            status=response.status_code,
                            body=response.content,
                            content_type=response.headers.get("content-type"),
                        )
                        return
                    if request.method != "POST":
                        route.abort()
                        return
                    body = request.post_data_json
                    requests.append({"url": request.url, "body": body})
                    if mode["status"] != 200:
                        route.fulfill(
                            status=mode["status"],
                            json={"error": {"message": "TEST-KEY-DO-NOT-EXPOSE"}},
                        )
                    elif request.url.endswith("/messages"):
                        route.fulfill(
                            json={"type": "message", "content": [{"type": "text", "text": "OK"}]}
                        )
                    else:
                        route.fulfill(
                            json={"choices": [{"message": {"role": "assistant", "content": "OK"}}]}
                        )

                context.route("**/*", route_request)
                page.goto(origin + "/?view=settings")
                expect(page.locator("#model-vendor")).to_have_value("deepseek")
                expect(page.locator("#model-choice option")).to_have_count(3)
                check_slider(page, requests)
                expect(page.locator("#view-model-advanced")).not_to_be_visible()
                expect(page.locator("#model-catalog-note, #model-settings-help")).to_have_count(0)
                page.locator("#model-name").fill("高级设置往返测试")
                page.locator("#model-strength").fill("2")
                page.locator("#model-key").fill("TEST-KEY-DO-NOT-EXPOSE")
                before_advanced = len(requests)
                page.locator("#open-model-advanced").click()
                expect(page.locator("#view-model-advanced")).to_be_visible()
                expect(page.locator("#view-settings")).not_to_be_visible()
                assert "view=model-advanced" in page.url
                assert len(context.pages) == 1
                expect(page.locator("#page-name")).to_have_text("高级模型设置")
                advanced_metrics = page.evaluate("""() => {
                    const card = document.getElementById('model-advanced');
                    const save = document.getElementById('save-model-advanced')
                        .getBoundingClientRect();
                    return {
                        internal: card.scrollHeight - card.clientHeight,
                        overflow: getComputedStyle(card).overflowY,
                        saveBottom: save.bottom,
                    };
                }""")
                assert advanced_metrics["internal"] <= 1, advanced_metrics
                assert advanced_metrics["overflow"] == "visible", advanced_metrics
                assert advanced_metrics["saveBottom"] < 768, advanced_metrics
                screenshot_dir = os.environ.get("YUGAN_UI_QA_SCREENSHOTS_DIR")
                if screenshot_dir:
                    target = Path(screenshot_dir)
                    target.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(target / "advanced-1366x768.png"), full_page=True)
                page.go_back()
                expect(page.locator("#view-settings")).to_be_visible()
                page.go_forward()
                expect(page.locator("#view-model-advanced")).to_be_visible()
                page.locator("#model-endpoint").fill("http://invalid.example.test")
                page.locator("#save-model-advanced").click()
                expect(page.locator("#model-advanced-status")).to_contain_text("HTTPS")
                page.locator("#restore-model-defaults").click()
                expect(page.locator("#model-endpoint")).to_have_value("https://api.deepseek.com")
                page.locator("#model-id").fill("yuganWinfurt")
                page.locator("#save-model-advanced").click()
                expect(page.locator("#model-advanced-status")).to_contain_text("当前厂商不支持")
                page.locator("#restore-model-defaults").click()
                page.locator("#model-endpoint").fill("https://mirror.example.test/v1")
                # Even implicit form submission in the advanced view only saves the draft.
                page.locator("#model-form").evaluate("form => form.requestSubmit()")
                expect(page.locator("#view-settings")).to_be_visible()
                assert len(requests) == before_advanced
                assert app.state.support_model is None
                expect(page.locator("#model-name")).to_have_value("高级设置往返测试")
                expect(page.locator("#model-key")).to_have_value("TEST-KEY-DO-NOT-EXPOSE")
                expect(page.locator("#model-strength")).to_have_value("2")
                page.locator("#open-model-advanced").click()
                page.locator("#model-endpoint").fill("https://cancel.example.test/v1")
                page.locator("#cancel-model-advanced").click()
                assert (
                    page.locator("#model-endpoint").input_value()
                    == "https://mirror.example.test/v1"
                )
                page.locator("#open-model-advanced").click()
                page.locator("#restore-model-defaults").click()
                page.locator("#save-model-advanced").click()
                expect(page.locator("#view-settings")).to_be_visible()
                page.locator("#model-name").fill("")
                page.locator("#model-strength").fill("1")
                page.locator("#reveal-model-key").click()
                expect(page.locator("#model-key")).to_have_attribute("type", "text")
                page.locator("#reveal-model-key").click()
                page.locator("#save-model").click()
                expect(page.locator("#model-settings-status")).to_contain_text("已验证、保存并启用")
                storage_key = page.evaluate(
                    "Object.keys(localStorage).find(x => x.startsWith('yugan-model-profiles:'))"
                )
                saved = page.evaluate("key => localStorage.getItem(key)", storage_key)
                active = json.loads(saved)["active_id"]
                assert app.state.support_model["model"] == "deepseek-flash"
                assert app.state.support_model["strength"] == "standard"
                for fraction, strength in [(0.18, "low"), (0.38, "standard"), (0.83, "high")]:
                    page.locator("#saved-model-list button").filter(has_text="编辑").first.click()
                    select_level_by_pointer(page, fraction)
                    page.locator("#save-model").click()
                    expect(page.locator("#model-settings-status")).to_contain_text(
                        "已验证、保存并启用"
                    )
                    stored = json.loads(
                        page.evaluate("key => localStorage.getItem(key)", storage_key)
                    )
                    assert stored["models"][0]["strength"] == strength
                    assert app.state.support_model["strength"] == strength
                saved = page.evaluate("key => localStorage.getItem(key)", storage_key)
                assert json.loads(saved)["models"][0]["strength"] == "high"
                assert app.state.support_model["strength"] == "high"
                page.locator("#model-key").fill("TEST-KEY-DO-NOT-EXPOSE")
                for level, value in enumerate(["low", "high", "max"]):
                    page.locator("#model-strength").fill(str(level))
                    page.locator("#test-model").click()
                    expect(page.locator("#model-settings-status")).to_contain_text("测试通过")
                    assert requests[-1]["body"]["reasoning_effort"] == value
                for status, hint in [
                    (401, "Key 验证失败"),
                    (403, "权限"),
                    (404, "模型 ID"),
                    (429, "频率"),
                ]:
                    mode["status"] = status
                    page.locator("#save-model").click()
                    expect(page.locator("#model-settings-status")).to_contain_text(hint)
                    assert page.evaluate("key => localStorage.getItem(key)", storage_key) == saved
                    assert app.state.support_model["model"] == "deepseek-flash"
                assert (
                    "TEST-KEY-DO-NOT-EXPOSE"
                    not in page.locator("#model-settings-status").inner_text()
                )
                mode["status"] = 200
                page.locator("#open-model-advanced").click()
                page.locator("#model-id").fill("yuganWinfurt")
                before = len(requests)
                page.locator("#save-model-advanced").click()
                expect(page.locator("#model-advanced-status")).to_contain_text("当前厂商不支持")
                assert len(requests) == before
                assert page.locator("#model-id").input_value() == "yuganWinfurt"
                page.locator("#model-id").fill("deepseek-v4-pro")
                page.locator("#save-model-advanced").click()
                page.locator("#test-model").click()
                expect(page.locator("#model-settings-status")).to_contain_text("测试通过")
                # Changing providers resets IDs but keeps the key and requires acknowledgement.
                for vendor_id, endpoint, model_id in [
                    ("openai", "https://api.openai.com/v1", "gpt-5.4"),
                    (
                        "gemini",
                        "https://generativelanguage.googleapis.com/v1beta/openai",
                        "gemini-4-hydrogen",
                    ),
                    ("anthropic", "https://api.anthropic.com", "claude-sonnet-4-6"),
                    ("qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
                    ("glm", "https://open.bigmodel.cn/api/paas/v4", "glm-4.7"),
                    ("kimi", "https://api.moonshot.cn/v1", "kimi-k3.1-pro"),
                ]:
                    page.locator("#model-vendor").select_option(vendor_id)
                    assert page.locator("#model-id").input_value() == model_id
                    assert page.locator("#model-endpoint").input_value() == endpoint
                    assert page.locator("#model-key").input_value() == "TEST-KEY-DO-NOT-EXPOSE"
                    page.locator("#save-model").click()
                    expect(page.locator("#model-settings-status")).to_contain_text("确认现有 Key")
                    page.locator("#confirm-model-key").check()
                    page.locator("#test-model").click()
                    expect(page.locator("#model-settings-status")).to_contain_text("测试通过")
                    if vendor_id in {"qwen", "glm"}:
                        expect(page.locator("#model-strength")).to_be_disabled()
                        assert "reasoning_effort" not in requests[-1]["body"]
                page.locator("#model-vendor").select_option("custom")
                page.locator("#confirm-model-key").check()
                page.locator("#open-model-advanced").click()
                page.locator("#model-id").fill("my-private-model")
                page.locator("#model-endpoint").fill("https://custom.example.test/v1")
                page.locator("#back-model-settings").click()
                page.locator("#open-model-advanced").click()
                assert page.locator("#model-id").input_value() == "my-private-model"
                page.locator("#save-model-advanced").click()
                page.locator("#test-model").click()
                expect(page.locator("#model-settings-status")).to_contain_text("测试通过")
                assert requests[-1]["url"] == "https://custom.example.test/v1/chat/completions"
                page.reload()
                expect(page.locator("#saved-model-list")).to_contain_text("DeepSeek")
                assert (
                    json.loads(page.evaluate("key => localStorage.getItem(key)", storage_key))[
                        "active_id"
                    ]
                    == active
                )
                # Edit validation failure must preserve the same saved secret and active selection.
                page.locator("#saved-model-list button").filter(has_text="编辑").first.click()
                page.locator("#open-model-advanced").click()
                assert "model_profile=" in page.url
                page.locator("#model-endpoint").fill("https://unsaved.example.test/v1")
                page.reload()
                expect(page.locator("#view-model-advanced")).to_be_visible()
                expect(page.locator("#model-endpoint")).to_have_value("https://api.deepseek.com")
                assert page.evaluate("key => localStorage.getItem(key)", storage_key) == saved
                page.locator("#back-model-settings").click()
                page.locator("#model-key").fill("wrong key with spaces")
                page.locator("#save-model").click()
                expect(page.locator("#model-settings-status")).to_contain_text("空格")
                assert page.evaluate("key => localStorage.getItem(key)", storage_key) == saved
                page.locator("#cancel-model-edit").click()
                # Exercise the actual Agent browser call with the saved strength.
                page.locator('.nav[data-view="chat"]').first.click()
                page.locator("#prompt").fill("只回复 OK")
                page.locator("#send").click()
                expect(page.locator("#messages .message-content").last).to_have_text("OK")
                assert requests[-1]["body"]["reasoning_effort"] == "max"
                assert requests[-1]["body"]["thinking"] == {"type": "enabled"}
                page.locator('.workspace-tab[data-view="settings"]').click()
                expect(page.locator("#vision-model-select option")).to_have_count(2)
                page.locator("#vision-model-select").select_option(active)
                page.reload()
                expect(page.locator("#vision-model-select")).to_have_value(active)
                page.locator("#saved-model-list button").filter(has_text="刷新").first.click()
                expect(page.locator("#saved-model-list")).to_contain_text("test-ollama")
                # A large saved list may scroll, while the basic form must remain fully visible.
                page.evaluate(
                    """key => {
                    const data = JSON.parse(localStorage.getItem(key));
                    data.models.push(...Array.from({length: 18}, (_, index) => ({
                        ...data.models[0], id: `test-extra-${index}`, name: `测试模型 ${index + 1}`
                    })));
                    localStorage.setItem(key, JSON.stringify(data));
                }""",
                    storage_key,
                )
                page.reload()
                expect(page.locator("#saved-model-list")).to_contain_text("测试模型 18")
                for width, height in [
                    (1366, 768),
                    (1600, 900),
                    (1920, 1080),
                    (1280, 720),
                    (1366, 650),
                    (900, 600),
                    (390, 844),
                ]:
                    page.set_viewport_size({"width": width, "height": height})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                    page.locator("#view-settings").evaluate("view => {view.scrollTop = 0}")
                    metrics = page.evaluate("""() => {
                        const form = document.getElementById('model-form');
                        const view = document.getElementById('view-settings');
                        const list = document.getElementById('saved-model-list');
                        const ids = ['model-name','model-vendor','model-choice','model-key',
                                     'model-strength','open-model-advanced','test-model','save-model'];
                        return {
                            internal: form.scrollHeight - form.clientHeight,
                            overflow: getComputedStyle(form).overflowY,
                            clipped: ids.filter(id => {
                                const r = document.getElementById(id).getBoundingClientRect();
                                return r.top < view.getBoundingClientRect().top ||
                                    r.bottom > innerHeight;
                            }),
                            occluded: ids.filter(id => {
                                const el = document.getElementById(id);
                                const r = el.getBoundingClientRect();
                                const target = el.closest('.magnetic-strength-slider') || el;
                                const hit = document.elementFromPoint(
                                    r.left + r.width/2, r.top + r.height/2);
                                return !hit || (hit !== target && !target.contains(hit));
                            }),
                            pageOverflow: view.scrollHeight - view.clientHeight,
                            outerOverflow: document.documentElement.scrollHeight - innerHeight,
                            savedScroll: list.scrollHeight > list.clientHeight,
                            geometry: Object.fromEntries(['view-settings','model-form',
                                'saved-model-list'].map(id => {
                                const el = document.getElementById(id);
                                const r = el.getBoundingClientRect();
                                return [id, {top:r.top,bottom:r.bottom,height:r.height}];
                            })),
                            hero: document.querySelector('.settings-hero')
                                .getBoundingClientRect().height,
                        };
                    }""")
                    print(f"Layout {width}x{height}: {metrics}")
                    screenshot_dir = os.environ.get("YUGAN_UI_QA_SCREENSHOTS_DIR")
                    if screenshot_dir:
                        target = Path(screenshot_dir)
                        target.mkdir(parents=True, exist_ok=True)
                        page.screenshot(
                            path=str(target / f"models-{width}x{height}.png"), full_page=True
                        )
                    assert metrics["internal"] <= 1, (width, height, metrics)
                    assert metrics["overflow"] == "visible", (width, height, metrics)
                    assert metrics["outerOverflow"] <= 1, (width, height, metrics)
                    if width >= 1200:
                        assert not metrics["clipped"], (width, height, metrics)
                        assert not metrics["occluded"], (width, height, metrics)
                        assert metrics["pageOverflow"] <= 1, (width, height, metrics)
                        assert metrics["savedScroll"], (width, height, metrics)
                    else:
                        page.locator("#save-model").scroll_into_view_if_needed()
                    expect(page.locator("#save-model")).to_be_visible()
                page.set_viewport_size({"width": 390, "height": 844})
                page.locator("#open-model-advanced").click()
                expect(page.locator("#view-model-advanced")).to_be_visible()
                page.locator("#save-model-advanced").scroll_into_view_if_needed()
                expect(page.locator("#save-model-advanced")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                if screenshot_dir:
                    page.screenshot(path=str(target / "advanced-390x844.png"), full_page=True)
                page.locator("#back-model-settings").click()
                # Deleting the active profile must not auto-activate an untested fallback.
                page.set_viewport_size({"width": 1366, "height": 768})
                page.locator("#saved-model-list button").filter(has_text="删除").first.click()
                page.locator('#delete-model-dialog button[value="delete"]').click()
                page.reload()
                expect(page.locator("#saved-model-list")).not_to_contain_text("使用中")
                assert app.state.support_model is None
                assert not errors, errors
                print(
                    "PASS: providers, adapters, strength, API errors, autofill, custom overrides, "
                    "edit rollback, reload, relay sync, Agent chat, vision, Ollama refresh, "
                    "advanced page roundtrip/defaults/cancel/refresh, 7 viewport sizes; "
                    "no real cloud requests."
                )
                browser.close()


if __name__ == "__main__":
    main()
