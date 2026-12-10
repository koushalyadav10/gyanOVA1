import time
import requests
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"

print("=== 1. API Verification ===")
sw_res = requests.get(f"{BASE_URL}/service-worker.js", verify=False)
assert sw_res.status_code == 200 and "prahaar-shell-v6" in sw_res.text, "Service worker v6 must be live!"
print("Service worker v6: OK")

warm_res = requests.get(f"{BASE_URL}/api/stream/warm_url/587", verify=False)
assert warm_res.status_code == 200, "warm_url endpoint failed"
print("Next-lecture warm_url(587):", warm_res.json())

ana_res = requests.get(f"{BASE_URL}/api/analytics/summary?channel_id=-1004454195218", verify=False)
ana_data = ana_res.json()
assert ana_data["status"] == "success"
assert len(ana_data.get("heatmap_30d", [])) == 30, "30-day heatmap must have 30 entries"
assert "chapter_backlog" in ana_data and len(ana_data["chapter_backlog"]) > 0
assert "quiz_summary" in ana_data
assert "pace_status" in ana_data
print(f"Analytics API OK | Pace: {ana_data['pace_status']['label']} | Heatmap days: {len(ana_data['heatmap_30d'])}")

print("\n=== 2. Playwright UI & Smoothness Verification ===")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # Desktop test
    d_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
    d_page = d_ctx.new_page()
    d_errors = []
    d_page.on("pageerror", lambda err: d_errors.append(f"PAGEERROR: {err}"))

    d_page.goto(BASE_URL, wait_until="domcontentloaded")
    d_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    # Desktop wheel scroll
    d_page.mouse.move(700, 500)
    d_page.mouse.wheel(0, 700)
    time.sleep(0.4)
    d_scroll = d_page.evaluate("() => document.querySelector('.yt-main-content').scrollTop")
    assert d_scroll > 400, f"Desktop scroll failed: {d_scroll}"
    print(f"Desktop wheel scroll OK: {d_scroll}px")

    # Click SSC countdown pill -> Open Pro Analytics
    d_page.click("#navbarExamCountdownPill")
    d_page.wait_for_selector("#heatmap30dGrid > div", timeout=10000)
    time.sleep(0.8)

    hm_count = d_page.locator("#heatmap30dGrid > div").count()
    ring_count = d_page.locator("#subjectProgressBarsContainer svg").count()
    assert hm_count == 30, f"Expected 30 heatmap squares, got {hm_count}"
    assert ring_count > 0, "Expected SVG circular rings"
    print(f"Analytics UI OK: {ring_count} circular subject rings, {hm_count} heatmap squares")

    # Click first subject ring to expand Chapter Backlog
    d_page.locator("#subjectProgressBarsContainer > div").first.click()
    d_page.wait_for_selector("#chapterBacklogPanel", state="visible", timeout=5000)
    time.sleep(0.4)
    d_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_pro_analytics_dashboard.png")
    print("Saved verified_pro_analytics_dashboard.png")

    # Verify direct ?v=587 still opens video player cleanly without analytics
    d_page.goto(f"{BASE_URL}/?v=587", wait_until="domcontentloaded")
    d_page.wait_for_selector("#activeLectureTitle", timeout=15000)
    time.sleep(0.8)
    ana_disp = d_page.evaluate("() => document.getElementById('analyticsDashboardView').style.display")
    assert ana_disp == "none", "Analytics must stay hidden on video playback!"
    print("Direct ?v=587 opens video player cleanly (analytics hidden): OK")
    assert len(d_errors) == 0, f"Desktop JS errors: {d_errors}"

    # Mobile wheel scroll + zero errors check
    m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, ignore_https_errors=True)
    m_page = m_ctx.new_page()
    m_errors = []
    m_page.on("pageerror", lambda err: m_errors.append(f"PAGEERROR: {err}"))

    m_page.goto(BASE_URL, wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    m_page.mouse.move(200, 400)
    m_page.mouse.wheel(0, 600)
    time.sleep(0.4)
    m_scroll = m_page.evaluate("() => window.scrollY")
    assert m_scroll > 300, f"Mobile scroll failed: {m_scroll}"
    print(f"Mobile wheel scroll OK: {m_scroll}px | Mobile JS errors: {len(m_errors)}")
    assert len(m_errors) == 0, f"Mobile JS errors: {m_errors}"

    browser.close()

print("\n=== ALL SMOOTHNESS & PRO ANALYTICS TESTS PASSED WITH ZERO ERRORS! ===")
