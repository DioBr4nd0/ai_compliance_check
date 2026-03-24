from curl_cffi import requests
from bs4 import BeautifulSoup

def fetch_mercury():
    print("[SCRAPER] Fetching Mercury.com...")
    
    try:
        # 'impersonate="chrome"' makes Cloudflare think this is a real browser
        response = requests.get(
            "https://mercury.com", 
            impersonate="chrome",
            timeout=15
        )
        print(f"[SCRAPER] Status: {response.status_code}")
        
        # Parse the HTML
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Kill all scripts, styles, and SVG paths
        for element in soup(["script", "style", "noscript", "meta", "svg", "path"]):
            element.extract()
            
        # Extract clean text, joining with newlines
        text = soup.get_text(separator='\n', strip=True)
        
        print("\n[SCRAPER] ── FULL SCRAPED CONTENT ──")
        print(text[:2000]) # Print first 2000 chars to verify
        print(f"\n[SCRAPER] Total characters extracted: {len(text)}")
        
        return text

    except Exception as e:
        print(f"[SCRAPER] Failed to fetch: {e}")

if __name__ == "__main__":
    fetch_mercury()