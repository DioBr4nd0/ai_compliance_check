import os
import json
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


COOKIE_FILE = "cookies.json"


def _extract_clean_text(html: str) -> str:
    """Parse HTML, remove noise, return visible text."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "meta", "svg", "path",
                     "nav", "footer", "header", "iframe", "img"]):
        tag.extract()
    return soup.get_text(separator="\n", strip=True)


def _is_garbage(text: str) -> bool:
    """Detect JS shells, error pages, bot blocks."""
    if len(text) < 500:
        return True
    bad = [
        "enable javascript", "please wait", "loading...",
        "unexpected error", "access denied", "captcha",
        "verify you are human", "something isn't right",
    ]
    lower = text.lower()
    return any(phrase in lower for phrase in bad)


async def _fetch_with_curl(url: str) -> str:
    """Fast TLS-impersonation fetch — no browser needed."""
    print(f"[SCRAPER] Trying fast HTTP (curl_cffi): {url}")
    async with AsyncSession(impersonate="chrome") as session:
        response = await session.get(url, timeout=15)
        print(f"[SCRAPER] HTTP status: {response.status_code}")
        return response.text


async def _fetch_with_playwright(url: str) -> str:
    """Headless Chromium with stealth + cookie persistence."""
    print(f"[SCRAPER] Launching Playwright stealth browser: {url}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
        )

        # Load saved cookies
        if os.path.exists(COOKIE_FILE):
            with open(COOKIE_FILE, "r") as f:
                cookies = json.load(f)
                await context.add_cookies(cookies)
                print(f"[SCRAPER] Loaded saved cookies")

        # Stealth patches
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', {
                get: () => [
                    { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                    { name: 'Native Client', filename: 'internal-nacl-plugin' }
                ]
            });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
            const getParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = function(parameter) {
                if (parameter === 37445) return 'Intel Inc.';
                if (parameter === 37446) return 'Intel Iris OpenGL Engine';
                return getParameter.call(this, parameter);
            };
        """)

        page = await context.new_page()

        try:
            await page.goto(url, wait_until="networkidle", timeout=20000)
        except PlaywrightTimeoutError:
            print(f"[SCRAPER] Playwright timeout, grabbing current DOM anyway")

        # Save cookies for next time
        cookies = await context.cookies()
        with open(COOKIE_FILE, "w") as f:
            json.dump(cookies, f)
        print(f"[SCRAPER] Saved cookies")

        html = await page.content()
        await browser.close()
        return html


async def scrape_page(url: str) -> str:
    """
    Smart scraper: tries fast HTTP first, falls back to Playwright.
    Returns cleaned visible text.
    """
    print(f"\n[SCRAPER] {'='*50}")
    print(f"[SCRAPER] Scraping: {url}")

    # ── Attempt 1: Fast HTTP with TLS impersonation ─────────────────────
    try:
        html = await _fetch_with_curl(url)
        text = _extract_clean_text(html)

        if not _is_garbage(text):
            print(f"[SCRAPER] ✓ Fast HTTP worked: {len(text)} chars")
            _print_preview(text)
            return text

        print(f"[SCRAPER] Fast HTTP returned garbage ({len(text)} chars), falling back...")

    except Exception as e:
        print(f"[SCRAPER] Fast HTTP failed: {e}, falling back to Playwright...")

    # ── Attempt 2: Playwright stealth browser ───────────────────────────
    try:
        html = await _fetch_with_playwright(url)
        text = _extract_clean_text(html)

        if not _is_garbage(text):
            print(f"[SCRAPER] ✓ Playwright worked: {len(text)} chars")
            _print_preview(text)
            return text

        print(f"[SCRAPER] ⚠ Playwright also returned sparse content ({len(text)} chars)")
        _print_preview(text)
        return text

    except Exception as e:
        print(f"[SCRAPER] ✗ Playwright also failed: {e}")
        return ""


def _print_preview(text: str):
    """Print scraped content for debugging."""
    print(f"\n[SCRAPER] ── SCRAPED CONTENT ({len(text)} chars) ──")
    print(text[:2000])
    if len(text) > 2000:
        print(f"... ({len(text) - 2000} more chars)")
    print(f"[SCRAPER] ── END ──\n")