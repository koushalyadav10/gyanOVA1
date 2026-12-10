import time
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    m_page = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, ignore_https_errors=True).new_page()
    m_page.goto("https://3-108-194-250.sslip.io", wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    mq_vis = m_page.evaluate("() => getComputedStyle(document.getElementById('mobileQuickUtilityBar')).display")
    print("Mobile quick bar display:", mq_vis)
    assert mq_vis == "flex"

    btns = m_page.locator("#mobileQuickUtilityBar .yt-mq-btn").all()
    print("Quick bar button count:", len(btns))
    for i, b in enumerate(btns):
        box = b.bounding_box()
        assert box["x"] >= 0 and (box["x"] + box["width"]) <= 390, f"Button {i} clipped: {box}"

    m_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_mobile_quick_icon_bar.png")
    print("Saved verified_mobile_quick_icon_bar.png")

    m_page.click("#mqBtnAnalytics")
    m_page.wait_for_selector("#heatmap30dGrid > div", timeout=10000)
    print("Analytics opened from mobile quick bar!")

    d_page = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True).new_page()
    d_page.goto("https://3-108-194-250.sslip.io", wait_until="domcontentloaded")
    d_page.wait_for_selector(".yt-card", timeout=15000)
    d_mq_vis = d_page.evaluate("() => getComputedStyle(document.getElementById('mobileQuickUtilityBar')).display")
    print("Desktop quick bar display (must be none):", d_mq_vis)
    assert d_mq_vis == "none"

    browser.close()
print("ALL MOBILE QUICK BAR CHECKS PASSED!")
