import json
import asyncio
import logging
import os
import sys
import tempfile
from datetime import datetime, timezone

import requests
from bs4 import BeautifulSoup
from crawlee.playwright_crawler import PlaywrightCrawler, PlaywrightCrawlingContext

MASTER_FILE = "ai-tools.json"
TAAFT_URLS = [
    "https://theresanaiforthat.com/trending/",
    "https://theresanaiforthat.com/ai-agents/"
]
HF_MODELS_API = "https://huggingface.co/api/models?sort=downloads&direction=-1&limit=30&pipeline_tag=text-generation"
GITHUB_SEARCH_API = "https://api.github.com/search/repositories?q=artificial-intelligence+OR+llm+OR+agents+language:JavaScript+stars:%3E100&sort=stars&order=desc&per_page=20"
TOOLIFY_URL = "https://www.toolify.ai/best-ai-tools"

REQUEST_TIMEOUT = 30

# Ethical scraping: Add user-agent and delay
HEADERS = {'User-Agent': 'AI-Tools-Curator/1.0 (contact: your.email@example.com)'}

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("update_ai_tools")


class SourceError(Exception):
    """Raised when a source cannot be fetched or parsed."""


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def load_existing():
    try:
        with open(MASTER_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        logger.warning("%s not found, starting from an empty directory", MASTER_FILE)
        return {}
    except json.JSONDecodeError as e:
        raise SystemExit(
            f"{MASTER_FILE} is not valid JSON ({e}); refusing to overwrite it. "
            "Fix or delete the file and re-run."
        )

    if not isinstance(data, list):
        raise SystemExit(f"{MASTER_FILE} must contain a JSON array, got {type(data).__name__}")

    existing = {}
    for entry in data:
        if not isinstance(entry, dict) or not entry.get("tool"):
            logger.warning("Skipping malformed entry in %s: %r", MASTER_FILE, entry)
            continue
        existing[str(entry["tool"]).lower()] = entry
    return existing


def save_tools(tools_list):
    """Write atomically so a crash mid-write cannot truncate the master file."""
    directory = os.path.dirname(os.path.abspath(MASTER_FILE))
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".ai-tools-", suffix=".json")
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(tools_list, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, MASTER_FILE)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def get_json(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        raise SourceError(f"request to {url} failed: {e}") from e
    except ValueError as e:
        raise SourceError(f"response from {url} was not valid JSON: {e}") from e


async def fetch_taaft_via_crawlee():
    crawler = PlaywrightCrawler(headless=True, request_handler_timeout_secs=60)
    tools = []
    parse_failures = 0

    async def request_handler(context: PlaywrightCrawlingContext) -> None:
        nonlocal parse_failures
        page = context.page
        await page.wait_for_selector('.tool-item', timeout=30000)
        elements = await page.locator('.tool-item').all()

        for el in elements:
            try:
                name_elem = el.locator('.tool-name')
                name = await name_elem.inner_text(timeout=5000)
                url = await name_elem.get_attribute('href')
                full_url = f"https://theresanaiforthat.com{url}" if url else ""
                desc = await el.locator('.tool-description').inner_text(timeout=5000)
                cat_elem = el.locator('.tool-category')
                category = await cat_elem.inner_text(timeout=5000) if await cat_elem.count() > 0 else "General"
                tags_str = await el.locator('.tool-tags').inner_text(timeout=5000) if await el.locator('.tool-tags').count() > 0 else ""
                rating_str = await el.locator('.tool-rating').inner_text(timeout=5000) if await el.locator('.tool-rating').count() > 0 else "[0,0,0]"

                parts = rating_str.strip('[]').split(',')
                try:
                    score = float(parts[-1].strip()) if len(parts) > 2 and parts[-1].strip() else 7.0
                except ValueError:
                    logger.warning("Unparsable rating %r for %s, defaulting to 7.0", rating_str, name)
                    score = 7.0

                keywords = [tag.strip('[]') for tag in tags_str.split()] if tags_str else []
                if "generative" in desc.lower() or "agent" in desc.lower():
                    keywords.append("generative" if "generative" in desc.lower() else "agents")

                if "agents" in category.lower() or "generative" in keywords or "agent" in keywords or "2026" in desc:
                    tools.append({
                        "tool": name.strip(),
                        "url": full_url,
                        "description": desc.strip(),
                        "category": category.strip(),
                        "keywords": keywords,
                        "score": score,
                        "lastUpdated": now_iso(),
                        "source": "TAAFT"
                    })
            except Exception:
                parse_failures += 1
                logger.exception("Error parsing a TAAFT tool element")

        if parse_failures and not tools:
            raise SourceError(f"all {parse_failures} TAAFT elements failed to parse; page layout likely changed")

    for url in TAAFT_URLS:
        try:
            await crawler.run([url], request_handler=request_handler, request_headers=HEADERS)
        except Exception as e:
            raise SourceError(f"crawling {url} failed: {e}") from e
        await asyncio.sleep(5)  # Polite delay

    if parse_failures:
        logger.warning("TAAFT: %d elements could not be parsed", parse_failures)
    return [t for t in tools if t["tool"] and t["url"]]


def fetch_huggingface():
    data = get_json(HF_MODELS_API)
    if not isinstance(data, list):
        raise SourceError(f"Hugging Face returned {type(data).__name__}, expected a list")

    tools = []
    for i, m in enumerate(data):
        model_id = m.get("id") if isinstance(m, dict) else None
        if not model_id:
            logger.warning("Skipping Hugging Face entry without an id: %r", m)
            continue
        card_data = m.get("cardData") or {}
        description = card_data.get("description") or f"Hugging Face model: {model_id}"
        tools.append({
            "tool": model_id,
            "category": "Open LLM (HF)",
            "keywords": (m.get("tags") or [])[:4],
            "description": description,
            "score": 7.0 + (30 - i) / 10,
            "url": f"https://huggingface.co/{model_id}",
            "lastUpdated": now_iso(),
            "source": "Hugging Face"
        })
    if not tools:
        raise SourceError("Hugging Face returned no usable models")
    return tools


def fetch_github():
    data = get_json(GITHUB_SEARCH_API)
    if not isinstance(data, dict):
        raise SourceError(f"GitHub returned {type(data).__name__}, expected an object")
    if "items" not in data:
        raise SourceError(f"GitHub response missing 'items': {data.get('message', data)}")

    tools = []
    for item in data["items"]:
        name = item.get("name")
        html_url = item.get("html_url")
        if not name or not html_url:
            logger.warning("Skipping GitHub repo without name/url: %r", item)
            continue
        tools.append({
            "tool": name,
            "category": "GitHub AI Repo",
            "keywords": (item.get("topics") or [])[:4],
            "description": item.get("description") or "",
            "score": min(10, (item.get("stargazers_count") or 0) / 1000),
            "url": html_url,
            "lastUpdated": now_iso(),
            "source": "GitHub"
        })
    if not tools:
        raise SourceError("GitHub returned no usable repositories")
    return tools


def fetch_toolify():
    try:
        resp = requests.get(TOOLIFY_URL, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as e:
        raise SourceError(f"request to {TOOLIFY_URL} failed: {e}") from e

    soup = BeautifulSoup(resp.text, 'html.parser')
    cards = soup.select('.tool-card')
    if not cards:
        raise SourceError("no '.tool-card' elements found on Toolify; page layout likely changed")

    tools = []
    skipped = 0
    for item in cards:
        name_el = item.select_one('.tool-name')
        link_el = item.select_one('a')
        desc_el = item.select_one('.tool-desc')
        href = link_el.get('href') if link_el else None
        if not name_el or not href:
            skipped += 1
            continue
        tools.append({
            "tool": name_el.get_text(strip=True),
            "url": href if href.startswith("http") else f"https://www.toolify.ai{href}",
            "description": desc_el.get_text(strip=True) if desc_el else "",
            "source": "Toolify",
            "lastUpdated": now_iso()
        })
    if skipped:
        logger.warning("Toolify: skipped %d cards missing a name or link", skipped)
    if not tools:
        raise SourceError("Toolify cards contained no usable entries")
    return tools[:30]


async def collect_sources():
    """Run every source, isolating failures. Returns (items, failed_source_names)."""
    items = []
    failures = []

    sources = [
        ("TAAFT", fetch_taaft_via_crawlee),
        ("Hugging Face", fetch_huggingface),
        ("GitHub", fetch_github),
        ("Toolify", fetch_toolify),
    ]

    for name, fetcher in sources:
        try:
            result = fetcher()
            if asyncio.iscoroutine(result):
                result = await result
            logger.info("%s: fetched %d tools", name, len(result))
            items.extend(result)
        except SourceError as e:
            failures.append(name)
            logger.error("%s failed: %s", name, e)
        except Exception:
            failures.append(name)
            logger.exception("%s failed with an unexpected error", name)

    return items, failures


async def main():
    existing = load_existing()
    new_items, failures = await collect_sources()

    if not new_items:
        logger.error("No tools fetched from any source (failed: %s); leaving %s untouched",
                     ", ".join(failures) or "none", MASTER_FILE)
        return 1

    for tool in new_items:
        key = str(tool["tool"]).lower()
        if key in existing:
            existing[key].update(tool)
        else:
            existing[key] = tool

    updated_list = list(existing.values())
    updated_list.sort(
        key=lambda x: (x.get("score") or 0) + (
            2 if "agents" in str(x.get("category", "")).lower() or "generative" in str(x.get("keywords", "")) else 0
        ),
        reverse=True,
    )

    for i, t in enumerate(updated_list, 1):
        t["rank"] = i

    save_tools(updated_list)
    logger.info("Saved %d tools (focused on agents & generative AI)", len(updated_list))

    if failures:
        logger.error("Some sources failed: %s", ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
