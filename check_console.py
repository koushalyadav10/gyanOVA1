import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(ignore_https_errors=True)
        page.on("console", lambda msg: print(f"CONSOLE: [{msg.type}] {msg.text}"))
        page.on("pageerror", lambda exc: print(f"PAGE ERROR: {exc}"))
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(3000)
        await browser.close()

asyncio.run(main())
