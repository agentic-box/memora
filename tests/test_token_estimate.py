"""Item 530: token estimates in memora read responses."""
import asyncio

from memora import server, storage
from memora.token_estimate import estimate_tokens


def _mk(content, **kw):
    with storage.connect() as conn:
        rec = storage.add_memory(conn, content=content, tags=kw.pop("tags", ["tok"]), **kw)
    return rec["id"] if "id" in rec else rec["memory"]["id"]


def _total(items):
    return sum(item["estimated_tokens"] for item in items)


# --- heuristic -------------------------------------------------------------

def test_heuristic_ascii():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert estimate_tokens("x" * 40) == 10


def test_heuristic_hebrew_and_emoji_are_weighted_by_utf8_bytes():
    # Four Hebrew letters are 8 UTF-8 bytes -> 2, not ceil(4/4)=1.
    assert estimate_tokens("שלום") == 2
    assert estimate_tokens("abcd") == 1
    # A single emoji is 4 UTF-8 bytes -> 1 token.
    assert estimate_tokens("😀") == 1
    assert estimate_tokens("a😀") == 2  # 5 bytes
    assert estimate_tokens("😀😀") == 2


def test_heuristic_empty_and_none():
    assert estimate_tokens("") == 0
    assert estimate_tokens(None) == 0


# --- per-tool response tests ----------------------------------------------

def test_memory_get_carries_item_and_response_totals(local_db):
    content = "token estimate gets full content here " * 4
    mid = _mk(content)
    out = asyncio.run(server.memory_get(mid))
    mem = out["memory"]
    assert mem["estimated_tokens"] == estimate_tokens(content)
    assert out["estimated_tokens"] == mem["estimated_tokens"]


def test_memory_get_total_includes_history_memories(local_db):
    old = _mk("old token estimate version")
    new = asyncio.run(server.memory_create(
        content="new token estimate version", tags=["tok"], suggest_similar=False,
    ))["memory"]["id"]
    asyncio.run(server.memory_link(new, old, "supersedes"))
    out = asyncio.run(server.memory_get(new, follow="full_history"))
    history = out["memory"]["history"]
    assert history and all("estimated_tokens" in h for h in history)
    expected = out["memory"]["estimated_tokens"] + _total(history)
    assert out["estimated_tokens"] == expected


def test_memory_list_preview_and_full_estimates_match_returned_content(local_db):
    content = "token estimate list body " * 30
    _mk(content)
    preview = asyncio.run(server.memory_list(preview_chars=20))
    item = preview["memories"][0]
    assert "content" not in item and "content_preview" in item
    assert item["estimated_tokens"] == estimate_tokens(item["content_preview"])
    assert item["estimated_tokens"] < estimate_tokens(content)
    assert preview["estimated_tokens"] == _total(preview["memories"])

    full = asyncio.run(server.memory_list(content_mode="full"))
    full_item = full["memories"][0]
    assert full_item["estimated_tokens"] == estimate_tokens(content)
    assert full["estimated_tokens"] == _total(full["memories"])


def test_memory_list_compact_estimates_preview_and_total(local_db):
    content = "token estimate compact body " * 20
    _mk(content)
    out = asyncio.run(server.memory_list_compact())
    item = out["memories"][0]
    assert item["estimated_tokens"] == estimate_tokens(item["preview"])
    assert item["estimated_tokens"] < estimate_tokens(content)
    assert out["estimated_tokens"] == _total(out["memories"])


def test_semantic_search_preview_and_full_estimates(local_db):
    content = "token estimate semantic search body " * 25
    _mk(content)
    preview = asyncio.run(server.memory_semantic_search(
        "token estimate semantic search", limit=5, preview_chars=30,
    ))
    entry = preview["results"][0]
    mem = entry["memory"]
    assert "content" not in mem and "content_preview" in mem
    assert mem["estimated_tokens"] == estimate_tokens(mem["content_preview"])
    assert preview["estimated_tokens"] == mem["estimated_tokens"]

    full = asyncio.run(server.memory_semantic_search(
        "token estimate semantic search", limit=5, content_mode="full",
    ))
    full_mem = full["results"][0]["memory"]
    assert full_mem["estimated_tokens"] == estimate_tokens(content)
    assert full["estimated_tokens"] == full_mem["estimated_tokens"]


def test_hybrid_search_preview_and_full_estimates(local_db):
    content = "token estimate hybrid search body " * 25
    _mk(content)
    for engine in ("v2", "v1"):
        preview = asyncio.run(server.memory_hybrid_search(
            "token estimate hybrid search", limit=5, preview_chars=30, engine=engine,
        ))
        mem = preview["results"][0]["memory"]
        assert mem["estimated_tokens"] == estimate_tokens(mem["content_preview"])
        assert preview["estimated_tokens"] == _total(
            [e["memory"] for e in preview["results"]]
        )

    full = asyncio.run(server.memory_hybrid_search(
        "token estimate hybrid search", limit=5, content_mode="full",
    ))
    mem = full["results"][0]["memory"]
    assert mem["estimated_tokens"] == estimate_tokens(content)
    assert full["estimated_tokens"] == _total([e["memory"] for e in full["results"]])


def test_memory_context_estimates_hits_digest_and_total(local_db):
    _mk("zorblax quuxwidget hit one " + "h" * 100)
    _mk("zorblax quuxwidget hit two")
    digest_id = _mk(
        "zorblax quuxwidget digest " + "d" * 160,
        tags=["proj-a/digest"],
        metadata={"kind": "digest", "project": "proj-a"},
    )
    out = asyncio.run(server.memory_context("zorblax quuxwidget", project="proj-a"))
    assert out["hits"]
    for hit in out["hits"]:
        assert hit["estimated_tokens"] == estimate_tokens(hit["preview"])
    assert out["digest"]["id"] == digest_id
    assert out["digest"]["estimated_tokens"] == estimate_tokens(out["digest"]["content"])
    expected = _total(out["hits"]) + out["digest"]["estimated_tokens"]
    assert out["estimated_tokens"] == expected
    # Reporting only: the char budget is unchanged.
    assert out["budget_used"] == len(out["digest"]["content"]) + sum(
        len(h["preview"]) for h in out["hits"]
    )


# --- fields projection -----------------------------------------------------

def test_fields_projection_is_unchanged_unless_tokens_requested(local_db):
    content = "token estimate fields projection body " * 20
    mid = _mk(content)

    got = asyncio.run(server.memory_get(mid, fields=["id", "content"]))
    assert set(got["memory"]) == {"id", "content"}
    assert "estimated_tokens" not in got

    got_tok = asyncio.run(server.memory_get(mid, fields=["id", "content", "estimated_tokens"]))
    assert set(got_tok["memory"]) == {"id", "content", "estimated_tokens"}
    assert got_tok["memory"]["estimated_tokens"] == estimate_tokens(content)
    assert got_tok["estimated_tokens"] == estimate_tokens(content)

    listed = asyncio.run(server.memory_list(fields=["id", "content_preview"]))
    assert set(listed["memories"][0]) == {"id", "content_preview"}
    assert "estimated_tokens" not in listed

    listed_tok = asyncio.run(server.memory_list(fields=["id", "content_preview", "estimated_tokens"]))
    item = listed_tok["memories"][0]
    assert set(item) == {"id", "content_preview", "estimated_tokens"}
    assert item["estimated_tokens"] == estimate_tokens(item["content_preview"])
    assert listed_tok["estimated_tokens"] == item["estimated_tokens"]


def test_fields_projection_for_search_tools(local_db):
    content = "token estimate search fields body " * 20
    _mk(content)
    for call in (
        lambda **kw: server.memory_semantic_search("token estimate search fields", **kw),
        lambda **kw: server.memory_hybrid_search("token estimate search fields", **kw),
    ):
        plain = asyncio.run(call(fields=["content_preview"]))
        assert set(plain["results"][0]) == {"id", "content_preview"}
        assert "estimated_tokens" not in plain

        with_tok = asyncio.run(call(fields=["content_preview", "estimated_tokens"]))
        row = with_tok["results"][0]
        assert set(row) == {"id", "content_preview", "estimated_tokens"}
        assert row["estimated_tokens"] == estimate_tokens(row["content_preview"])
        assert with_tok["estimated_tokens"] == row["estimated_tokens"]

        # score envelope keeps the same rule.
        scored = asyncio.run(call(fields=["score", "estimated_tokens"]))
        entry = scored["results"][0]
        assert set(entry) == {"memory", "score"}
        assert entry["memory"]["estimated_tokens"] >= 0
        assert scored["estimated_tokens"] == entry["memory"]["estimated_tokens"]
