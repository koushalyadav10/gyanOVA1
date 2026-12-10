import time
from playwright.sync_api import sync_playwright

BASE_URL = "https://3-108-194-250.sslip.io"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    # 1. Test Mobile with REAL touch/wheel + console/network diagnostics
    print("=== 1. Mobile Touch & Diagnostic Test ===")
    m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, ignore_https_errors=True)
    m_page = m_ctx.new_page()

    errors = []
    m_page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
    m_page.on("console", lambda msg: errors.append(f"CONSOLE {msg.type}: {msg.text}") if msg.type == "error" else None)

    t0 = time.time()
    m_page.goto(BASE_URL, wait_until="domcontentloaded")
    m_page.wait_for_selector(".yt-card", timeout=15000)
    print(f"Mobile initial load to first card: {time.time() - t0:.2f}s")
    time.sleep(1.5)

    card_count = m_page.locator(".yt-card").count()
    print(f"Total .yt-card elements in DOM: {card_count}")

    # Check computed overflow & heights on html, body, .yt-app-layout, .yt-main-content
    layout_info = m_page.evaluate("""() => {
        const html = document.documentElement;
        const body = document.body;
        const app = document.querySelector('.yt-app-layout');
        const main = document.querySelector('.yt-main-content');
        const cs = (el) => el ? {
            overflowX: getComputedStyle(el).overflowX,
            overflowY: getComputedStyle(el).overflowY,
            height: getComputedStyle(el).height,
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
            scrollTop: el.scrollTop
        } : null;
        return {
            html: cs(html),
            body: cs(body),
            app: cs(app),
            main: cs(main),
            innerHeight: window.innerHeight
        };
    }""")
    print("Mobile Layout Info:", layout_info)

    # Test REAL mouse wheel / touch swipe scroll
    m_page.mouse.move(200, 400)
    m_page.mouse.wheel(0, 600)
    time.sleep(0.5)
    after_wheel = m_page.evaluate("() => ({ winY: window.scrollY, bodyTop: document.body.scrollTop, htmlTop: document.documentElement.scrollTop, mainTop: document.querySelector('.yt-main-content').scrollTop })")
    print("Mobile scroll after mouse.wheel(0, 600):", after_wheel)

    print("Mobile Console/Page Errors:", errors[:10])

    # 2. Test Desktop with REAL mouse.wheel
    print("\n=== 2. Desktop Wheel & Diagnostic Test ===")
    d_ctx = browser.new_context(viewport={"width": 1400, "height": 900}, ignore_https_errors=True)
    d_page = d_ctx.new_page()
    d_errors = []
    d_page.on("pageerror", lambda err: d_errors.append(f"PAGEERROR: {err}"))
    d_page.goto(BASE_URL, wait_until="domcontentloaded")
    d_page.wait_for_selector(".yt-card", timeout=15000)
    time.sleep(1.5)

    d_page.mouse.move(700, 500)
    d_page.mouse.wheel(0, 800)
    time.sleep(0.5)
    d_after_wheel = d_page.evaluate("() => ({ winY: window.scrollY, mainTop: document.querySelector('.yt-main-content').scrollTop })")
    print("Desktop scroll after mouse.wheel(0, 800):", d_after_wheel)
    print("Desktop Console/Page Errors:", d_errors[:10])

    browser.close()
