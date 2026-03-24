import os
import json
import logging
import asyncio
from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

logger = logging.getLogger(__name__)

class HybridScraper:
    def __init__(self, cookie_file: str = "cookies.json"):
        self.cookie_file = cookie_file

    def _extract_clean_text(self, html: str) -> str:
        """Parses HTML and removes invisible/unreadable elements."""
        soup = BeautifulSoup(html, 'html.parser')
        for element in soup(["script", "style", "noscript", "meta", "svg", "path", "nav", "footer"]):
            element.extract()
        return soup.get_text(separator='\n', strip=True)

    def _needs_browser_rendering(self, text: str) -> bool:
        """Heuristic to detect if the HTTP fetch just returned a JS shell."""
        if len(text) < 500:
            return True
        suspicious_phrases = ["enable javascript", "please wait", "loading...", "unexpected error"]
        return any(phrase in text.lower() for phrase in suspicious_phrases)

    async def _fetch_with_playwright(self, url: str) -> str:
        """Heavy method: Uses headless browser, native stealth, and persists cookies."""
        logger.info(f"[PLAYWRIGHT] Launching stealth browser for {url}")
        
        async with async_playwright() as p:
            # Add args to hide automation flags
            browser = await p.chromium.launch(
                headless=True,
                args=["--disable-blink-features=AutomationControlled"]
            )
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={"width": 1920, "height": 1080}
            )
            
            # 1. Load Cookies if we have them
            if os.path.exists(self.cookie_file):
                with open(self.cookie_file, 'r') as f:
                    cookies = json.load(f)
                    await context.add_cookies(cookies)
                    logger.info("[PLAYWRIGHT] Loaded previous session cookies.")

            # 2. Native Stealth Injection (Reused from your previous code)
            await context.add_init_script("""
                // Remove webdriver flag
                Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

                // Fake plugins to look like a real browser
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [
                        { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                        { name: 'Native Client', filename: 'internal-nacl-plugin' }
                    ]
                });

                // Fake languages
                Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

                // Spoof WebGL vendor to hide headless graphics drivers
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
                
                # 3. Save Cookies for next time
                cookies = await context.cookies()
                with open(self.cookie_file, 'w') as f:
                    json.dump(cookies, f)
                    
                return await page.content()
                
            except PlaywrightTimeoutError:
                logger.warning(f"[PLAYWRIGHT] Timeout waiting for {url}, grabbing current DOM.")
                return await page.content()
            finally:
                await browser.close()

    async def _fetch_with_curl(self, url: str) -> str:
        """Fast method: Impersonates Chrome at the network TLS level."""
        logger.info(f"[HTTP] Fast fetching {url}")
        async with AsyncSession(impersonate="chrome") as session:
            response = await session.get(url, timeout=15)
            return response.text

    async def scrape(self, url: str) -> str:
        """The Smart Orchestrator"""
        # Attempt 1: Fast HTTP Scrape
        try:
            html = await self._fetch_with_curl(url)
            text = self._extract_clean_text(html)
            
            if not self._needs_browser_rendering(text):
                logger.info(f"[SUCCESS] Scraped {url} using fast HTTP.")
                print("text: ",text)
                return text
                
            logger.info(f"[FALLBACK] Page requires JS rendering or blocked us. Switching to Playwright.")
        except Exception as e:
            logger.warning(f"[HTTP FAILED] {e}. Falling back to Playwright.")

        # Attempt 2: Heavy Browser Scrape
        html = await self._fetch_with_playwright(url)
        text = self._extract_clean_text(html)
        logger.info(f"[SUCCESS] Scraped {url} using Playwright Stealth.")
        
        return text

# --- Test Execution ---
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    async def test():
        scraper = HybridScraper()
        
        print("\n--- Testing Mercury ---")
        mercury_text = await scraper.scrape("https://mercury.com")
        print(f"Extracted {len(mercury_text)} chars.")

    asyncio.run(test())