import pytest


class FakeLocator:
    """Minimal stand-in for a Playwright locator."""

    def __init__(self, text=None, href=None, children=None, present=True):
        self._text = text
        self._href = href
        self._children = children or {}
        self._present = present

    def locator(self, selector):
        return self._children.get(selector, FakeLocator(present=False))

    async def all(self):
        return self._children.get("__items__", [])

    async def inner_text(self, timeout=None):
        if not self._present:
            raise AssertionError("inner_text called on a missing element")
        return self._text

    async def get_attribute(self, name):
        return self._href if name == "href" else None

    async def count(self):
        return 1 if self._present else 0


class FakePage:
    def __init__(self, items):
        self.items = items
        self.waited_for = []

    async def wait_for_selector(self, selector, timeout=None):
        self.waited_for.append(selector)

    def locator(self, selector):
        assert selector == ".tool-item"
        root = FakeLocator()
        root._children["__items__"] = self.items
        return root


def make_item(name="Agent X", href="/agent-x", desc="An autonomous agent",
              category="AI Agents", tags=None, rating=None):
    children = {
        ".tool-name": FakeLocator(text=name, href=href),
        ".tool-description": FakeLocator(text=desc),
        ".tool-category": FakeLocator(text=category) if category is not None
        else FakeLocator(present=False),
        ".tool-tags": FakeLocator(text=tags) if tags is not None
        else FakeLocator(present=False),
        ".tool-rating": FakeLocator(text=rating) if rating is not None
        else FakeLocator(present=False),
    }
    return FakeLocator(children=children)


async def run_handler(updater, monkeypatch, items):
    """Run fetch_taaft_via_crawlee against a fake crawler/page and return tools."""
    captured = {}

    class RecordingCrawler:
        def __init__(self, **kwargs):
            captured["init"] = kwargs
            captured["urls"] = []

        async def run(self, urls, request_handler=None, request_headers=None):
            captured["urls"].extend(urls)
            captured["headers"] = request_headers
            page = FakePage(items)
            captured["page"] = page
            context = updater.PlaywrightCrawlingContext.__new__(
                updater.PlaywrightCrawlingContext)
            context.page = page
            await request_handler(context)

    monkeypatch.setattr(updater, "PlaywrightCrawler", RecordingCrawler)
    monkeypatch.setattr(updater.asyncio, "sleep", _no_sleep)
    tools = await updater.fetch_taaft_via_crawlee()
    return tools, captured


async def _no_sleep(_seconds):
    return None


@pytest.mark.asyncio
async def test_crawler_visits_every_configured_url_with_headers(updater, monkeypatch):
    _, captured = await run_handler(updater, monkeypatch, [])

    assert captured["urls"] == updater.TAAFT_URLS
    assert captured["headers"] == updater.HEADERS
    assert captured["init"]["headless"] is True


@pytest.mark.asyncio
async def test_crawler_extracts_agent_tools(updater, monkeypatch):
    item = make_item(rating="[1,2,8.5]", tags="[llm] [agents]")

    tools, captured = await run_handler(updater, monkeypatch, [item])

    assert captured["page"].waited_for == [".tool-item"]
    assert len(tools) == 2  # one per configured URL
    tool = tools[0]
    assert tool["tool"] == "Agent X"
    assert tool["url"] == "https://theresanaiforthat.com/agent-x"
    assert tool["category"] == "AI Agents"
    assert tool["score"] == 8.5
    assert tool["source"] == "TAAFT"
    assert "llm" in tool["keywords"] and "agents" in tool["keywords"]


@pytest.mark.asyncio
async def test_crawler_defaults_score_and_category_when_absent(updater, monkeypatch):
    item = make_item(desc="Generative writing tool", category=None, rating=None)

    tools, _ = await run_handler(updater, monkeypatch, [item])

    # No .tool-category element -> "General"; the "[0,0,0]" rating fallback parses to 0.0
    assert tools[0]["category"] == "General"
    assert tools[0]["score"] == 0.0


@pytest.mark.asyncio
async def test_crawler_falls_back_to_seven_for_unparsable_rating(updater, monkeypatch):
    item = make_item(rating="[9.1]")

    tools, _ = await run_handler(updater, monkeypatch, [item])

    assert tools[0]["score"] == 7.0


@pytest.mark.asyncio
async def test_crawler_skips_tools_that_are_not_agentic_or_generative(updater, monkeypatch):
    item = make_item(desc="A photo editor", category="Design")

    tools, _ = await run_handler(updater, monkeypatch, [item])

    assert tools == []


@pytest.mark.asyncio
async def test_crawler_keeps_generative_tools_outside_agent_category(updater, monkeypatch):
    item = make_item(desc="Generative image model", category="Design")

    tools, _ = await run_handler(updater, monkeypatch, [item])

    assert tools[0]["keywords"] == ["generative"]


@pytest.mark.asyncio
async def test_crawler_drops_entries_without_a_url(updater, monkeypatch):
    item = make_item(href=None)

    tools, _ = await run_handler(updater, monkeypatch, [item])

    assert tools == []


@pytest.mark.asyncio
async def test_crawler_reports_and_survives_parse_errors(updater, monkeypatch, capsys):
    broken = FakeLocator(children={".tool-name": FakeLocator(present=False)})

    tools, _ = await run_handler(updater, monkeypatch, [broken, make_item()])

    assert [t["tool"] for t in tools] == ["Agent X", "Agent X"]
    assert "Error parsing tool" in capsys.readouterr().out
