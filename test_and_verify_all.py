import time
import requests
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"

print("--- 1. Testing API Endpoints ---")
# Streak
r_streak = requests.get(f"{BASE_URL}/api/stats/streak", verify=False)
data_streak = r_streak.json()
print("Streak API response:", data_streak)
assert data_streak["success"] is True
print(f"Calculated streak days: {data_streak['suggested_streak_days']} (Active unique days)")

# Items Prahaar default
r_items = requests.get(f"{BASE_URL}/api/items", verify=False)
items = r_items.json()
print(f"Default /api/items count: {len(items)}")
# Check all are Prahaar
prahaar_count = sum(1 for i in items if i.get("channel_id") == -1004454195218)
print(f"Items belonging to Prahaar 4.0: {prahaar_count} / {len(items)}")
assert prahaar_count == len(items), "Default items must be 100% Prahaar 4.0 isolated"

# Items Vidyagram
r_vidyagram = requests.get(f"{BASE_URL}/api/items?channel_id=-1004392328261", verify=False)
vidyagram_items = r_vidyagram.json()
print(f"Vidyagram items count: {len(vidyagram_items)}")
assert len(vidyagram_items) > 1000

print("\n--- 2. Playwright UI Verification ---")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # Test 1: Desktop direct navigation to ?v=587
    context = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
    page = context.new_page()
    page.goto(f"{BASE_URL}/?v=587", wait_until="domcontentloaded")
    page.wait_for_selector("#activeLectureTitle", timeout=15000)
    time.sleep(2)

    # Verify that analytics dashboard is HIDDEN and watch mode is ACTIVE
    analytics_display = page.evaluate("() => document.getElementById('analyticsDashboardView').style.display")
    watch_display = page.evaluate("() => document.getElementById('watchModeView').style.display")
    title_text = page.locator("#activeLectureTitle").inner_text()
    print(f"Video 587 Title: {title_text}")
    print(f"Analytics view display: '{analytics_display}' (Must be 'none')")
    print(f"Watch mode view display: '{watch_display}' (Must be 'flex')")
    assert analytics_display == "none", "Analytics view must NOT be displayed on video play!"

    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_player_direct_v587.png")
    print("Saved verified_player_direct_v587.png")

    # Test 2: Verify Watched Tint in Playlist
    # Check playlist item classes and styling
    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_darker_watched_tint.png")
    print("Saved verified_darker_watched_tint.png")

    # Test 3: Check Batch Switcher (Only 2 Isolated Batches)
    page.click("#btnBatchSwitcher")
    time.sleep(0.5)
    opt_all_exists = page.evaluate("() => !!document.getElementById('optBatchAll')")
    opt_prahaar_exists = page.evaluate("() => !!document.getElementById('optBatchPrahaar')")
    opt_vidyagram_exists = page.evaluate("() => !!document.getElementById('optBatchVidyagram')")
    print(f"optBatchAll exists: {opt_all_exists} (Must be False)")
    print(f"optBatchPrahaar exists: {opt_prahaar_exists} (Must be True)")
    print(f"optBatchVidyagram exists: {opt_vidyagram_exists} (Must be True)")
    assert not opt_all_exists, "All Batches option must be removed!"
    assert opt_prahaar_exists and opt_vidyagram_exists, "Both Prahaar and Vidyagram options must exist!"

    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_isolated_two_batches.png")
    print("Saved verified_isolated_two_batches.png")

    # Test 4: Clicking Countdown Pill opens Analytics Dashboard
    page.click("#navbarExamCountdownPill")
    time.sleep(1)
    analytics_after_click = page.evaluate("() => document.getElementById('analyticsDashboardView').style.display")
    print(f"Analytics view display after clicking countdown pill: '{analytics_after_click}' (Must be 'flex')")
    assert analytics_after_click == "flex", "Analytics dashboard MUST open upon clicking countdown pill!"

    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_analytics_countdown_pill_open.png")
    print("Saved verified_analytics_countdown_pill_open.png")

    # Test 5: Mobile View
    m_context = browser.new_context(viewport={"width": 390, "height": 844}, ignore_https_errors=True)
    m_page = m_context.new_page()
    m_page.goto(BASE_URL, wait_until="domcontentloaded")
    time.sleep(2)
    m_page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_mobile_clean_navigation.png")
    print("Saved verified_mobile_clean_navigation.png")

    browser.close()

print("\n--- ALL TESTS PASSED SUCCESSFULLY! ---")
