import pytest
import requests

from conftest import FakeResponse


def _patch_get(monkeypatch, updater, response):
    calls = {}

    def fake_get(url, headers=None):
        calls["url"] = url
        calls["headers"] = headers
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(updater.requests, "get", fake_get)
    return calls


# --- Hugging Face -----------------------------------------------------------


def test_fetch_huggingface_maps_models_to_tool_entries(updater, monkeypatch):
    payload = [
        {"id": "meta-llama/Llama-3", "tags": ["a", "b", "c", "d", "e"],
         "cardData": {"description": "A big model"}},
        {"id": "mistralai/Mistral-7B", "tags": []},
    ]
    calls = _patch_get(monkeypatch, updater, FakeResponse(payload))

    tools = updater.fetch_huggingface()

    assert calls["url"] == updater.HF_MODELS_API
    assert calls["headers"] == updater.HEADERS
    assert [t["tool"] for t in tools] == ["meta-llama/Llama-3", "mistralai/Mistral-7B"]
    first, second = tools
    assert first["url"] == "https://huggingface.co/meta-llama/Llama-3"
    assert first["keywords"] == ["a", "b", "c", "d"]  # capped at 4 tags
    assert first["description"] == "A big model"
    assert first["category"] == "Open LLM (HF)"
    assert first["source"] == "Hugging Face"
    assert second["description"] == "Hugging Face model"  # default
    assert second["keywords"] == []


def test_fetch_huggingface_scores_decrease_with_rank(updater, monkeypatch):
    payload = [{"id": f"model-{i}"} for i in range(3)]
    _patch_get(monkeypatch, updater, FakeResponse(payload))

    scores = [t["score"] for t in updater.fetch_huggingface()]

    assert scores == pytest.approx([10.0, 9.9, 9.8])


def test_fetch_huggingface_returns_empty_list_on_http_error(updater, monkeypatch, capsys):
    _patch_get(monkeypatch, updater,
               FakeResponse(status_error=requests.HTTPError("503")))

    assert updater.fetch_huggingface() == []
    assert "Error fetching Hugging Face" in capsys.readouterr().out


def test_fetch_huggingface_returns_empty_list_on_connection_error(updater, monkeypatch):
    _patch_get(monkeypatch, updater, requests.ConnectionError("boom"))

    assert updater.fetch_huggingface() == []


def test_fetch_huggingface_returns_empty_list_when_payload_lacks_id(updater, monkeypatch):
    _patch_get(monkeypatch, updater, FakeResponse([{"tags": []}]))

    assert updater.fetch_huggingface() == []


# --- GitHub -----------------------------------------------------------------


def test_fetch_github_maps_repositories_to_tool_entries(updater, monkeypatch):
    payload = {"items": [{
        "name": "langchain",
        "topics": ["llm", "agents", "python", "ai", "extra"],
        "description": "Build LLM apps",
        "stargazers_count": 4200,
        "html_url": "https://github.com/x/langchain",
    }]}
    calls = _patch_get(monkeypatch, updater, FakeResponse(payload))

    (tool,) = updater.fetch_github()

    assert calls["url"] == updater.GITHUB_SEARCH_API
    assert tool["tool"] == "langchain"
    assert tool["category"] == "GitHub AI Repo"
    assert tool["keywords"] == ["llm", "agents", "python", "ai"]
    assert tool["score"] == 4.2
    assert tool["url"] == "https://github.com/x/langchain"
    assert tool["source"] == "GitHub"


def test_fetch_github_caps_score_at_ten(updater, monkeypatch):
    payload = {"items": [
        {"name": "huge", "stargazers_count": 250000, "html_url": "u"},
        {"name": "small", "html_url": "u"},
    ]}
    _patch_get(monkeypatch, updater, FakeResponse(payload))

    assert [t["score"] for t in updater.fetch_github()] == [10, 0.0]


def test_fetch_github_handles_missing_optional_fields(updater, monkeypatch):
    _patch_get(monkeypatch, updater,
               FakeResponse({"items": [{"name": "bare", "html_url": "u"}]}))

    (tool,) = updater.fetch_github()

    assert tool["keywords"] == []
    assert tool["description"] == ""


def test_fetch_github_returns_empty_list_when_items_absent(updater, monkeypatch):
    _patch_get(monkeypatch, updater, FakeResponse({}))

    assert updater.fetch_github() == []


def test_fetch_github_returns_empty_list_on_error(updater, monkeypatch, capsys):
    _patch_get(monkeypatch, updater, requests.Timeout("slow"))

    assert updater.fetch_github() == []
    assert "Error fetching GitHub" in capsys.readouterr().out


# --- Toolify ----------------------------------------------------------------


TOOLIFY_CARD = """
<div class="tool-card">
  <a href="{href}"><span class="tool-name">{name}</span></a>
  <p class="tool-desc">{desc}</p>
</div>
"""


def test_fetch_toolify_parses_tool_cards(updater, monkeypatch):
    html = "<html><body>" + "".join(
        TOOLIFY_CARD.format(href=f"/tool/{i}", name=f" Tool {i} ", desc=f" Desc {i} ")
        for i in range(2)
    ) + "</body></html>"
    _patch_get(monkeypatch, updater, FakeResponse(text=html))

    tools = updater.fetch_toolify()

    assert [t["tool"] for t in tools] == ["Tool 0", "Tool 1"]
    assert tools[0]["url"] == "https://www.toolify.ai/tool/0"
    assert tools[0]["description"] == "Desc 0"
    assert tools[0]["source"] == "Toolify"


def test_fetch_toolify_limits_results_to_thirty(updater, monkeypatch):
    html = "".join(
        TOOLIFY_CARD.format(href=f"/t/{i}", name=f"T{i}", desc="d") for i in range(40)
    )
    _patch_get(monkeypatch, updater, FakeResponse(text=html))

    assert len(updater.fetch_toolify()) == 30


def test_fetch_toolify_returns_empty_list_when_no_cards(updater, monkeypatch):
    _patch_get(monkeypatch, updater, FakeResponse(text="<html><body>nope</body></html>"))

    assert updater.fetch_toolify() == []


def test_fetch_toolify_returns_empty_list_on_malformed_card(updater, monkeypatch, capsys):
    _patch_get(monkeypatch, updater,
               FakeResponse(text='<div class="tool-card"><a href="/x">no name</a></div>'))

    assert updater.fetch_toolify() == []
    assert "Error fetching Toolify" in capsys.readouterr().out


def test_fetch_toolify_returns_empty_list_on_request_error(updater, monkeypatch):
    _patch_get(monkeypatch, updater, requests.ConnectionError("down"))

    assert updater.fetch_toolify() == []
