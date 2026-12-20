"""Item 523: local usage-aware relevance.

Access tracking writes the local-only memories_access table (never the
replicated memories columns), hybrid ranking gets a bounded importance
boost, tracking failures are swallowed, and read-only paths skip tracking.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time

import pytest

import memora
import memora.storage as storage
from memora import retrieval, server
from memora.tool_profile import READ_ONLY


def _mk(conn, content, **kw):
    return storage.add_memory(conn, content=content, **kw)


def _access_rows(conn, ids):
    marks = ",".join("?" for _ in ids)
    return {
        int(r[0]): (int(r[1]), r[2])
        for r in conn.execute(
            "SELECT memory_id, access_count, last_accessed FROM memories_access "
            f"WHERE memory_id IN ({marks})", list(ids),
        ).fetchall()
    }


def _memory_columns(conn, ids):
    marks = ",".join("?" for _ in ids)
    return {
        int(r[0]): (r[1], r[2])
        for r in conn.execute(
            "SELECT id, access_count, last_accessed FROM memories "
            f"WHERE id IN ({marks})", list(ids),
        ).fetchall()
    }


def test_memory_get_tracks_access_and_returns_incremented_count(local_db):
    with storage.connect() as conn:
        mid = _mk(conn, "memory get tracking probe")["id"]
    first = asyncio.run(server.memory_get(mid))
    assert first["memory"]["id"] == mid
    assert first["memory"]["access_count"] == 1
    second = asyncio.run(server.memory_get(mid))
    assert second["memory"]["access_count"] == 2
    with storage.connect() as conn:
        rows = _access_rows(conn, [mid])
    assert rows[mid][0] == 2 and rows[mid][1]
    with storage.connect() as conn:
        assert _memory_columns(conn, [mid])[mid] == (0, None)


@pytest.mark.parametrize("engine", ["v2", "v1"])
def test_hybrid_search_tracks_each_returned_memory_once(local_db, engine):
    token = "hybridtrackingprobe"
    with storage.connect() as conn:
        a = _mk(conn, f"{token} alpha note")["id"]
        b = _mk(conn, f"{token} beta note")["id"]
    out = asyncio.run(server.memory_hybrid_search(token, limit=5, engine=engine, follow="all"))
    ids = [r["memory"]["id"] for r in out["results"]]
    assert {a, b} <= set(ids)
    assert all(r["memory"]["access_count"] == 1 for r in out["results"])
    with storage.connect() as conn:
        rows = _access_rows(conn, ids)
        assert rows and all(count == 1 for count, _ in rows.values())
        assert all(cols == (0, None) for cols in _memory_columns(conn, ids).values())


def test_semantic_search_tracks_returned_memories(local_db):
    token = "semantictrackingprobe"
    with storage.connect() as conn:
        mid = _mk(conn, f"{token} calibration note")["id"]
    out = asyncio.run(server.memory_semantic_search(token, limit=5, follow="all"))
    ids = [r["memory"]["id"] for r in out["results"]]
    assert mid in ids
    with storage.connect() as conn:
        rows = _access_rows(conn, ids)
        assert rows[mid][0] == 1
        assert _memory_columns(conn, [mid])[mid] == (0, None)


def test_multi_query_hybrid_search_tracks_fused_results(local_db):
    token = "multitrackingprobe"
    with storage.connect() as conn:
        a = _mk(conn, f"{token} alpha note")["id"]
        b = _mk(conn, f"{token} beta note")["id"]
        out = storage.multi_query_hybrid_search(conn, [f"{token} alpha", f"{token} beta"], top_k=5)
        ids = [r["memory"]["id"] for r in out]
        assert {a, b} <= set(ids)
        rows = _access_rows(conn, ids)
        assert rows and all(count == 1 for count, _ in rows.values())
        assert all(cols == (0, None) for cols in _memory_columns(conn, ids).values())


def test_replicated_store_reads_create_no_outbox_rows(tmp_path, monkeypatch):
    from tests.l3_fakes import local_store

    monkeypatch.setattr(storage, "EMBEDDING_MODEL", "tfidf")
    monkeypatch.setattr(memora, "TAG_WHITELIST", set())
    backend = local_store(tmp_path / "local.db", epoch=0)
    monkeypatch.setattr(storage, "STORAGE_BACKEND", backend)
    with storage.connect() as conn:
        mid = _mk(conn, "outboxguardprobe calibration note")["id"]
        before = conn.execute("SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM sync_outbox").fetchone()
        before = (int(before[0]), int(before[1]))
    # Every normal read path runs with sync triggers installed.
    asyncio.run(server.memory_get(mid))
    asyncio.run(server.memory_hybrid_search("outboxguardprobe", limit=5, engine="v2", follow="all"))
    asyncio.run(server.memory_hybrid_search("outboxguardprobe", limit=5, engine="v1", follow="all"))
    asyncio.run(server.memory_semantic_search("outboxguardprobe", limit=5, follow="all"))
    with storage.connect() as conn:
        storage.multi_query_hybrid_search(conn, ["outboxguardprobe"], top_k=5)
        after = conn.execute("SELECT COUNT(*), COALESCE(MAX(seq), 0) FROM sync_outbox").fetchone()
        after = (int(after[0]), int(after[1]))
        assert after == before, "read tracking must not enqueue a D1 outbox row"
        assert _access_rows(conn, [mid])[mid][0] >= 5
        assert _memory_columns(conn, [mid])[mid] == (0, None)


def test_tracking_failure_is_swallowed_and_read_still_returns(local_db, monkeypatch, caplog):
    with storage.connect() as conn:
        mid = _mk(conn, "failureprobe calibration note")["id"]

    def boom(*args, **kwargs):
        raise RuntimeError("simulated tracking failure")

    monkeypatch.setattr(storage, "_write_access_batch", boom)
    got = asyncio.run(server.memory_get(mid))
    assert got["memory"]["id"] == mid
    hybrid = asyncio.run(server.memory_hybrid_search("failureprobe", limit=5, follow="all"))
    assert hybrid["results"]
    semantic = asyncio.run(server.memory_semantic_search("failureprobe", limit=5, follow="all"))
    assert semantic["results"]
    assert "memory access tracking failed" in caplog.text


def test_read_only_connection_and_read_only_session_skip_tracking(local_db):
    with storage.connect() as conn:
        mid = _mk(conn, "readonlyprobe calibration note")["id"]
    ro = storage.STORAGE_BACKEND.connect_read_only()
    try:
        storage.record_memory_access(ro, [mid])
    finally:
        ro.close()
    token = READ_ONLY.set(True)
    try:
        asyncio.run(server.memory_get(mid))
    finally:
        READ_ONLY.reset(token)
    with storage.connect() as conn:
        assert _access_rows(conn, [mid]) == {}


def test_importance_boost_is_capped():
    max_factor = 1.0 + storage.IMPORTANCE_BOOST_MAX
    assert storage.importance_boost_factor({"importance_score": 0}) == 1.0
    assert storage.importance_boost_factor({"importance_score": -5}) == 1.0
    assert storage.importance_boost_factor({"importance_score": 1}) == 1.0
    assert storage.importance_boost_factor({"importance_score": 1e12}) <= max_factor + 1e-9
    assert storage.importance_boost_factor({"importance_score": 2}) > 1.0


@pytest.mark.parametrize("engine", ["v2", "v1"])
def test_clearly_more_relevant_memory_beats_high_importance(local_db, engine):
    token = "relevancecapcalibration"
    with storage.connect() as conn:
        relevant = _mk(conn, f"{token} {token} {token} exact match")["id"]
        for i in range(12):
            _mk(conn, f"{token} calibration filler note {i}")["id"]
        high_importance = _mk(conn, f"{token} tangential gardening tomatoes")["id"]
        conn.execute("UPDATE memories SET importance = 10000 WHERE id = ?", (high_importance,))
        conn.commit()
        if engine == "v2":
            hits = retrieval.search_v2(conn, f"{token} calibration", top_k=20)
        else:
            hits = storage.hybrid_search(conn, f"{token} calibration", top_k=20)
    ids = [h["memory"]["id"] for h in hits]
    assert relevant in ids and high_importance in ids
    assert ids.index(relevant) < ids.index(high_importance)


def test_high_importance_breaks_a_near_tie(local_db):
    with storage.connect() as conn:
        low_id_high_importance = _mk(conn, "neartieprobe exact match")["id"]
        high_id_low_importance = _mk(conn, "neartieprobe exact match")["id"]
        conn.execute("UPDATE memories SET importance = 100 WHERE id = ?", (low_id_high_importance,))
        conn.commit()
        hits = retrieval.search_v2(
            conn, "neartieprobe exact", top_k=5, dense_weight=0,
            identifier_weight=0, decompose=False,
        )
    ids = [h["memory"]["id"] for h in hits]
    # Equal relevance; the newer id would win the tie without the boost.
    assert high_id_low_importance > low_id_high_importance
    assert ids.index(low_id_high_importance) < ids.index(high_id_low_importance)


def test_multi_query_ranking_is_also_capped(local_db):
    token = "multirelevancecap"
    with storage.connect() as conn:
        relevant = _mk(conn, f"{token} {token} {token} exact match")["id"]
        for i in range(12):
            _mk(conn, f"{token} calibration filler note {i}")["id"]
        high_importance = _mk(conn, f"{token} tangential gardening tomatoes")["id"]
        conn.execute("UPDATE memories SET importance = 10000 WHERE id = ?", (high_importance,))
        conn.commit()
        hits = storage.multi_query_hybrid_search(
            conn, [f"{token} calibration", f"{token} calibration match"], top_k=20,
        )
    ids = [h["memory"]["id"] for h in hits]
    assert relevant in ids and high_importance in ids
    assert ids.index(relevant) < ids.index(high_importance)


# --- round 2 review findings ------------------------------------------------

def test_multi_query_tracking_preserves_caller_transaction(local_db, monkeypatch):
    token = "transactionprobe"
    with storage.connect() as conn:
        mid = _mk(conn, f"{token} alpha note")["id"]
        conn.commit()
        original = conn.execute("SELECT content FROM memories WHERE id = ?", (mid,)).fetchone()[0]

        # Success path: tracking is skipped, caller's transaction still rolls back.
        conn.execute("BEGIN")
        conn.execute("UPDATE memories SET content = 'caller pending' WHERE id = ?", (mid,))
        assert storage.multi_query_hybrid_search(conn, [f"{token} alpha"], top_k=5)
        assert _access_rows(conn, [mid]) == {}
        conn.rollback()
        assert conn.execute("SELECT content FROM memories WHERE id = ?", (mid,)).fetchone()[0] == original

        # Failure path: even a tracking failure cannot roll back the caller.
        def boom(*args, **kwargs):
            raise RuntimeError("tracking should not run inside a caller transaction")

        monkeypatch.setattr(storage, "_write_access_batch", boom)
        conn.execute("BEGIN")
        conn.execute("UPDATE memories SET content = 'caller pending two' WHERE id = ?", (mid,))
        assert storage.multi_query_hybrid_search(conn, [f"{token} alpha"], top_k=5)
        assert conn.in_transaction
        conn.rollback()
        assert conn.execute("SELECT content FROM memories WHERE id = ?", (mid,)).fetchone()[0] == original


def test_multi_query_applies_importance_boost_once_after_fusion(local_db, monkeypatch):
    token = "singleboostprobe"
    with storage.connect() as conn:
        a = _mk(conn, f"{token} first exact")["id"]
        fillers = [_mk(conn, f"{token} filler {i}")["id"] for i in range(6)]
        b = _mk(conn, f"{token} eighth important")["id"]

    def mem(mid, score=1.0, importance=1.0):
        return {"id": mid, "content": "", "created_at": "2026-01-01 00:00:00",
                "importance": importance, "importance_score": importance,
                "access_count": 0, "last_accessed": None, "tags": [], "metadata": None}

    unboosted = [a] + fillers + [b]

    def fake_hybrid(conn, query, **kw):
        assert kw.get("apply_importance_boost") is False, "multi-query must fuse unboosted ranks"
        order = unboosted[:]
        # Simulate what an accidental per-query boost would do to the ranks:
        # B jumps from eighth to second on each leg, which would let it beat A.
        if kw.get("apply_importance_boost", True):
            order = [a, b] + fillers
        return [{"score": 1.0 / (i + 1), "memory": mem(mid, importance=(10000.0 if mid == b else 1.0))}
                for i, mid in enumerate(order)][:kw.get("top_k", 10)]

    monkeypatch.setattr(storage, "hybrid_search", fake_hybrid)
    with storage.connect() as conn:
        hits = storage.multi_query_hybrid_search(conn, ["q one", "q two"], top_k=10)
    ids = [h["memory"]["id"] for h in hits]
    assert ids.index(a) < ids.index(b), "B's original fused disadvantage beats its capped boost"


def test_internal_and_discarded_reads_are_not_tracked(local_db):
    token = "internaltrackingprobe"
    with storage.connect() as conn:
        ids = [_mk(conn, f"{token} project hit {i}", project="proj")["id"] for i in range(5)]
        digest = _mk(
            conn, f"{token} digest body", project="proj",
            metadata={"kind": "digest", "project": "proj"},
        )["id"]
        frag = _mk(
            conn, f"{token} document fragment",
            metadata={"type": "document_fragment", "document_key": "doc", "document_index": 0},
        )["id"]
        other = _mk(conn, f"{token} merge source")["id"]

    ctx = asyncio.run(server.memory_context(
        token, project="proj", limit=1, include_digest=True, follow="active",
    ))
    assert ctx["hits"] and len(ctx["hits"]) == 1
    assert ctx["digest"] is not None
    assert asyncio.run(server.memory_delete(frag))["error"] == "protected_fragment"
    assert asyncio.run(server.memory_merge(other, 999999))["error"] == "not_found"

    # Invalid fields fail before any tracking.
    assert asyncio.run(server.memory_get(ids[0], fields=["no_such_field"]))["error"] == "invalid_fields"
    assert asyncio.run(server.memory_hybrid_search(
        token, fields=["no_such_field"], follow="all",
    ))["error"] == "invalid_fields"
    assert asyncio.run(server.memory_semantic_search(
        token, fields=["no_such_field"], follow="all",
    ))["error"] == "invalid_fields"
    with storage.connect() as conn:
        assert _access_rows(conn, ids + [digest, frag, other]) == {}


def test_memory_get_latest_and_history_track_and_overlay_every_returned_copy(local_db):
    with storage.connect() as conn:
        old = _mk(conn, "history probe old lineage note")["id"]
        new = _mk(conn, "history probe new lineage note")["id"]
        storage.add_link(conn, new, old, edge_type="supersedes")

    latest = asyncio.run(server.memory_get(old, follow="latest"))
    assert latest["memory"]["id"] == new and latest["memory"]["access_count"] == 1

    hist = asyncio.run(server.memory_get(new, follow="full_history"))
    root = hist["memory"]
    copies = [root] + list(root.get("history") or [])
    assert {c["id"] for c in copies} == {old, new}
    with storage.connect() as conn:
        rows = _access_rows(conn, [old, new])
    assert rows[new][0] == 2 and rows[old][0] == 1
    for copy in copies:
        assert copy["access_count"] == rows[copy["id"]][0]
        assert copy["last_accessed"] == rows[copy["id"]][1]


def test_locked_store_tracking_fails_fast_and_read_still_returns(local_db, caplog):
    with storage.connect() as conn:
        mid = _mk(conn, "lockedstoreprobe calibration note")["id"]
    blocker = sqlite3.connect(str(storage.STORAGE_BACKEND.db_path))
    try:
        blocker.execute("BEGIN IMMEDIATE")
        started = time.perf_counter()
        got = asyncio.run(server.memory_get(mid))
        elapsed = time.perf_counter() - started
    finally:
        blocker.rollback()
        blocker.close()
    assert got["memory"]["id"] == mid
    assert elapsed < 2.0, f"tracking stalled the read for {elapsed:.2f}s"
    assert "memory access tracking failed" in caplog.text


def test_malformed_negative_access_count_does_not_break_reads(local_db):
    token = "malformedcountprobe"
    with storage.connect() as conn:
        mid = _mk(conn, f"{token} calibration note")["id"]
        conn.execute(
            "INSERT INTO memories_access (memory_id, access_count, last_accessed) "
            "VALUES (?, -1, 'bad')", (mid,),
        )
        conn.commit()
    got = asyncio.run(server.memory_get(mid))
    assert got["memory"]["id"] == mid
    with storage.connect() as conn:
        conn.execute("UPDATE memories_access SET access_count = -1 WHERE memory_id = ?", (mid,))
        conn.commit()
    hits = asyncio.run(server.memory_hybrid_search(token, limit=5, follow="all"))
    assert hits["results"]


def test_cloud_cache_read_does_not_dirty_or_persist_access_rows(tmp_path, monkeypatch):
    from memora import schema
    from memora.backends import CloudSQLiteBackend, LocalSQLiteBackend

    path = tmp_path / "warm-cloud-cache.db"
    local = LocalSQLiteBackend(path)
    with local.connect() as conn:
        schema.ensure_schema(conn)
        conn.execute(
            "INSERT INTO memories (id, content, tags, created_at, importance) "
            "VALUES (1, 'cloud cache probe', '[]', '2026-01-01 00:00:00', 1.0)"
        )
        conn.commit()
    # Simulate an older cloud cache without the local-only tracking table.
    raw = sqlite3.connect(str(path))
    raw.execute("DROP TABLE memories_access")
    raw.commit()
    raw.close()

    cloud = CloudSQLiteBackend.__new__(CloudSQLiteBackend)
    cloud.cache_path = path
    cloud.auto_sync = False
    cloud._is_dirty = False
    cloud._last_hash = None
    cloud._last_sync_check = 0.0
    monkeypatch.setattr(storage, "STORAGE_BACKEND", cloud)
    monkeypatch.setattr(memora, "TAG_WHITELIST", set())

    # Warm schema through the real TrackedConnection wrapper, then clear the
    # expected schema-pass dirty marker before the read under test.
    with storage.connect() as conn:
        assert schema.schema_pending(conn) == []  # local-only table excluded
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='memories_access'"
        ).fetchone() is None
    cloud._is_dirty = False

    got = asyncio.run(server.memory_get(1))
    assert got["memory"]["id"] == 1
    assert cloud._is_dirty is False, "a read must not mark the cloud cache dirty"
    raw = sqlite3.connect(str(path))
    try:
        assert raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='memories_access'"
        ).fetchone() is None
        assert raw.execute(
            "SELECT COALESCE(access_count, 0), last_accessed FROM memories WHERE id = 1"
        ).fetchone() == (0, None)
    finally:
        raw.close()


def test_input_error_does_not_roll_back_caller_transaction(local_db):
    with storage.connect() as conn:
        mid = _mk(conn, "inputerrorprobe alpha note")["id"]
        conn.commit()
        conn.execute("BEGIN")
        conn.execute("UPDATE memories SET content = 'still pending' WHERE id = ?", (mid,))

        def bad_ids():
            yield mid
            raise RuntimeError("input generator failed")

        storage.record_memory_access(conn, bad_ids())
        assert conn.in_transaction
        conn.rollback()
        assert conn.execute("SELECT content FROM memories WHERE id = ?", (mid,)).fetchone()[0] != "still pending"


def test_cloud_cache_existing_counter_ignored_through_context_manager(tmp_path, monkeypatch):
    from memora import schema
    from memora.backends import CloudSQLiteBackend, LocalSQLiteBackend

    path = tmp_path / "seeded-cloud-cache.db"
    local = LocalSQLiteBackend(path)
    with local.connect() as conn:
        schema.ensure_schema(conn)
        conn.execute(
            "INSERT INTO memories (id, content, tags, created_at, importance) "
            "VALUES (1, 'cloud cache existing counter probe', '[]', "
            "'2026-01-01 00:00:00', 1.0)"
        )
        conn.execute(
            "INSERT INTO memories_access (memory_id, access_count, last_accessed) "
            "VALUES (1, 7, '2026-01-02 00:00:00')"
        )
        conn.commit()

    cloud = CloudSQLiteBackend.__new__(CloudSQLiteBackend)
    cloud.cache_path = path
    cloud.auto_sync = False
    cloud._is_dirty = False
    cloud._last_hash = None
    cloud._last_sync_check = 0.0
    monkeypatch.setattr(storage, "STORAGE_BACKEND", cloud)
    monkeypatch.setattr(storage, "EMBEDDING_MODEL", "tfidf")
    monkeypatch.setattr(memora, "TAG_WHITELIST", set())

    with storage.connect() as conn:  # warm schema, clear expected dirty marker
        assert schema.schema_pending(conn) == []
    cloud._is_dirty = False

    with storage.connect() as conn:
        assert schema.schema_pending(conn) == []
        hits = storage.multi_query_hybrid_search(
            conn, ["cloud cache existing counter probe"], top_k=5,
        )
        assert hits
        # The seeded local counter is ignored for overlay, not read as 7.
        assert hits[0]["memory"]["access_count"] == 0
        assert conn.execute(
            "SELECT access_count, last_accessed FROM memories_access WHERE memory_id = 1"
        ).fetchone()[:] == (7, "2026-01-02 00:00:00")
    assert cloud._is_dirty is False, "no write/commit may occur through the wrapper"


def test_local_context_manager_commits_and_rolls_back(local_db):
    with storage.connect() as conn:
        conn.execute("INSERT INTO memories (content) VALUES ('ctx commit probe')")
    with storage.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM memories WHERE content = 'ctx commit probe'"
        ).fetchone()[0] == 1
        mid = conn.execute(
            "SELECT id FROM memories WHERE content = 'ctx commit probe'"
        ).fetchone()[0]
    try:
        with storage.connect() as conn:
            conn.execute("UPDATE memories SET content = 'ctx rolled back' WHERE id = ?", (mid,))
            raise RuntimeError("force rollback")
    except RuntimeError:
        pass
    with storage.connect() as conn:
        assert conn.execute(
            "SELECT content FROM memories WHERE id = ?", (mid,)
        ).fetchone()[0] == "ctx commit probe"


def test_cloud_wrapper_context_exit_commits_and_rolls_back(tmp_path):
    from memora.backends import CloudSQLiteBackend

    path = tmp_path / "cloud-ctx.db"
    setup = sqlite3.connect(str(path))
    setup.execute("CREATE TABLE t (a INTEGER)")
    setup.commit()
    setup.close()
    cloud = CloudSQLiteBackend.__new__(CloudSQLiteBackend)
    cloud.cache_path = path
    cloud.auto_sync = False
    cloud._is_dirty = False
    cloud._last_hash = None
    cloud._last_sync_check = 0.0

    with cloud.connect() as conn:
        conn.execute("INSERT INTO t VALUES (1)")
    try:
        with cloud.connect() as conn:
            conn.execute("INSERT INTO t VALUES (2)")
            raise RuntimeError("force rollback")
    except RuntimeError:
        pass
    check = sqlite3.connect(str(path))
    try:
        assert check.execute("SELECT a FROM t ORDER BY a").fetchall() == [(1,)]
    finally:
        check.close()
