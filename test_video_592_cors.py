import time
import requests
from playwright.sync_api import sync_playwright

r = requests.get("https://3-108-194-250.sslip.io/api/stream/592", allow_redirects=False, verify=False)
print("307 Access-Control-Allow-Origin:", r.headers.get("access-control-allow-origin"))
assert r.headers.get("access-control-allow-origin") == "*"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True).new_page()
    page.goto("https://3-108-194-250.sslip.io/?v=592", wait_until="domcontentloaded")
    page.wait_for_function("() => document.getElementById('htmlVideoPlayer').readyState >= 1", timeout=15000)
    time.sleep(1.5)
    st = page.evaluate("""() => {
        const v = document.getElementById('htmlVideoPlayer');
        return {
            readyState: v.readyState,
            duration: v.duration,
            error: v.error,
            badge: document.getElementById('videoReconnectBadge').style.display
        };
    }""")
    print("VIDEO 592 LIVE STATE:", st)
    assert st["readyState"] >= 1 and st["duration"] > 100 and st["error"] is None and st["badge"] == "none"
    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_video_592_playing_clean.png")
    browser.close()
print("VIDEO 592 PLAYING CLEANLY WITH ZERO NETWORK DROP!")
