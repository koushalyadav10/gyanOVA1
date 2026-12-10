import asyncio
import urllib.request
import ssl
from playwright.async_api import async_playwright

async def verify():
    ctx = ssl.create_default_context()
    test_ids = [541, 548, 557, 564, 749, 838, 2519, 2675, 2781, 2853, 542, 565]
    print("Testing pre-generated thumbnails on HTTPS...")
    for mid in test_ids:
        url = f"https://3-108-194-250.sslip.io/api/thumbnail/{mid}?v=5"
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
                sz = len(resp.read())
                ct = resp.headers.get('Content-Type')
                print(f"Thumbnail {mid}: Status {resp.status}, Content-Type: {ct}, Size: {sz} bytes")
                assert resp.status == 200
                assert "image/jpeg" in ct
                assert sz > 25000
        except Exception as e:
            print(f"Error for {mid}: {e}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1366, 'height': 768})
        page = await context.new_page()

        # 1. Home Feed
        print("Capturing Home Feed...")
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(4000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_live_home_feed.png")

        # 2. Chapters tab
        print("Capturing Chapters Tab...")
        await page.goto("https://3-108-194-250.sslip.io/?tab=chapters", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(4000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_live_chapters_tab.png")

        # 3. Algebra Watch Playlist (Screenshot 5 equivalent)
        print("Capturing Algebra Watch Playlist...")
        await page.goto("https://3-108-194-250.sslip.io/?v=838", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(4000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_live_algebra_playlist.png")

        # 4. Quadratic Equation Watch Playlist (Screenshot 6 equivalent)
        print("Capturing Quadratic Watch Playlist...")
        await page.goto("https://3-108-194-250.sslip.io/?v=2519", wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(4000)
        await page.screenshot(path="C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_live_quadratic_playlist.png")

        await browser.close()
        print("All live screenshots captured successfully!")

if __name__ == "__main__":
    asyncio.run(verify())
