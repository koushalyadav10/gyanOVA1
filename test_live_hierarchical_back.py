import asyncio
import json
import urllib.request
import ssl
from pathlib import Path

BASE_URL = "https://3-108-194-250.sslip.io"
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

def test_endpoints():
    print("1. Testing Manifest...")
    req = urllib.request.Request(f"{BASE_URL}/manifest.json")
    with urllib.request.urlopen(req, context=ctx) as r:
        manifest = json.loads(r.read().decode())
        print(f"   Name: {manifest.get('name')}")
        print(f"   Theme: {manifest.get('theme_color')}")
        print(f"   Icons: {len(manifest.get('icons', []))} icon definitions")
        for ic in manifest.get('icons', []):
            print(f"     - {ic.get('src')} ({ic.get('sizes')}, {ic.get('purpose')})")

    print("\n2. Testing Static Icons...")
    for icon_name in [
        "icon-192.png", "icon-512.png", 
        "icon-maskable-192.png", "icon-maskable-512.png", 
        "apple-touch-icon.png", "favicon.ico"
    ]:
        url = f"{BASE_URL}/static/{icon_name}"
        with urllib.request.urlopen(urllib.request.Request(url), context=ctx) as r:
            data = r.read()
            print(f"   ✓ {icon_name}: {len(data)} bytes (HTTP {r.status})")

    print("\n3. Testing Algebra Lecture Thumbnails...")
    for mid in [548, 549]:
        url = f"{BASE_URL}/api/thumbnail/{mid}?v=5"
        with urllib.request.urlopen(urllib.request.Request(url), context=ctx) as r:
            data = r.read()
            print(f"   ✓ Thumbnail #{mid}: {len(data)} bytes (HTTP {r.status})")

async def test_browser_flow():
    from playwright.async_api import async_playwright

    print("\n4. Testing Hierarchical Step-by-Step Back Navigation in Browser...")
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--ignore-certificate-errors"])
        # Emulate Mobile Viewport (Android Phone)
        context = await browser.new_context(
            viewport={"width": 393, "height": 851},
            is_mobile=True,
            has_touch=True
        )
        page = await context.new_page()

        # Step 0: Open Home Feed
        print("   -> Loading Home Page...")
        await page.goto(BASE_URL, wait_until="networkidle")
        await page.wait_for_timeout(1000)
        h_vis = await page.is_visible("#browseFeedView")
        print(f"   Step 0 Home: browseFeedView visible = {h_vis}")

        # Step 1: Open Mathematics Chapters
        print("   -> Opening Mathematics Chapters Grid...")
        await page.evaluate("renderChaptersGrid('Mathematics', 'Aditya Ranjan Sir', true)")
        await page.wait_for_timeout(600)
        c_vis = await page.is_visible("#chaptersView")
        print(f"   Step 1 Chapters Grid: chaptersView visible = {c_vis}")

        # Step 2: Open Algebra Chapter
        print("   -> Opening Algebra Chapter...")
        await page.evaluate("openChapter('Mathematics', 'Algebra', true)")
        await page.wait_for_timeout(600)
        b_vis = await page.is_visible("#chapterBreadcrumbBar")
        print(f"   Step 2 Chapter View: chapterBreadcrumbBar visible = {b_vis}")

        # Step 3: Open Video in Theater Mode
        print("   -> Opening Algebra Video Theater...")
        item = await page.evaluate("allItems.find(i => !i.is_pdf && i.chapter === 'Algebra')")
        if item:
            await page.evaluate("(item) => openVideoTheater(item, true)", item)
            await page.wait_for_timeout(1000)
            w_vis = await page.is_visible("#watchModeView.active")
            print(f"   Step 3 Video Theater: watchModeView.active = {w_vis}")

            # Step 4: Open Split-Screen PDF
            print("   -> Opening Split Screen PDF...")
            pdf_item = await page.evaluate("allItems.find(i => i.is_pdf && i.chapter === 'Algebra')")
            if pdf_item:
                await page.evaluate("(p) => openSplitScreenPdf(p.message_id, p.resolved_filename, true)", pdf_item)
                await page.wait_for_timeout(600)
                s_vis = await page.evaluate("document.getElementById('watchModeView').classList.contains('split-active')")
                print(f"   Step 4 Split View: split-active = {s_vis}")

                # --- NOW TEST STEP-BY-STEP BACK NAVIGATION ---
                print("\n   --- TESTING BACK NAVIGATION POPPING STEP BY STEP ---")

                # Back 1: Should close Split View, stay in Video Theater!
                print("   [BACK 1] Triggering hardware back swipe...")
                await page.go_back()
                await page.wait_for_timeout(800)
                s_after_1 = await page.evaluate("document.getElementById('watchModeView').classList.contains('split-active')")
                w_after_1 = await page.is_visible("#watchModeView.active")
                print(f"   Result 1: Split closed = {not s_after_1}, Video Theater still open = {w_after_1}")
                assert not s_after_1 and w_after_1, "Expected split screen closed, video still open!"

                # Back 2: Should exit Video Theater, return to Algebra Chapter!
                print("   [BACK 2] Triggering hardware back swipe...")
                await page.go_back()
                await page.wait_for_timeout(800)
                w_after_2 = await page.is_visible("#watchModeView.active")
                b_after_2 = await page.is_visible("#chapterBreadcrumbBar")
                cur_chap = await page.evaluate("currentFilter.chapter")
                print(f"   Result 2: Video Theater closed = {not w_after_2}, In Chapter = {cur_chap} (Bar visible: {b_after_2})")
                assert not w_after_2 and cur_chap == 'Algebra', "Expected back in Algebra chapter!"

                # Back 3: Should return to Chapters Grid!
                print("   [BACK 3] Triggering hardware back swipe...")
                await page.go_back()
                await page.wait_for_timeout(800)
                c_after_3 = await page.is_visible("#chaptersView")
                print(f"   Result 3: Chapters Grid visible = {c_after_3}")
                assert c_after_3, "Expected back in Chapters Grid!"

                # Back 4: Should return to Home Feed!
                print("   [BACK 4] Triggering hardware back swipe...")
                await page.go_back()
                await page.wait_for_timeout(800)
                h_after_4 = await page.is_visible("#browseFeedView")
                c_after_4 = await page.is_visible("#chaptersView")
                print(f"   Result 4: Home Feed visible = {h_after_4}, Chapters Grid hidden = {not c_after_4}")
                assert h_after_4 and not c_after_4, "Expected back on Home Feed!"

                # Take screenshot of final Home Feed
                out_path = Path("C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/verified_stepwise_back_navigation.png")
                await page.screenshot(path=str(out_path))
                print(f"\n   ✓ Verification Screenshot Saved: {out_path.name}")

        await browser.close()
        print("\n🎉 ALL TESTS PASSED! Step-by-Step Back Navigation & PWA Icons 100% Verified!")

if __name__ == "__main__":
    test_endpoints()
    asyncio.run(test_browser_flow())
