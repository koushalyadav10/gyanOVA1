import asyncio
from playwright.async_api import async_playwright

ARTIFACTS_DIR = "C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e"

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        
        # 1. Desktop Test: Category chips sticky scroll test (matching user's screenshot URL)
        print("Testing Desktop sticky chips scroll...")
        ctx_desktop = await browser.new_context(viewport={'width': 1366, 'height': 768}, ignore_https_errors=True)
        page_desktop = await ctx_desktop.new_page()
        await page_desktop.goto("https://3-108-194-250.sslip.io/?chapters=Mathematics#", wait_until="networkidle")
        await page_desktop.wait_for_timeout(2000)

        # Scroll down in .yt-main-content (just like the user did in screenshots 2 & 3)
        await page_desktop.evaluate("""() => {
            const mc = document.querySelector('.yt-main-content');
            if (mc) mc.scrollTop = 320;
        }""")
        await page_desktop.wait_for_timeout(1500)
        await page_desktop.screenshot(path=f"{ARTIFACTS_DIR}/verified_desktop_chips_scrolled.png")
        print("Saved verified_desktop_chips_scrolled.png")

        # 2. Desktop Test: History-Sync View
        print("Testing Desktop History-Sync view...")
        await page_desktop.goto("https://3-108-194-250.sslip.io/?tab=sync-history", wait_until="networkidle")
        await page_desktop.wait_for_timeout(3000)
        await page_desktop.screenshot(path=f"{ARTIFACTS_DIR}/verified_desktop_sync_history.png")
        print("Saved verified_desktop_sync_history.png")

        # 3. Mobile Test: Viewport 390x844 (iPhone / Modern Android phone)
        print("Testing Mobile sticky chips scroll...")
        ctx_mobile = await browser.new_context(
            viewport={'width': 390, 'height': 844},
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.5 Mobile/15E148 Safari/604.1",
            is_mobile=True,
            has_touch=True,
            ignore_https_errors=True
        )
        page_mobile = await ctx_mobile.new_page()
        await page_mobile.goto("https://3-108-194-250.sslip.io/", wait_until="networkidle")
        await page_mobile.wait_for_timeout(2000)

        # Scroll down in .yt-main-content
        await page_mobile.evaluate("""() => {
            const mc = document.querySelector('.yt-main-content');
            if (mc) mc.scrollTop = 300;
        }""")
        await page_mobile.wait_for_timeout(1500)
        await page_mobile.screenshot(path=f"{ARTIFACTS_DIR}/verified_mobile_chips_scrolled.png")
        print("Saved verified_mobile_chips_scrolled.png")

        # 4. Mobile Test: History-Sync View
        print("Testing Mobile History-Sync view...")
        await page_mobile.goto("https://3-108-194-250.sslip.io/?tab=sync-history", wait_until="networkidle")
        await page_mobile.wait_for_timeout(3000)
        await page_mobile.screenshot(path=f"{ARTIFACTS_DIR}/verified_mobile_sync_history.png")
        print("Saved verified_mobile_sync_history.png")

        await browser.close()
        print("All verification screenshots successfully generated!")

if __name__ == "__main__":
    asyncio.run(main())
