import json

import pytest


@pytest.fixture
def stub_sources(updater, monkeypatch):
    """Replace all network-bound fetchers; each test sets the items to return."""
    items = {"taaft": [], "hf": [], "github": [], "toolify": []}

    async def fake_taaft():
        return items["taaft"]

    monkeypatch.setattr(updater, "fetch_taaft_via_crawlee", fake_taaft)
    monkeypatch.setattr(updater, "fetch_huggingface", lambda: items["hf"])
    monkeypatch.setattr(updater, "fetch_github", lambda: items["github"])
    monkeypatch.setattr(updater, "fetch_toolify", lambda: items["toolify"])
    return items


def saved(updater):
    return json.load(open(updater.MASTER_FILE, encoding="utf-8"))


@pytest.mark.asyncio
async def test_main_merges_all_sources_and_writes_file(updater, stub_sources):
    stub_sources["hf"] = [{"tool": "Llama", "score": 9.0}]
    stub_sources["github"] = [{"tool": "langchain", "score": 5.0}]
    stub_sources["toolify"] = [{"tool": "Jasper", "score": 6.0}]
    stub_sources["taaft"] = [{"tool": "AutoGPT", "score": 8.0, "category": "AI Agents"}]

    await updater.main()

    assert {t["tool"] for t in saved(updater)} == {"Llama", "langchain", "Jasper", "AutoGPT"}


@pytest.mark.asyncio
async def test_main_updates_existing_entries_case_insensitively(updater, stub_sources):
    updater.save_tools([{"tool": "ChatGPT", "score": 1.0, "note": "kept"}])
    stub_sources["hf"] = [{"tool": "chatgpt", "score": 9.5}]

    await updater.main()

    (tool,) = saved(updater)
    assert tool["tool"] == "chatgpt"
    assert tool["score"] == 9.5
    assert tool["note"] == "kept"  # fields absent from the new record survive


@pytest.mark.asyncio
async def test_main_sorts_by_score_with_agent_and_generative_boost(updater, stub_sources):
    stub_sources["hf"] = [
        {"tool": "PlainHigh", "score": 8.5, "category": "Open LLM (HF)", "keywords": []},
        {"tool": "AgentMid", "score": 7.5, "category": "AI Agents", "keywords": []},
        {"tool": "GenMid", "score": 7.4, "category": "Other", "keywords": ["generative"]},
        {"tool": "PlainLow", "score": 1.0, "category": "Other", "keywords": []},
    ]

    await updater.main()

    # +2 boost applies to agent categories and generative keywords
    assert [t["tool"] for t in saved(updater)] == ["AgentMid", "GenMid", "PlainHigh", "PlainLow"]


@pytest.mark.asyncio
async def test_main_assigns_sequential_ranks(updater, stub_sources):
    stub_sources["github"] = [{"tool": f"repo-{i}", "score": i} for i in range(3)]

    await updater.main()

    assert [t["rank"] for t in saved(updater)] == [1, 2, 3]


@pytest.mark.asyncio
async def test_main_tolerates_entries_without_a_score(updater, stub_sources):
    stub_sources["github"] = [{"tool": "no-score"}, {"tool": "scored", "score": 3}]

    await updater.main()

    assert [t["tool"] for t in saved(updater)] == ["scored", "no-score"]


@pytest.mark.asyncio
async def test_main_reports_saved_count(updater, stub_sources, capsys):
    stub_sources["hf"] = [{"tool": "a", "score": 1}, {"tool": "b", "score": 2}]

    await updater.main()

    assert "Saved 2 tools" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_main_with_no_new_items_preserves_existing_entries(updater, stub_sources):
    updater.save_tools([{"tool": "Existing", "score": 4.0}])

    await updater.main()

    assert [t["tool"] for t in saved(updater)] == ["Existing"]
