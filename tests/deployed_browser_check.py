"""Public HTTPS and anonymous real-model browser check."""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        channel="msedge", headless=True,
        args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
              f"--use-file-for-fake-audio-capture={root / 'outputs' / 'english-smoke.wav'}"],
    )
    context = browser.new_context(viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True, accept_downloads=True)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    response = page.goto("https://8.141.89.147/", wait_until="networkidle")
    assert response.status == 200
    assert page.evaluate("window.isSecureContext")
    page.get_by_text("服务已就绪", exact=True).wait_for(timeout=10000)
    assert page.locator('input[type="password"]').count() == 0
    assert page.locator('#access-token').count() == 0
    assert page.locator('#particle-field').count() == 1
    page.get_by_role('button', name='打开设置', exact=True).click()
    assert page.get_by_role('link', name='Whisper base', exact=True).is_visible()
    assert page.get_by_role('link', name='Helsinki-NLP/opus-mt-en-zh（MarianMT）', exact=True).is_visible()
    page.get_by_role('button', name='关闭设置', exact=True).click()
    page.get_by_role("button", name="开始听讲", exact=False).click()
    page.get_by_text("正在聆听", exact=True).wait_for(timeout=15000)
    page.locator(".caption-zh:not(.pending):not(.failed)").first.wait_for(timeout=25000)
    source = page.locator(".caption-en").first.inner_text()
    translation = page.locator(".caption-zh").first.inner_text()
    assert "neural" in source.lower() or "attention" in source.lower(), source
    assert any("\u4e00" <= c <= "\u9fff" for c in translation), translation
    assert page.locator('#current-caption').count() == 1
    assert page.locator('#current-zh').evaluate('el => parseFloat(getComputedStyle(el).fontSize)') >= 36
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1 && scrollY === 0")
    page.screenshot(path=str(root / "outputs" / "deployed-iphone-live.png"), full_page=True)
    page.get_by_role("button", name="结束听讲", exact=False).click()
    page.get_by_text("本次听讲已结束，可导出双语记录。刷新或关闭页面会清空记录。", exact=True).wait_for(timeout=25000)
    assert errors == [], errors
    report = {"url": "https://8.141.89.147/", "trusted_https": True,
              "secure_context": True, "real_models": True, "anonymous_access": True,
              "fixed_caption_stage": True, "large_default_text": True,
              "input": "synthetic English played into fake browser microphone",
              "browser": "Edge/Chromium at 390x844, not physical iPhone",
              "source": source, "translation": translation, "page_errors": errors}
    (root / "outputs" / "deployed-browser-check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True))
    browser.close()
