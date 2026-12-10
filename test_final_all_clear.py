import time
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # 1. Laptop History Tab after Video Play
    d_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
    d_page = d_ctx.new_page()
    d_errors = []
    d_page.on("pageerror", lambda err: d_errors.append(f"PAGEERROR: {err}"))

    # First open a video (which sets historyView display=none), then click History in sidebar!
    d_page.goto(f"{BASE_URL}/?v=587", wait_until="domcontentloaded")
    d_page.wait_for_selector("#activeLectureTitle", timeout=15000)
    time.sleep(0.5)
    d_page.locator(".yt-sidebar .yt-nav-item:has-text('History')").first.click()
    d_page.wait_for_selector(".yt-history-item", timeout=15000)
    time.sleep(0.5)

    hist_count = d_page.locator(".yt-history-item").count()
    hist_disp = d_page.evaluate("() => getComputedStyle(document.getElementById('historyView')).display")
    print(f"Laptop History Tab OK: display={hist_disp}, items={hist_count}")
    assert hist_disp == "flex" and hist_count > 0
    d_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_laptop_history_fixed.png")

    # 2. Mobile SSC Countdown Pill Visibility & Click + Scroll
    m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, ignore_https_errors=True)
    m_page = m_ctx.new_page()
    m_errors = []
    m_page.on("pageerror", lambda err: m_errors.append(f"PAGEERROR: {err}"))

    m_page.goto(BASE_URL, wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    pill_box = m_page.locator("#navbarExamCountdownPill").bounding_box()
    print(f"Mobile SSC Countdown Pill bounding box: {pill_box}")
    assert pill_box is not None and pill_box["x"] >= 0 and (pill_box["x"] + pill_box["width"]) <= 390, f"Pill clipped off mobile screen: {pill_box}"
    m_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_mobile_ssc_pill_visible.png")

    # Tap SSC pill on mobile -> Analytics opens!
    m_page.locator("#navbarExamCountdownPill").click()
    m_page.wait_for_selector("#heatmap30dGrid > div", timeout=10000)
    ana_disp = m_page.evaluate("() => document.getElementById('analyticsDashboardView').style.display")
    print(f"Mobile Analytics opened on SSC pill tap: {ana_disp}")
    assert ana_disp == "flex"

    assert len(d_errors) == 0 and len(m_errors) == 0, f"Errors: {d_errors + m_errors}"
    browser.close()

print("\n=== ALL FINAL CHECKS PASSED WITH ZERO ERRORS! ===")
