import asyncio
from playwright.async_api import async_playwright
from pathlib import Path

ARTIFACT_DIR = Path(r"C:\Users\hp\.gemini\antigravity\brain\bbf3d453-3bd7-4754-a458-9a09dd2dd72e")

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(3000)

        # Click on a watched video card (e.g. Digital Sum 01 or Orientation)
        watched_card = page.locator(".yt-card.watched")
        count = await watched_card.count()
        print(f"Found {count} watched cards on home feed")
        if count > 0:
            await watched_card.first.click()
            await page.wait_for_timeout(3000)

            # Scroll down or take screenshot of the playlist sidebar
            p = ARTIFACT_DIR / "verified_playlist_watched_green_tint.png"
            await page.screenshot(path=str(p))
            print(f"Captured {p.name}")

        await browser.close()

asyncio.run(main())
