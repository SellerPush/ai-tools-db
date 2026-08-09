import json


def test_load_existing_returns_empty_dict_when_file_missing(updater):
    assert updater.load_existing() == {}


def test_load_existing_keys_are_lowercased_tool_names(updater):
    with open(updater.MASTER_FILE, "w", encoding="utf-8") as f:
        json.dump([{"tool": "ChatGPT", "score": 9}, {"tool": "Claude", "score": 8}], f)

    existing = updater.load_existing()

    assert set(existing) == {"chatgpt", "claude"}
    assert existing["chatgpt"]["score"] == 9


def test_load_existing_keeps_last_entry_for_duplicate_names(updater):
    with open(updater.MASTER_FILE, "w", encoding="utf-8") as f:
        json.dump([{"tool": "Dup", "score": 1}, {"tool": "dup", "score": 2}], f)

    assert updater.load_existing()["dup"]["score"] == 2


def test_save_tools_writes_indented_utf8_json(updater):
    tools = [{"tool": "Café AI", "description": "naïve summariser"}]

    updater.save_tools(tools)

    raw = open(updater.MASTER_FILE, encoding="utf-8").read()
    assert "Café AI" in raw  # ensure_ascii=False keeps the accents readable
    assert "\n  " in raw  # indent=2
    assert json.loads(raw) == tools


def test_save_tools_overwrites_previous_content(updater):
    updater.save_tools([{"tool": "old"}])
    updater.save_tools([{"tool": "new"}])

    assert json.load(open(updater.MASTER_FILE, encoding="utf-8")) == [{"tool": "new"}]


def test_save_then_load_round_trips(updater):
    updater.save_tools([{"tool": "Perplexity", "score": 8.5}])

    assert updater.load_existing() == {"perplexity": {"tool": "Perplexity", "score": 8.5}}
