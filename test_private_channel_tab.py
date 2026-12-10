import time, requests
from playwright.sync_api import sync_playwright

r = requests.get("https://3-108-194-250.sslip.io/api/vault/history", verify=False).json()
print("Vault History API:", r["channel_title"], "| Cloned:", r["cloned_count"], "/", r["s3_ready_count"], f"({r['pct_of_s3']}% of S3,", f"{r['pct_of_batch']}% of batch)")
assert r["status"] == "success"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True).new_page()
    page.goto("https://3-108-194-250.sslip.io/?tab=sync-history", wait_until="domcontentloaded")
    page.wait_for_selector("#tabSyncModePrivate", timeout=15000)
    page.click("#tabSyncModePrivate")
    page.wait_for_selector("text=Private Telegram Channel Mirror", timeout=10000)
    time.sleep(0.6)
    page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_private_channel_tab.png")
    print("Saved verified_private_channel_tab.png")
    browser.close()
