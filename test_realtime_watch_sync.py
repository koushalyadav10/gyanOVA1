import time
import requests
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"
PRAHAAR_CID = -1004454195218

print("=== 1. Persistence Test: Replay/Progress must NEVER downgrade 'watched' ===")
# Use Orientation video (537)
r0 = requests.get(f"{BASE_URL}/api/watch_states?channel_id={PRAHAAR_CID}", verify=False).json()
orig_537 = r0["states"].get("537") or r0["states"].get(537)
print("Before test, 537 state:", orig_537)

# Mark 537 as watched
requests.post(f"{BASE_URL}/api/watch_status/537?channel_id={PRAHAAR_CID}", json={"status": "watched"}, verify=False)
# Simulate 15s progress update (replay from start)
prog_res = requests.post(f"{BASE_URL}/api/watch/537", json={"progress_secs": 15, "duration_seconds": 3300}, verify=False).json()
print("After 15s progress update, 537 watch_status:", prog_res.get("watch_status"))
assert prog_res.get("watch_status") == "watched", "Watched status MUST NOT downgrade on replay!"

print("\n=== 2. Real-Time Phone -> Laptop Cross-Device Sync Test ===")
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    laptop = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True).new_page()
    laptop.goto(BASE_URL, wait_until="domcontentloaded")
    laptop.wait_for_selector("#yt-card-542", timeout=15000)

    # Check initial state of card 542 (01 - Digital Sum 01 PDF or another unwatched item, let's pick an unwatched card in first 24)
    test_id = laptop.evaluate("""() => {
        const cards = Array.from(document.querySelectorAll('.yt-card'));
        const unwatched = cards.find(c => !c.classList.contains('watched'));
        return unwatched ? unwatched.id.replace('yt-card-', '') : null;
    }""")
    print("Picked unwatched card ID on laptop:", test_id)
    assert test_id is not None

    # Simulate PHONE marking that item as watched
    requests.post(f"{BASE_URL}/api/watch_status/{test_id}?channel_id={PRAHAAR_CID}", json={"status": "watched"}, verify=False)

    # Wait up to 8 seconds on laptop WITHOUT refreshing or focusing
    synced_watched = False
    for _ in range(16):
        time.sleep(0.5)
        has_cls = laptop.evaluate(f"() => document.getElementById('yt-card-{test_id}').classList.contains('watched')")
        if has_cls:
            synced_watched = True
            break

    badge_text = laptop.evaluate(f"() => document.querySelector('#yt-card-{test_id} .yt-watched-badge')?.textContent || ''")
    print(f"Laptop real-time auto-updated to WATCHED: {synced_watched} | Badge: '{badge_text}'")
    assert synced_watched and "Watched" in badge_text, "Laptop did not update in real time!"

    # Now simulate PHONE unmarking it back to unwatched (restores clean state too!)
    requests.post(f"{BASE_URL}/api/watch_status/{test_id}?channel_id={PRAHAAR_CID}", json={"status": "unwatched"}, verify=False)
    synced_unwatched = False
    for _ in range(16):
        time.sleep(0.5)
        has_cls = laptop.evaluate(f"() => document.getElementById('yt-card-{test_id}').classList.contains('watched')")
        if not has_cls:
            synced_unwatched = True
            break

    print(f"Laptop real-time auto-updated back to UNWATCHED: {synced_unwatched}")
    assert synced_unwatched, "Laptop did not unmark in real time!"

    browser.close()

print("\n=== ALL REAL-TIME SYNC & PERSISTENCE TESTS PASSED! ===")
