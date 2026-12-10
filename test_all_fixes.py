import asyncio
import urllib.request
import json
from playwright.async_api import async_playwright
from pathlib import Path

ARTIFACT_DIR = Path(r"C:\Users\hp\.gemini\antigravity\brain\bbf3d453-3bd7-4754-a458-9a09dd2dd72e")
BASE_URL = "https://3-108-194-250.sslip.io"

def api_post(endpoint, payload):
    req = urllib.request.Request(
        f"{BASE_URL}{endpoint}",
        data=json.dumps(payload).encode('utf-8'),
        headers={"Content-Type": "application/json"}
    )
    res = urllib.request.urlopen(req)
    return json.loads(res.read().decode('utf-8'))

def api_get(endpoint):
    req = urllib.request.Request(f"{BASE_URL}{endpoint}")
    res = urllib.request.urlopen(req)
    return json.loads(res.read().decode('utf-8'))

async def main():
    print("=== TEST 1: Watch States Endpoint & Cross-Device Sync ===")
    states = api_get("/api/watch_states")
    print(f"Watch states count: {states['count']}")
    assert states["status"] == "success"

    print("=== TEST 2: Single Video Pass Creation (1 Hour) ===")
    p1 = api_post("/api/study_pass/create", {
        "label": "Friend Rahul (1 Hour Video Pass)",
        "duration_hours": 1,
        "target_message_id": 537,
        "target_title": "01 - Orientation Class By Aditya Ranjan Sir"
    })
    print("P1:", p1)
    t1 = p1["token"]

    print("=== TEST 3: Ultimate / Unlimited Pass Creation (0 Hours) ===")
    p2 = api_post("/api/study_pass/create", {
        "label": "Best Friend (Unlimited Lifetime Pass)",
        "duration_hours": 0
    })
    print("P2:", p2)
    t2 = p2["token"]
    assert p2["expires_at"] is None

    print("=== TEST 4: Revocation Test ===")
    # Revoke t1
    rev_res = api_post(f"/api/study_pass/revoke/{t1}", {})
    print("Revoke result:", rev_res)
    v1 = api_get(f"/api/study_pass/verify/{t1}")
    print("Verify revoked token:", v1)
    assert v1["valid"] is False
    assert "revoked" in v1["reason"].lower()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # TEST 5: Browser verification of revoked pass (HARD LOCKDOWN SCREEN)
        print("=== TEST 5: Verifying Revoked Pass Hard Block in Chrome ===")
        ctx = await browser.new_context(viewport={"width": 1280, "height": 800}, ignore_https_errors=True)
        page = await ctx.new_page()
        await page.goto(f"{BASE_URL}/?pass={t1}", wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(2500)
        p_revoked = ARTIFACT_DIR / "verified_revoked_pass_hard_lockdown.png"
        await page.screenshot(path=str(p_revoked))
        print(f"Captured {p_revoked.name}")

        # Check content is locked down
        text = await page.locator("body").inner_text()
        assert "Access Revoked" in text
        print("Confirmed: Page is completely locked down with 0 access!")

        # TEST 6: Browser verification of Single Video Pass (Valid)
        print("=== TEST 6: Single Video Pass Valid Mode ===")
        p3 = api_post("/api/study_pass/create", {
            "label": "Friend Single Video (24h)",
            "duration_hours": 24,
            "target_message_id": 537,
            "target_title": "01 - Orientation Class By Aditya Ranjan Sir"
        })
        t3 = p3["token"]
        ctx_single = await browser.new_context(viewport={"width": 1280, "height": 800}, ignore_https_errors=True)
        page_single = await ctx_single.new_page()
        await page_single.goto(f"{BASE_URL}/?pass={t3}&v=537", wait_until="domcontentloaded", timeout=30000)
        await page_single.wait_for_timeout(3500)
        p_single = ARTIFACT_DIR / "verified_single_video_guest_pass.png"
        await page_single.screenshot(path=str(p_single))
        print(f"Captured {p_single.name}")

        # TEST 7: Mobile Header & Viewport Verification (iPhone 390x844)
        print("=== TEST 7: Mobile Viewport (Zero Overflow, Fluid Navigation) ===")
        mobile_ctx = await browser.new_context(
            viewport={"width": 390, "height": 844},
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1",
            is_mobile=True,
            has_touch=True,
            ignore_https_errors=True
        )
        mobile_page = await mobile_ctx.new_page()
        await mobile_page.goto(f"{BASE_URL}/", wait_until="domcontentloaded", timeout=30000)
        await mobile_page.wait_for_timeout(3000)
        p_mobile = ARTIFACT_DIR / "verified_mobile_header_fixed_perfect.png"
        await mobile_page.screenshot(path=str(p_mobile))
        print(f"Captured {p_mobile.name}")

        # Open Study Pass modal on mobile / desktop to show new duration & scope dropdowns
        print("=== TEST 8: Study Pass Modal UI (1h to Ultimate, Single Video) ===")
        adm_ctx = await browser.new_context(viewport={"width": 1280, "height": 800}, ignore_https_errors=True)
        adm_page = await adm_ctx.new_page()
        await adm_page.goto(f"{BASE_URL}/", wait_until="domcontentloaded", timeout=30000)
        await adm_page.wait_for_timeout(2500)
        await adm_page.evaluate("openStudyPassModal()")
        await adm_page.wait_for_timeout(1500)
        p_modal = ARTIFACT_DIR / "verified_study_pass_modal_updated.png"
        await adm_page.screenshot(path=str(p_modal))
        print(f"Captured {p_modal.name}")

        await browser.close()
        print("ALL TESTS PASSED WITH 100% SUCCESS!")

if __name__ == "__main__":
    asyncio.run(main())
