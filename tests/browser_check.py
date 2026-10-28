"""Fixed-stage interaction regression with controlled WebSocket captions."""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs"
OUTPUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:18761"


def send_caption(socket, index, text=None):
    socket.send(json.dumps({"type": "transcript", "id": index, "start": index * 4,
                            "text": f"Caption {index}: attention helps us understand the context."}))
    socket.send(json.dumps({"type": "translation", "id": index, "latency": 1.2,
                            "text": text or f"第{index}句：注意力帮助我们理解上下文。"}))


def check_viewport(page):
    return page.evaluate("""() => ({
      width: innerWidth, height: innerHeight, scrollY,
      documentWidth: document.documentElement.scrollWidth,
      documentHeight: document.documentElement.scrollHeight
    })""")


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(channel="msedge", headless=True,
        args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    context = browser.new_context(viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True, accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    routes = []

    def route_socket(socket):
        routes.append(socket)

        def on_message(data):
            if not isinstance(data, str):
                return
            message = json.loads(data)
            if message["type"] == "start":
                assert "token" not in message
                socket.send('{"type":"ready"}')
            elif message["type"] == "stop":
                socket.send('{"type":"stopped"}')

        socket.on_message(on_message)

    page.route_web_socket("**/ws/captions", route_socket)
    page.goto(URL, wait_until="networkidle")
    page.get_by_text("服务已就绪", exact=True).wait_for()
    assert page.locator('input[type="password"]').count() == 0
    page.screenshot(path=str(OUTPUT / "stage-iphone-ready.png"))
    canvas_first = page.locator('#particle-field').evaluate('el => el.toDataURL()')
    page.wait_for_timeout(180)
    assert canvas_first != page.locator('#particle-field').evaluate('el => el.toDataURL()')
    page.get_by_role("button", name="开始听讲", exact=False).click()
    page.get_by_text("正在聆听", exact=True).wait_for(timeout=10000)
    stage_before = page.locator('#caption-stage').bounding_box()
    for index in range(1, 121):
        send_caption(routes[-1], index)
    page.wait_for_function("document.getElementById('current-zh').textContent.startsWith('第120句')")
    assert page.locator('#current-caption').count() == 1
    assert page.locator('#history-list').locator('article').count() == 0
    assert page.locator('#history-count').inner_text() == '120'
    assert page.locator('#current-zh').evaluate('el => parseFloat(getComputedStyle(el).fontSize)') >= 36
    stage_after = page.locator('#caption-stage').bounding_box()
    assert abs(stage_before['y'] - stage_after['y']) < 1
    assert abs(stage_before['height'] - stage_after['height']) < 1
    metrics = check_viewport(page)
    assert metrics['scrollY'] == 0
    assert metrics['documentHeight'] <= metrics['height'] + 1, metrics
    assert metrics['documentWidth'] <= metrics['width'], metrics
    # A delayed old translation must not replace the latest subtitle.
    routes[-1].send(json.dumps({"type": "translation", "id": 1, "text": "这是一条旧译文", "latency": 2}))
    page.wait_for_timeout(80)
    assert page.locator('#current-zh').inner_text().startswith('第120句')
    # Revisable English must not replace a completed Chinese subtitle or add
    # half-sentences to history. Text is rendered as text, never markup.
    routes[-1].send(json.dumps({"type": "preview", "text": "We are discussing <b>attention</b> and"}))
    page.locator('#live-preview').wait_for(state='visible')
    assert '<b>attention</b>' in page.locator('#live-preview').inner_text()
    assert page.locator('#live-preview b').count() == 0
    assert page.locator('#current-zh').inner_text().startswith('第120句')
    assert page.locator('#history-count').inner_text() == '120'
    assert page.locator('#stage-state').inner_text() == '正在收句'
    routes[-1].send(json.dumps({"type": "preview", "text": "Attention helps us understand the context. " * 50}))
    page.wait_for_function("document.getElementById('live-preview').textContent.length > 500")
    assert page.evaluate('document.documentElement.scrollHeight <= innerHeight + 1')
    routes[-1].send(json.dumps({"type": "preview", "text": ""}))
    page.locator('#live-preview').wait_for(state='hidden')
    page.get_by_role('button', name='放大字幕字号', exact=True).click()
    assert page.locator('#current-zh').evaluate('el => parseFloat(getComputedStyle(el).fontSize)') == 42
    page.get_by_role('button', name='显示英文原文', exact=True).click()
    assert not page.locator('#current-en').is_visible()
    page.get_by_role('button', name='显示英文原文', exact=True).click()
    page.get_by_role('button', name='专注模式', exact=False).click()
    assert not page.locator('#current-en').is_visible()
    page.get_by_role('button', name='退出专注', exact=False).click()
    page.screenshot(path=str(OUTPUT / 'stage-iphone-live.png'))
    page.get_by_role('button', name='历史记录', exact=False).click()
    assert page.locator('#history-dialog').is_visible()
    assert page.locator('.history-entry').count() == 120
    assert page.locator('.history-zh').first.inner_text().startswith('第120句')
    page.locator('#history-list').evaluate('el => {el.scrollTop = 300}')
    history_scroll = page.locator('#history-list').evaluate('el => el.scrollTop')
    send_caption(routes[-1], 121)
    page.wait_for_function("document.getElementById('current-zh').textContent.startsWith('第121句')")
    assert page.locator('#history-list').evaluate('el => el.scrollTop') == history_scroll
    with page.expect_download() as download:
        page.get_by_role('button', name='导出双语记录', exact=False).click()
    download.value.save_as(str(OUTPUT / 'stage-transcript.md'))
    saved = (OUTPUT / 'stage-transcript.md').read_text(encoding='utf-8-sig')
    assert 'Caption 1:' in saved and 'Caption 121:' in saved
    page.get_by_role('button', name='回到实时字幕', exact=True).click()
    assert page.locator('#current-zh').inner_text().startswith('第121句')
    page.get_by_role('button', name='打开设置', exact=True).click()
    assert page.get_by_role('link', name='Whisper base', exact=True).get_attribute('href') == 'https://github.com/openai/whisper'
    assert page.get_by_role('link', name='Helsinki-NLP/opus-mt-en-zh（MarianMT）', exact=True).get_attribute('href') == 'https://huggingface.co/Helsinki-NLP/opus-mt-en-zh'
    page.locator('#font-scale').evaluate("el => {el.value = 36; el.dispatchEvent(new Event('input', {bubbles:true}))}")
    page.get_by_role('switch', name='粒子与动态光效', exact=False).uncheck()
    assert page.locator('#particle-field').get_attribute('data-enabled') == 'false'
    page.get_by_role('switch', name='粒子与动态光效', exact=False).check()
    page.get_by_role('button', name='关闭设置', exact=True).click()
    layout_results = []
    for width, height in [(320, 568), (390, 844), (768, 1024), (1440, 900)]:
        page.set_viewport_size({"width": width, "height": height})
        send_caption(routes[-1], width, '这是很长的一句字幕，用来检查大字显示时仍然保持在同一个字幕区域。' * 3)
        page.wait_for_function("document.getElementById('current-zh').textContent.includes('这是很长')")
        metrics = check_viewport(page)
        assert metrics['documentWidth'] <= width and metrics['documentHeight'] <= height + 1, metrics
        control = page.locator('#start-stop').bounding_box()
        assert control['y'] >= 0 and control['y'] + control['height'] <= height + 1
        assert page.locator('#current-caption').count() == 1
        layout_results.append(metrics)
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role('button', name='结束听讲', exact=False).click()
    page.get_by_text('本次听讲已结束，可导出双语记录。刷新或关闭页面会清空记录。', exact=True).wait_for()
    assert errors == [], errors
    context.close()
    reduced = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion='reduce')
    reduced_page = reduced.new_page()
    reduced_page.goto(URL, wait_until='networkidle')
    assert reduced_page.locator('#particle-field').get_attribute('data-enabled') == 'false'
    reduced.close()
    browser.close()
    report = {"captions_in_one_stage": 120, "latest_replaces_in_place": True,
              "history_preserves_reading_position": True, "large_text": True,
              "particles_and_reduced_motion": True, "layouts": layout_results,
              "real_models": False, "page_errors": errors}
    (OUTPUT / 'stage-ui-check.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))
