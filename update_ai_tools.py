import json
import asyncio
import functools
from datetime import datetime, timezone
from bs4 import BeautifulSoup
from crawlee.playwright_crawler import PlaywrightCrawler, PlaywrightCrawlingContext
import requests

MASTER_FILE = "ai-tools.json"
TAAFT_BASE_URL = "https://theresanaiforthat.com"
TAAFT_URLS = [
    f"{TAAFT_BASE_URL}/trending/",
    f"{TAAFT_BASE_URL}/ai-agents/"
]
TOOLIFY_BASE_URL = "https://www.toolify.ai"
HF_MODELS_API = "https://huggingface.co/api/models?sort=downloads&direction=-1&limit=30&pipeline_tag=text-generation"
GITHUB_SEARCH_API = "https://api.github.com/search/repositories?q=artificial-intelligence+OR+llm+OR+agents+language:JavaScript+stars:%3E100&sort=stars&order=desc&per_page=20"

REQUEST_TIMEOUT_SECS = 30
ELEMENT_TIMEOUT_MS = 5000

# Ethical scraping: Add user-agent and delay
HEADERS = {'User-Agent': 'AI-Tools-Curator/1.0 (contact: your.email@example.com)'}


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat()


def build_tool(tool, url, source, description="", **fields):
    """Build a tool entry with the fields every source shares."""
    entry = {
        "tool": (tool or "").strip(),
        "url": url or "",
        "description": (description or "").strip(),
        "source": source,
        "lastUpdated": utc_now_iso()
    }
    entry.update(fields)
    return entry


def source_fetcher(name):
    """Run a source fetcher, logging failures and falling back to no results."""
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                print(f"Error fetching {name}: {e}")
                return []
        return wrapper
    return decorator


def fetch_json(url):
    resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT_SECS)
    resp.raise_for_status()
    return resp.json()


def fetch_soup(url):
    resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT_SECS)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, 'html.parser')


async def locator_text(parent, selector, default=""):
    """Inner text of the first match for selector, or default when absent."""
    locator = parent.locator(selector)
    if await locator.count() == 0:
        return default
    return await locator.inner_text(timeout=ELEMENT_TIMEOUT_MS)


def load_existing():
    try:
        with open(MASTER_FILE, 'r') as f:
            return {t['tool'].lower(): t for t in json.load(f)}
    except FileNotFoundError:
        return {}


def save_tools(tools_list):
    with open(MASTER_FILE, 'w', encoding='utf-8') as f:
        json.dump(tools_list, f, indent=2, ensure_ascii=False)


async def fetch_taaft_via_crawlee():
    crawler = PlaywrightCrawler(headless=True, request_handler_timeout_secs=60)
    tools = []

    async def request_handler(context: PlaywrightCrawlingContext) -> None:
        page = context.page
        await page.wait_for_selector('.tool-item', timeout=30000)
        elements = await page.locator('.tool-item').all()

        for el in elements:
            try:
                name_elem = el.locator('.tool-name')
                name = await name_elem.inner_text(timeout=ELEMENT_TIMEOUT_MS)
                url = await name_elem.get_attribute('href')
                full_url = f"{TAAFT_BASE_URL}{url}" if url else ""
                desc = await locator_text(el, '.tool-description')
                category = await locator_text(el, '.tool-category', "General")
                tags_str = await locator_text(el, '.tool-tags')
                rating_str = await locator_text(el, '.tool-rating', "[0,0,0]")

                parts = rating_str.strip('[]').split(',')
                score = float(parts[-1].strip()) if len(parts) > 2 and parts[-1].strip() else 7.0

                keywords = [tag.strip('[]') for tag in tags_str.split()] if tags_str else []
                if "generative" in desc.lower() or "agent" in desc.lower():
                    keywords.append("generative" if "generative" in desc.lower() else "agents")

                if "agents" in category.lower() or "generative" in keywords or "agent" in keywords or "2026" in desc:
                    tools.append(build_tool(
                        tool=name,
                        url=full_url,
                        source="TAAFT",
                        description=desc,
                        category=category.strip(),
                        keywords=keywords,
                        score=score
                    ))
            except Exception as e:
                print(f"Error parsing tool: {e}")

    for url in TAAFT_URLS:
        await crawler.run([url], request_handler=request_handler, request_headers=HEADERS)
        await asyncio.sleep(5)  # Polite delay

    return [t for t in tools if t["tool"] and t["url"]]


@source_fetcher("Hugging Face")
def fetch_huggingface():
    models = fetch_json(HF_MODELS_API)
    return [
        build_tool(
            tool=m["id"],
            url=f"https://huggingface.co/{m['id']}",
            source="Hugging Face",
            description=m.get("cardData", {}).get("description", "Hugging Face model"),
            category="Open LLM (HF)",
            keywords=m.get("tags", [])[:4],
            score=7.0 + (30 - i) / 10
        )
        for i, m in enumerate(models)
    ]


@source_fetcher("GitHub")
def fetch_github():
    items = fetch_json(GITHUB_SEARCH_API).get("items", [])
    return [
        build_tool(
            tool=item["name"],
            url=item["html_url"],
            source="GitHub",
            description=item.get("description", ""),
            category="GitHub AI Repo",
            keywords=item.get("topics", [])[:4],
            score=min(10, item.get("stargazers_count", 0) / 1000)
        )
        for item in items
    ]


# Optional: Add more sources (e.g., Toolify scrape)
@source_fetcher("Toolify")
def fetch_toolify():
    soup = fetch_soup(f"{TOOLIFY_BASE_URL}/best-ai-tools")
    tools = []
    for item in soup.select('.tool-card'):  # Adjust based on site structure (inspect element)
        tools.append(build_tool(
            tool=item.select_one('.tool-name').text,
            url=f"{TOOLIFY_BASE_URL}{item.select_one('a')['href']}",
            source="Toolify",
            description=item.select_one('.tool-desc').text
        ))
    return tools[:30]


async def main():
    existing = load_existing()

    new_items = []
    new_items.extend(await fetch_taaft_via_crawlee())
    new_items.extend(fetch_huggingface())
    new_items.extend(fetch_github())
    new_items.extend(fetch_toolify())  # Add this for more tools

    for tool in new_items:
        key = tool["tool"].lower()
        if key in existing:
            existing[key].update(tool)
        else:
            existing[key] = tool

    updated_list = list(existing.values())
    updated_list.sort(key=lambda x: x.get("score", 0) + (2 if "agents" in x.get("category", "").lower() or "generative" in str(x.get("keywords", "")) else 0), reverse=True)

    for i, t in enumerate(updated_list, 1):
        t["rank"] = i

    save_tools(updated_list)
    print(f"Saved {len(updated_list)} tools (focused on agents & generative AI)")


if __name__ == "__main__":
    asyncio.run(main())
