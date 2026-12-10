import asyncio
import json
import urllib.request
import ssl
from playwright.async_api import async_playwright

async def verify():
    # 1. Test HTTPS manifest and SW directly
    ctx = ssl.create_default_context()
    print("Testing HTTPS manifest...")
    req = urllib.request.urlopen("https://3-108-194-250.sslip.io/manifest.json", context=ctx, timeout=10)
    manifest = json.loads(req.read().decode())
    print("Manifest name:", manifest.get('name'))
    print("Manifest id:", manifest.get('id'))
    assert manifest.get('name') is not None

    print("Testing HTTPS service-worker...")
    req_sw = urllib.request.urlopen("https://3-108-194-250.sslip.io/service-worker.js", context=ctx, timeout=10)
    assert req_sw.status == 200
    print("Service Worker HTTP status:", req_sw.status)

    # 2. Test Playwright in Mobile Viewport
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={'width': 390, 'height': 844},
            user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
        )
        page = await context.new_page()
        print("Navigating to https://3-108-194-250.sslip.io/?v=541...")
        await page.goto("https://3-108-194-250.sslip.io/?v=541", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)

        # Check title and video element
        title = await page.title()
        print("Page title:", title)
        video = await page.query_selector("#htmlVideoPlayer")
        print("Video exists:", video is not None)

        # Check Install button
        btn_install = await page.query_selector("#btnInstallPwa")
        print("Install button in DOM:", btn_install is not None)

        # Take screenshot of secure HTTPS mobile watch view
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_https_pwa_mobile.png")
        print("HTTPS mobile screenshot saved!")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(verify())
