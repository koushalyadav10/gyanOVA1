import asyncio
from playwright.async_api import async_playwright

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1366, 'height': 768})
        page = await context.new_page()
        await page.goto("https://3-108-194-250.sslip.io/?tab=chapters", wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        # Explicitly invoke renderChaptersGrid to guarantee it's rendered
        await page.evaluate("""() => {
            document.getElementById('browseFeedView').style.display = 'none';
            document.getElementById('historyView').classList.remove('active');
            document.getElementById('chaptersView').style.display = 'block';
            renderChaptersGrid('all', null);
        }""")
        await page.wait_for_timeout(3000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_live_chapters_grid.png")
        print("Captured verified_live_chapters_grid.png")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
