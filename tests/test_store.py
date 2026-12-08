"""Tests for the memory store."""

import pytest

from memory_mcp.store import Store, key


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def store(tmp_path):
    clock = Clock()
    s = Store(tmp_path / "m.sqlite", clock=clock)
    s.clock_obj = clock
    return s


def test_key_normalises():
    assert key("  Green-Cube ") == "green cube"


def test_recall_latest_position_and_age(store):
    store.remember_object("green cube", 1.0, 2.0, source="approach front")
    store.clock_obj.t += 30
    store.remember_object("Green cube", 1.5, 2.5)
    store.clock_obj.t += 10
    out = store.recall_object("green cube")
    assert out["found"] and len(out["matches"]) == 1
    m = out["matches"][0]
    assert (m["x"], m["y"], m["age_s"], m["times_seen"], m["match"]) == (1.5, 2.5, 10.0, 2, "exact")


def test_recall_partial_and_shared_word(store):
    store.remember_object("green cube", 1, 1)
    store.remember_object("blue container", 2, 2)
    assert store.recall_object("cube")["matches"][0]["name"] == "green cube"
    assert store.recall_object("cube")["matches"][0]["match"] == "partial"
    assert store.recall_object("big blue box")["matches"][0]["match"] == "shared word"
    assert store.recall_object("red ball") == {"query": "red ball", "found": False, "matches": []}


def test_exact_match_ranks_first(store):
    store.remember_object("cube", 0, 0)
    store.clock_obj.t += 5
    store.remember_object("green cube", 1, 1)
    assert [m["name"] for m in store.recall_object("cube")["matches"]] == ["cube", "green cube"]


def test_empty_name_refused(store):
    with pytest.raises(ValueError):
        store.remember_object(" - ", 0, 0)


def test_fixes_grouped_by_tool_sequence(store):
    store.remember_fix("approach", "drive_failed", ['clear_costmaps({})', 'backup({"distance_m": 0.2})'], "success")
    store.remember_fix("approach", "drive_failed", ['clear_costmaps({})', 'backup({"distance_m": 0.3})'], "success")
    store.clock_obj.t += 1
    store.remember_fix("approach", "drive_failed", ['spin({"degrees": 20})'], "failure", "still blocked")
    store.remember_fix("approach", "lost", ['look({"camera": "front"})'], "success")
    out = store.recall_fixes("approach", "drive_failed")
    assert out["attempts"] == 3
    assert out["by_tools"][0] == {"tools": ["clear_costmaps", "backup"], "tried": 2, "rerun_success": 2,
                                  "rerun_rate": 1.0}
    assert out["by_tools"][1] == {"tools": ["spin"], "tried": 1, "rerun_success": 0, "rerun_rate": 0.0}
    assert out["recent"][0]["diagnosis"] == "still blocked" and len(out["recent"]) == 3


def test_bad_outcome_refused(store):
    with pytest.raises(ValueError):
        store.remember_fix("pick", "not_found", [], "maybe")


def test_persistent_across_restarts(tmp_path):
    Store(tmp_path / "m.sqlite").remember_object("green cube", 1, 2)
    assert Store(tmp_path / "m.sqlite").recall_object("green cube")["found"]


def test_reset_empties_everything(store):
    store.remember_object("green cube", 1, 2)
    store.remember_fix("pick", "not_found", [], "none")
    assert store.reset() == {"objects_deleted": 1, "fixes_deleted": 1}
    assert not store.recall_object("green cube")["found"]
    assert store.recall_fixes("pick", "not_found")["attempts"] == 0


def test_mcp_tools_registered(store):
    import asyncio

    from memory_mcp.main import build

    mcp = build(store)

    async def names():
        tools = await mcp.list_tools() if hasattr(mcp, "list_tools") else await mcp.get_tools()
        return sorted(t.name for t in (tools.values() if isinstance(tools, dict) else tools))

    assert asyncio.run(names()) == ["recall_fixes", "recall_object", "remember_fix", "remember_object"]


def test_fixes_ranked_by_rate_not_count(store):
    for i in range(10):
        store.remember_fix("approach", "lost", ["look({})"], "success" if i < 2 else "failure")
    store.remember_fix("approach", "lost", ["spin({})"], "success")
    store.remember_fix("approach", "lost", ["spin({})"], "failure")
    assert [s["tools"] for s in store.recall_fixes("approach", "lost")["by_tools"]] == [["spin"], ["look"]]


def test_whole_words_only(store):
    store.remember_object("cupboard", 1, 1)
    store.remember_object("canister", 2, 2)
    assert not store.recall_object("cup")["found"] and not store.recall_object("can")["found"]


def test_empty_query_finds_nothing(store):
    store.remember_object("green cube", 1, 1)
    assert not store.recall_object(" ? ")["found"]


def test_same_time_gives_one_match_the_newest(store):
    store.remember_object("green cube", 1, 1)
    store.remember_object("green cube", 2, 2)  # same clock time
    (m,) = store.recall_object("green cube")["matches"]
    assert (m["x"], m["times_seen"]) == (2.0, 2)


def test_concurrent_calls(store):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: store.remember_object(f"cube {i % 4}", i, i), range(200)))
        list(pool.map(lambda i: store.recall_object("cube"), range(50)))
    assert sum(m["times_seen"] for m in store.recall_object("cube", limit=4)["matches"]) == 200
