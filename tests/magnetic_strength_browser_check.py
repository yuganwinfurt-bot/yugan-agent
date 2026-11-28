"""Pointer-driven checks for the real settings control; no cloud API calls."""

import json
import os
from pathlib import Path

from playwright.sync_api import expect


def rail_point(page, fraction):
    box = page.locator(".magnetic-strength-track").bounding_box()
    return box["x"] + box["width"] * fraction, box["y"] + box["height"] / 2


def visual(page):
    return page.locator(".magnetic-strength-slider").evaluate(
        "el => parseFloat(el.style.getPropertyValue('--strength-progress')) / 100"
    )


def settled(page):
    page.wait_for_function("""() => ['Idle', 'Settled'].includes(
        document.querySelector('.magnetic-strength-slider').dataset.state)
    """)


def select_level_by_pointer(page, fraction):
    x, y = rail_point(page, visual(page))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(*rail_point(page, fraction))
    page.mouse.up()
    settled(page)


def check_slider(page, cloud_requests):
    slider = page.locator("#model-strength")
    surface = page.locator(".magnetic-strength-slider")
    before_requests = len(cloud_requests)
    page.evaluate("""() => {
        const el = document.getElementById('model-strength');
        window.sliderQA = {inputs: [], changes: [], frames: [], recording: false};
        el.addEventListener('input', () => sliderQA.inputs.push(el.value));
        el.addEventListener('change', () => sliderQA.changes.push(el.value));
        const surface = document.querySelector('.magnetic-strength-slider');
        surface.addEventListener('pointerdown', event => {
            const s = document.querySelector('.magnetic-strength-slider');
            sliderQA.downBefore = parseFloat(s.style.getPropertyValue('--strength-progress'));
            const r = document.querySelector('.magnetic-strength-track').getBoundingClientRect();
            sliderQA.grabOffset = (event.clientX-r.left)/r.width-sliderQA.downBefore/100;
            if (Math.abs(sliderQA.grabOffset*r.width)>14) sliderQA.grabOffset=0;
            queueMicrotask(() => {
                sliderQA.downAfter = parseFloat(s.style.getPropertyValue('--strength-progress'));
            });
        }, true);
        window.startSliderRecording = () => {
            sliderQA.frames = []; sliderQA.recording = true; sliderQA.started = performance.now();
            const frame = now => {
                if (!sliderQA.recording) return;
                const s = document.querySelector('.magnetic-strength-slider');
                sliderQA.frames.push({ms: now - sliderQA.started, state: s.dataset.state,
                    p: parseFloat(s.style.getPropertyValue('--strength-progress')) / 100,
                    value: el.value});
                requestAnimationFrame(frame);
            };
            requestAnimationFrame(frame);
        };
    }""")

    def keyboard(key):
        slider.focus()
        page.keyboard.press(key)
        settled(page)

    def start_drag():
        page.mouse.move(*rail_point(page, visual(page)))
        page.mouse.down()

    def assert_position(fraction):
        assert abs(visual(page) - fraction) < 0.007, (visual(page), fraction)

    report = []
    for start_key, fractions, original, final in [
        ("Home", [0.06, 0.18, 0.35, 0.51, 0.78, 0.94, 1], "0", "2"),
        ("End", [0.94, 0.78, 0.51, 0.35, 0.18, 0.06, 0], "2", "0"),
    ]:
        keyboard(start_key)
        start_drag()
        for fraction in fractions:
            page.mouse.move(*rail_point(page, fraction))
            assert_position(fraction)
            expect(slider).to_have_value(original)
        page.mouse.up()
        settled(page)
        expect(slider).to_have_value(final)
    report.append("continuous drag both directions; 35% and 78% track the pointer")

    pause_samples = []
    for fraction, destination in [(0.18, 0), (0.38, 0.5), (0.83, 1)]:
        keyboard("Home")
        start_drag()
        page.evaluate("startSliderRecording()")
        page.mouse.move(*rail_point(page, fraction))
        assert_position(fraction)
        page.wait_for_timeout(90)
        assert_position(fraction)
        expect(slider).to_have_value("0")
        page.wait_for_function("""() =>
            sliderQA.frames.some(f => f.state === 'Snapping')
        """)
        page.wait_for_timeout(290)
        assert_position(destination)
        expect(slider).to_have_value("0")
        frames = page.evaluate("() => {sliderQA.recording=false; return sliderQA.frames}")
        snaps = [frame for frame in frames if frame["state"] == "Snapping"]
        finish = next(frame for frame in frames if frame["state"] == "Settled")
        assert 120 <= snaps[0]["ms"] <= 230, snaps[0]
        assert 180 <= finish["ms"] - snaps[0]["ms"] <= 285, finish
        assert any(
            abs(frame["p"] - fraction) > 0.003 and abs(frame["p"] - destination) > 0.003
            for frame in snaps
        )
        assert all(frame["value"] == "0" for frame in frames)
        assert max(frame["p"] for frame in snaps) <= max(fraction, destination) + 0.02
        assert min(frame["p"] for frame in snaps) >= min(fraction, destination) - 0.02
        pause_samples.append(
            {
                "at": fraction,
                "snap_started_ms": round(snaps[0]["ms"]),
                "duration_ms": round(finish["ms"] - snaps[0]["ms"]),
            }
        )
        page.mouse.up()
        settled(page)
        expect(slider).to_have_value(str(round(destination * 2)))
    report.append({"held_pause_preview_no_commit": pause_samples})

    # New movement must cancel the held-pointer magnet immediately.
    keyboard("Home")
    start_drag()
    page.mouse.move(*rail_point(page, 0.38))
    page.wait_for_timeout(185)
    expect(surface).to_have_attribute("data-state", "Snapping")
    page.mouse.move(*rail_point(page, 0.78))
    assert_position(0.78)
    page.wait_for_timeout(70)
    assert_position(0.78)
    expect(slider).to_have_value("0")
    page.mouse.up()
    expect(slider).to_have_value("2")
    page.wait_for_timeout(55)
    # Re-grab an in-flight thumb from its current visual position, not its committed endpoint.
    moving_position = visual(page)
    assert 0.78 < moving_position < 1
    start_drag()
    assert page.evaluate("Math.abs(sliderQA.downBefore-sliderQA.downAfter)") < 0.00001
    page.mouse.move(*rail_point(page, 0.35))
    assert_position(0.35 - page.evaluate("sliderQA.grabOffset"))
    page.mouse.up()
    settled(page)
    expect(slider).to_have_value("1")
    assert_position(0.5)
    report.append("pause interruption and re-grabbing in-flight thumb preserve live position")

    start_drag()
    for fraction in [0.1, 0.9, 0.2, 0.8, 0.35, 0.78, 0.18, 0.6, 0.4] * 3:
        page.mouse.move(*rail_point(page, fraction))
        assert_position(fraction)
        expect(slider).to_have_value("1")
    page.mouse.up()
    settled(page)
    page.wait_for_timeout(400)
    assert_position(0.5)
    expect(surface).to_have_attribute("data-state", "Settled")
    report.append("rapid left-right drags leave one stable final animation")

    for fraction, level in [(0.18, "0"), (0.38, "1"), (0.83, "2")]:
        previous = visual(page)
        previous_value = slider.input_value()
        page.mouse.move(*rail_point(page, fraction))
        page.mouse.down()
        assert abs(visual(page) - previous) < 0.04
        expect(slider).to_have_value(previous_value)
        page.mouse.up()
        expect(slider).to_have_value(level)
        settled(page)
    report.append("track clicks animate from the current position and confirm only on release")

    # Keyboard retains discrete accessible values.
    keyboard("Home")
    for key, value in [
        ("ArrowRight", "1"),
        ("ArrowUp", "2"),
        ("ArrowLeft", "1"),
        ("ArrowDown", "0"),
        ("End", "2"),
        ("Home", "0"),
    ]:
        keyboard(key)
        expect(slider).to_have_value(value)
        expect(slider).to_have_attribute("aria-valuetext", ["低", "标准", "高"][int(value)])
    report.append("arrow keys and Home/End retain accessible three-level operation")

    # A resize and CSS zoom must not invalidate pointer-coordinate mapping.
    for width, height, zoom in [(1600, 900, 1), (1280, 720, 1.25), (1920, 1080, 0.8)]:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("zoom => document.body.style.zoom=String(zoom)", zoom)
        keyboard("Home")
        start_drag()
        page.mouse.move(*rail_point(page, 0.78))
        assert_position(0.78)
        page.mouse.up()
        settled(page)
        expect(slider).to_have_value("2")
    page.evaluate("document.body.style.zoom='1'")
    page.set_viewport_size({"width": 1366, "height": 768})
    keyboard("Home")
    start_drag()
    page.mouse.move(*rail_point(page, 0.35))
    page.set_viewport_size({"width": 1600, "height": 900})
    page.mouse.move(*rail_point(page, 0.78))
    assert_position(0.78)
    page.mouse.up()
    settled(page)
    report.append("viewport resize, resize while dragging, and 80%/125% CSS zoom")

    # Real browser visual-viewport zoom, independent of the stylesheet's zoom property.
    page.set_viewport_size({"width": 1920, "height": 1080})
    keyboard("Home")
    zoom_session = page.context.new_cdp_session(page)
    zoom_session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1.25})
    viewport = page.evaluate("""() => ({scale:visualViewport.scale,
        x:visualViewport.offsetLeft, y:visualViewport.offsetTop})""")
    assert viewport["scale"] > 1.2

    def zoom_mouse(kind, fraction, **kwargs):
        x, y = rail_point(page, fraction)
        zoom_session.send(
            "Input.dispatchMouseEvent",
            {
                "type": kind,
                "x": x,
                "y": y,
                **kwargs,
            },
        )

    zoom_mouse("mouseMoved", 0)
    zoom_mouse("mousePressed", 0, button="left", buttons=1, clickCount=1)
    zoom_mouse("mouseMoved", 0.78, buttons=1)
    assert_position(0.78)
    zoom_mouse("mouseReleased", 0.78, button="left", buttons=0, clickCount=1)
    settled(page)
    expect(slider).to_have_value("2")
    zoom_session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1})
    zoom_session.detach()
    report.append("125% browser visual-viewport zoom")

    # Native Chromium touch/pen Pointer Events exercise Pointer Capture too.
    session = page.context.new_cdp_session(page)
    keyboard("Home")
    session.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 1})
    x, y = rail_point(page, 0)
    session.send(
        "Input.dispatchTouchEvent",
        {
            "type": "touchStart",
            "touchPoints": [{"x": x, "y": y}],
        },
    )
    x, y = rail_point(page, 0.78)
    session.send(
        "Input.dispatchTouchEvent",
        {
            "type": "touchMove",
            "touchPoints": [{"x": x, "y": y}],
        },
    )
    assert_position(0.78)
    expect(slider).to_have_value("0")
    session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    settled(page)
    expect(slider).to_have_value("2")
    x, y = rail_point(page, 1)
    session.send(
        "Input.dispatchTouchEvent",
        {
            "type": "touchStart",
            "touchPoints": [{"x": x, "y": y}],
        },
    )
    x, y = rail_point(page, 0.35)
    session.send(
        "Input.dispatchTouchEvent",
        {
            "type": "touchMove",
            "touchPoints": [{"x": x, "y": y}],
        },
    )
    session.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
    settled(page)
    expect(slider).to_have_value("2")
    assert_position(1)
    session.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
    x, y = rail_point(page, 1)
    session.send(
        "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "pointerType": "pen"}
    )
    session.send(
        "Input.dispatchMouseEvent",
        {
            "type": "mousePressed",
            "x": x,
            "y": y,
            "button": "left",
            "buttons": 1,
            "clickCount": 1,
            "pointerType": "pen",
        },
    )
    x, y = rail_point(page, 0.18)
    session.send(
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": x, "y": y, "buttons": 1, "pointerType": "pen"},
    )
    assert_position(0.18)
    session.send(
        "Input.dispatchMouseEvent",
        {
            "type": "mouseReleased",
            "x": x,
            "y": y,
            "button": "left",
            "buttons": 0,
            "clickCount": 1,
            "pointerType": "pen",
        },
    )
    settled(page)
    expect(slider).to_have_value("0")
    session.detach()
    report.append("Chromium touch and pen simulation")

    # Capability disabling still belongs to the existing model form.
    page.locator("#model-vendor").select_option("openai")
    page.locator("#model-choice").select_option("gpt-4.1-mini")
    expect(slider).to_be_disabled()
    before_disabled = visual(page)
    page.mouse.click(*rail_point(page, 0.83))
    page.wait_for_timeout(280)
    assert visual(page) == before_disabled
    expect(slider).to_have_value("1")
    page.locator("#model-vendor").select_option("deepseek")
    expect(slider).to_be_enabled()
    assert len(cloud_requests) == before_requests
    values = page.evaluate("[...sliderQA.inputs, ...sliderQA.changes]")
    assert values and set(values) <= {"0", "1", "2"}, values
    keyboard("Home")
    keyboard("ArrowRight")
    page.set_viewport_size({"width": 1366, "height": 768})
    report.append("disabled model ignores pointers; every confirmed value is 0, 1 or 2")
    output = os.environ.get("YUGAN_UI_QA_SCREENSHOTS_DIR")
    if output:
        folder = Path(output)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "magnetic-slider-results.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print("Magnetic slider PASS:", json.dumps(report, ensure_ascii=False))
