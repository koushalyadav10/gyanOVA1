import asyncio
from playwright.async_api import async_playwright

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1366, 'height': 768})
        page = await context.new_page()

        print("Navigating to Algebra playlist...")
        await page.goto("https://3-108-194-250.sslip.io/?v=838", wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)

        # Scroll the playlist down to ensure all items load
        await page.evaluate("""() => {
            const pl = document.getElementById('chapterPlaylistList');
            if (pl) pl.scrollTop = pl.scrollHeight / 2;
        }""")
        await page.wait_for_timeout(2000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_accurate_algebra_playlist.png")
        print("Captured verified_accurate_algebra_playlist.png")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
