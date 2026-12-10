import asyncio
from playwright.async_api import async_playwright

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1366, 'height': 768})
        page = await context.new_page()

        # 1. Home
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/final_home.png")

        # 2. Algebra
        await page.goto("https://3-108-194-250.sslip.io/?v=838", wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/final_algebra.png")

        # 3. Chapters
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)
        await page.evaluate("""() => selectFaculty('Aditya Ranjan Sir', 'Mathematics')""")
        await page.wait_for_timeout(3000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/final_aditya_chapters.png")

        await browser.close()
        print("Final screenshots captured!")

if __name__ == "__main__":
    asyncio.run(run())
