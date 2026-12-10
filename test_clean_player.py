import asyncio
from playwright.async_api import async_playwright

async def verify():
    async with async_playwright() as p:
        # Test mobile viewport first
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={'width': 390, 'height': 844},
            user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
        )
        page = await context.new_page()
        print("Loading mobile watch page...")
        await page.goto("http://3.108.194.250:8080/?v=541", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)

        # Check that bigPlayOverlay does not exist in DOM
        overlay = await page.query_selector("#bigPlayOverlay")
        center_zone = await page.query_selector("#centerTapZone")
        print(f"bigPlayOverlay exists: {overlay is not None}")
        print(f"centerTapZone exists: {center_zone is not None}")
        assert overlay is None, "Error: #bigPlayOverlay still exists!"
        assert center_zone is None, "Error: #centerTapZone still exists!"

        # Check video controls attribute
        video = await page.query_selector("#htmlVideoPlayer")
        has_controls = await video.get_attribute("controls")
        print(f"Video has native controls: {has_controls is not None}")

        # Take mobile screenshot
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_mobile_clean_player.png")
        print("Mobile screenshot saved.")

        # Test desktop viewport
        context_desktop = await browser.new_context(viewport={'width': 1366, 'height': 768})
        page_desktop = await context_desktop.new_page()
        print("Loading desktop watch page...")
        await page_desktop.goto("http://3.108.194.250:8080/?v=541", wait_until="domcontentloaded", timeout=45000)
        await page_desktop.wait_for_timeout(3000)

        # Check speed dropdown position
        speed_btn = await page_desktop.query_selector("#btnPlaybackSpeed")
        if speed_btn:
            await speed_btn.click()
            await page_desktop.wait_for_timeout(500)
            dropdown = await page_desktop.query_selector("#ytSpeedDropdown")
            is_active = await dropdown.evaluate("el => el.classList.contains('active')")
            print(f"Speed dropdown active: {is_active}")

        await page_desktop.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_desktop_clean_player.png")
        print("Desktop screenshot saved.")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(verify())
