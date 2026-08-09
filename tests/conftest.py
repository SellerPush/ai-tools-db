import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _install_crawlee_stub():
    """Provide a minimal crawlee.playwright_crawler module.

    The real package pulls in Playwright and a browser download, which is not
    needed for unit testing the pure-Python parts of the updater.
    """
    if "crawlee.playwright_crawler" in sys.modules:
        return

    crawlee = sys.modules.get("crawlee") or types.ModuleType("crawlee")
    playwright_crawler = types.ModuleType("crawlee.playwright_crawler")

    class PlaywrightCrawler:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.runs = []

        async def run(self, urls, request_handler=None, request_headers=None):
            self.runs.append((urls, request_handler, request_headers))

    class PlaywrightCrawlingContext:
        def __init__(self, page=None):
            self.page = page

    playwright_crawler.PlaywrightCrawler = PlaywrightCrawler
    playwright_crawler.PlaywrightCrawlingContext = PlaywrightCrawlingContext
    crawlee.playwright_crawler = playwright_crawler
    sys.modules["crawlee"] = crawlee
    sys.modules["crawlee.playwright_crawler"] = playwright_crawler


_install_crawlee_stub()

import update_ai_tools  # noqa: E402


@pytest.fixture
def updater(tmp_path, monkeypatch):
    """update_ai_tools with MASTER_FILE pointed at a temp file."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(update_ai_tools, "MASTER_FILE", str(tmp_path / "ai-tools.json"))
    return update_ai_tools


class FakeResponse:
    def __init__(self, payload=None, text="", status_error=None):
        self._payload = payload
        self.text = text
        self._status_error = status_error

    def raise_for_status(self):
        if self._status_error:
            raise self._status_error

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload
