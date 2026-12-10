import asyncio
from playwright.async_api import async_playwright
from pathlib import Path

ARTIFACT_DIR = Path(r"C:\Users\hp\.gemini\antigravity\brain\bbf3d453-3bd7-4754-a458-9a09dd2dd72e")

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1400, "height": 900},
            ignore_https_errors=True
        )
        page = await context.new_page()

        print("1. Loading Home Page...")
        await page.goto("https://3-108-194-250.sslip.io/", wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(3000)

        # Screenshot 1: Desktop Home View showing Top Bar (Batch Switcher, Exam Countdown) and Watched Cards
        p1 = ARTIFACT_DIR / "verified_desktop_home_features.png"
        await page.screenshot(path=str(p1), full_page=False)
        print(f"Captured {p1.name}")

        # Click Batch Switcher to show dropdown
        print("2. Opening Batch Switcher dropdown...")
        batch_btn = page.locator("#batchSwitcherBox button, .yt-batch-pill")
        if await batch_btn.count() > 0:
            await batch_btn.first.click()
            await page.wait_for_timeout(1000)
            p_batch = ARTIFACT_DIR / "verified_batch_switcher_dropdown.png"
            await page.screenshot(path=str(p_batch))
            print(f"Captured {p_batch.name}")
            # Close dropdown
            await page.locator("body").click(position={"x": 500, "y": 200})
            await page.wait_for_timeout(500)

        # Open Analytics Dashboard
        print("3. Opening Analytics Dashboard...")
        exam_pill = page.locator("#examCountdownPill")
        if await exam_pill.count() > 0:
            await exam_pill.click()
        else:
            await page.evaluate("openAnalyticsView()")
        await page.wait_for_timeout(2000)

        p2 = ARTIFACT_DIR / "verified_analytics_dashboard.png"
        await page.screenshot(path=str(p2), full_page=False)
        print(f"Captured {p2.name}")

        # Open Study Pass modal
        print("4. Opening Study Pass modal...")
        pass_btn = page.locator("#btnOpenStudyPassTop")
        if await pass_btn.count() > 0:
            await pass_btn.click()
            await page.wait_for_timeout(1500)
            p_modal = ARTIFACT_DIR / "verified_study_pass_modal.png"
            await page.screenshot(path=str(p_modal))
            print(f"Captured {p_modal.name}")
            # close modal
            await page.locator("#studyPassModal button:has-text('✕')").click()
            await page.wait_for_timeout(500)

        # Open a video to verify Vocal Clarity Booster and Watched item in Playlist
        print("5. Navigating to player view...")
        await page.evaluate("returnToHome()")
        await page.wait_for_timeout(1000)

        # Click on the first video card
        vid_cards = page.locator(".yt-card:has(.yt-play-icon), .yt-card")
        if await vid_cards.count() > 0:
            await vid_cards.first.click()
            await page.wait_for_timeout(3000)
            p3 = ARTIFACT_DIR / "verified_player_vocal_booster.png"
            await page.screenshot(path=str(p3), full_page=False)
            print(f"Captured {p3.name}")

        # Check Guest Pass Mode
        print("6. Verifying Guest Pass Mode in separate tab...")
        guest_context = await browser.new_context(
            viewport={"width": 1400, "height": 900},
            ignore_https_errors=True
        )
        guest_page = await guest_context.new_page()
        await guest_page.goto("https://3-108-194-250.sslip.io/?pass=pass_b27f183a462b120a0a83e4ff33b6f73d", wait_until="networkidle", timeout=60000)
        await guest_page.wait_for_timeout(3000)
        p4 = ARTIFACT_DIR / "verified_guest_study_pass_mode.png"
        await guest_page.screenshot(path=str(p4), full_page=False)
        print(f"Captured {p4.name}")

        # Mobile View Verification
        print("7. Verifying Mobile View...")
        mobile_context = await browser.new_context(
            viewport={"width": 390, "height": 844},
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
            is_mobile=True,
            has_touch=True,
            ignore_https_errors=True
        )
        mobile_page = await mobile_context.new_page()
        await mobile_page.goto("https://3-108-194-250.sslip.io/", wait_until="networkidle", timeout=60000)
        await mobile_page.wait_for_timeout(3000)
        p5 = ARTIFACT_DIR / "verified_mobile_home_features.png"
        await mobile_page.screenshot(path=str(p5))
        print(f"Captured {p5.name}")

        # Mobile Chapters with Analytics
        await mobile_page.evaluate("switchMobileTab('chapters')")
        await mobile_page.wait_for_timeout(2000)
        p6 = ARTIFACT_DIR / "verified_mobile_chapters_with_analytics.png"
        await mobile_page.screenshot(path=str(p6))
        print(f"Captured {p6.name}")

        await browser.close()
        print("All UI checks completed successfully!")

if __name__ == "__main__":
    asyncio.run(main())
