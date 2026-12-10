import time
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # 1. Mobile Notification Outside-Tap + Back Button Test
    m_page = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, ignore_https_errors=True).new_page()
    m_page.goto("https://3-108-194-250.sslip.io", wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(0.8)

    # Open notification via mobile quick bar
    m_page.click("#mqBtnNotif")
    time.sleep(0.4)
    disp_open = m_page.evaluate("() => document.getElementById('notifDropdownMenu').style.display")
    assert disp_open == "flex", f"Notification should open, got {disp_open}"
    print("Notification opened on mobile: OK")

    # Tap outside (below the dropdown at y=650) -> should close!
    m_page.mouse.click(200, 650)
    time.sleep(0.4)
    disp_after_outside = m_page.evaluate("() => document.getElementById('notifDropdownMenu').style.display")
    assert disp_after_outside == "none", f"Notification should close on outside tap, got {disp_after_outside}"
    print("Notification closed on outside tap: OK")

    # Open again, then simulate phone Back button (go_back) -> should close!
    m_page.click("#mqBtnNotif")
    time.sleep(0.4)
    assert m_page.evaluate("() => document.getElementById('notifDropdownMenu').style.display") == "flex"
    m_page.go_back()
    time.sleep(0.4)
    disp_after_back = m_page.evaluate("() => document.getElementById('notifDropdownMenu').style.display")
    assert disp_after_back == "none", f"Notification should close on phone Back button, got {disp_after_back}"
    print("Notification closed on phone Back button: OK")

    # 2. Vocal Clarity + crossorigin="anonymous" Test on ?v=587
    d_page = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True).new_page()
    d_errors = []
    d_page.on("pageerror", lambda err: d_errors.append(str(err)))
    d_page.goto("https://3-108-194-250.sslip.io/?v=587", wait_until="domcontentloaded")
    d_page.wait_for_selector("#vocalBoosterBtn", timeout=15000)
    time.sleep(1.5)

    cors_attr = d_page.evaluate("() => document.getElementById('htmlVideoPlayer').getAttribute('crossorigin')")
    assert cors_attr == "anonymous", f"Expected crossorigin='anonymous', got {cors_attr}"
    print("Video player crossorigin='anonymous': OK")

    # Toggle Vocal Clarity ON -> OFF -> ON
    d_page.click("#vocalBoosterBtn")
    time.sleep(0.3)
    lbl_on = d_page.locator("#vocalBoosterLabel").inner_text()
    assert "ON" in lbl_on
    d_page.click("#vocalBoosterBtn")
    time.sleep(0.3)
    lbl_off = d_page.locator("#vocalBoosterLabel").inner_text()
    assert "OFF" in lbl_off
    print(f"Vocal Clarity toggle ON ({lbl_on}) -> OFF ({lbl_off}) cleanly with 0 errors: OK")
    assert len(d_errors) == 0, f"JS errors: {d_errors}"

    browser.close()

print("\n=== ALL NOTIFICATION & VOCAL CLARITY TESTS PASSED! ===")
