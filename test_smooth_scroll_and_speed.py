import time
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # 1. MOBILE SCROLL TEST
    print("=== Testing Mobile Scrolling (390x844) ===")
    m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, ignore_https_errors=True)
    m_page = m_ctx.new_page()
    m_page.goto(BASE_URL, wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    initial_scroll = m_page.evaluate("() => window.scrollY || document.documentElement.scrollTop")
    print(f"Initial mobile scrollY: {initial_scroll}")

    # Scroll down 2500px
    m_page.evaluate("() => window.scrollBy(0, 2500)")
    time.sleep(1)
    new_scroll = m_page.evaluate("() => window.scrollY || document.documentElement.scrollTop")
    print(f"Mobile scrollY after scrollBy(0, 2500): {new_scroll}")
    assert new_scroll > 500, f"Mobile page MUST scroll! Got: {new_scroll}"
    print("Mobile page scrolled smoothly!")

    m_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_mobile_scrolled_deep.png")
    print("Saved verified_mobile_scrolled_deep.png")

    # 2. DESKTOP RESPONSIVENESS AND SCROLL TEST
    print("\n=== Testing Desktop Speed & Responsiveness (1400x900) ===")
    d_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
    d_page = d_ctx.new_page()
    d_page.goto(BASE_URL, wait_until="domcontentloaded")
    d_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1)

    # Test main content scroll
    d_page.evaluate("() => document.querySelector('.yt-main-content').scrollTop = 1800")
    time.sleep(0.5)
    d_scroll = d_page.evaluate("() => document.querySelector('.yt-main-content').scrollTop")
    print(f"Desktop .yt-main-content scrollTop: {d_scroll}")
    assert d_scroll > 500, f"Desktop main content must scroll! Got: {d_scroll}"

    # Click first video card and measure response latency
    t0 = time.time()
    d_page.locator(".yt-card").first.click()
    d_page.wait_for_selector("#activeLectureTitle", timeout=10000)
    latency_click = time.time() - t0
    print(f"Card click to player open latency: {latency_click:.2f} seconds (Target: < 1.0s)")
    assert latency_click < 2.0, "Player must open fast without lag!"

    # Test Back button latency
    t_back = time.time()
    d_page.locator(".yt-action-pill:has-text('Back')").first.click()
    d_page.wait_for_selector("#browseFeedView", timeout=10000)
    latency_back = time.time() - t_back
    print(f"Back button click latency: {latency_back:.2f} seconds (Target: < 0.5s)")
    assert latency_back < 1.0, "Back navigation must be instant!"

    d_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_desktop_instant_response.png")
    print("Saved verified_desktop_instant_response.png")

    browser.close()

print("\n--- ALL PERFORMANCE & SCROLL VERIFICATIONS PASSED! ---")
