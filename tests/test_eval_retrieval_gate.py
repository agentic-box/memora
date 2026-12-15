"""Item 508: the offline retrieval/gate measurement helpers (no store, no network)."""
import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "eval_retrieval_gate",
    pathlib.Path(__file__).resolve().parents[1] / "scripts" / "eval_retrieval_gate.py")
egate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(egate)


def test_ranking_metrics_perfect_and_worst():
    rel = {1: 2, 2: 1}
    m = egate.ranking_metrics([1, 2, 3, 4, 5, 6], rel)
    assert m["recall@5"] == 1.0 and m["mrr"] == 1.0 and abs(m["ndcg@10"] - 1.0) < 1e-9
    m = egate.ranking_metrics([3, 4, 5, 6, 7, 1], rel)
    assert m["recall@5"] == 0.0 and m["recall@10"] == 0.5 and abs(m["mrr"] - 1 / 6) < 1e-9
    assert m["ndcg@10"] < 0.5


def test_ranking_metrics_no_relevant_is_none():
    m = egate.ranking_metrics([1, 2], {1: 0})
    assert m["recall@5"] is None and m["mrr"] is None and m["ndcg@10"] is None


def test_gate_pr_counts_wrong_abstains():
    items = [(0.1, False), (0.2, False), (0.3, True), (0.05, True)]
    prec, rec, fp = egate.gate_pr(items, 0.25)
    assert (prec, rec, fp) == (2 / 3, 1.0, 1)


def test_best_threshold_keeps_answerable_recall():
    # abstain-worthy queries score low, answerable high, one answerable overlaps
    items = [(0.1, False), (0.12, False), (0.5, True), (0.6, True), (0.11, True)]
    t = egate.best_threshold(items, min_answer_recall=0.99)
    assert t is None or egate.gate_pr(items, t)[2] == 0


def test_split_is_stable_and_both_sides_used():
    ids = [f"q{i}" for i in range(200)]
    a = [egate.split_of(i) for i in ids]
    assert a == [egate.split_of(i) for i in ids]
    assert 60 < a.count("dev") < 140


# ---- fail-closed store opening and input validation (temporary fixtures only) ----

import argparse
import json
import sqlite3

import pytest


def _tmp_db(tmp_path, name="store.db"):
    path = tmp_path / name
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT)")
    conn.execute("INSERT INTO memories (content) VALUES ('x')")
    conn.commit()
    conn.close()
    return path


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("MEMORA_DATABASES", "MEMORA_REPLICAS", "MEMORA_REPLICATION"):
        monkeypatch.delenv(var, raising=False)


def test_open_store_refuses_missing_remote_and_registry(tmp_path, monkeypatch):
    for bad in (None, "", str(tmp_path / "missing.db"), str(tmp_path), "d1://acct/db", "https://h/x.db"):
        with pytest.raises(SystemExit):
            egate.open_store_readonly(bad)
    path = _tmp_db(tmp_path)
    for var in ("MEMORA_DATABASES", "MEMORA_REPLICAS", "MEMORA_REPLICATION"):
        monkeypatch.setenv(var, '{"x": 1}')
        with pytest.raises(SystemExit):
            egate.open_store_readonly(str(path))
        monkeypatch.delenv(var)
    assert not (tmp_path / "missing.db").exists()  # a refusal never creates a file


def test_open_store_is_read_only_and_creates_nothing(tmp_path):
    path = _tmp_db(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    conn = egate.open_store_readonly(str(path))
    assert conn.execute("SELECT count(*) FROM memories").fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO memories (content) VALUES ('y')")
    conn.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def _args(tmp_path, **kw):
    return argparse.Namespace(work=str(tmp_path), queries_file="all_queries.json", **kw)


def _write(tmp_path, name, obj):
    (tmp_path / name).write_text(json.dumps(obj))


def _good(tmp_path):
    _write(tmp_path, "all_queries.json", [{"qid": "a", "query": "q", "tool": "memory_hybrid_search"}])
    _write(tmp_path, "candidates.json", {"a": [{"id": 1, "score": .1, "cosine": .5, "content": "c"},
                                               {"id": 2, "score": .05, "cosine": None, "content": "d"}]})
    _write(tmp_path, "labels.json", {"a": {"1": 2, "2": 0}})


def test_validate_accepts_consistent_inputs(tmp_path):
    _good(tmp_path)
    qs, cands, labels, runs = egate.validate(_args(tmp_path), [])
    assert set(qs) == set(cands) == set(labels) and runs == {}


def test_validate_rejects_missing_label_ids_and_unequal_inputs(tmp_path):
    _good(tmp_path)
    _write(tmp_path, "labels.json", {"a": {"1": 2}})           # candidate 2 has no label
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [])
    _good(tmp_path)
    _write(tmp_path, "labels.json", {"a": {"1": 2, "2": 0}, "b": {"1": 0}})  # extra label qid
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [])
    _good(tmp_path)
    _write(tmp_path, "candidates.json", {"a": []})              # empty pool
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [])


def test_validate_rejects_run_with_other_candidates(tmp_path):
    _good(tmp_path)
    _write(tmp_path, "r.json", {"a": [{"id": 1, "score": 1.0}, {"id": 3, "score": 0.5}]})
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [str(tmp_path / "r.json")])


def test_add_queries_merges_synthetic_and_dedups(tmp_path):
    _write(tmp_path, "queries.json", [{"qid": "a", "query": "real one", "tool": "memory_hybrid_search"}])
    (tmp_path / "far.txt").write_text("foo bar\nreal one\n\nfoo bar\n")
    a = argparse.Namespace(work=str(tmp_path), synthetic=[f"far={tmp_path / 'far.txt'}"])
    egate.stage_add_queries(a)
    out = json.loads((tmp_path / "all_queries.json").read_text())
    assert [q["query"] for q in out] == ["real one", "foo bar"]
    assert egate.source_of(out[0]) == "real" and egate.source_of(out[1]) == "synthetic"


# ---- the abstain signal: absent cosines are unavailable, never an abstention ----

def test_pool_cosine_ignores_none_and_keeps_negative_values():
    assert egate.pool_cosine([{"cosine": None}, {"cosine": 0.4}, {"cosine": 0.2}]) == 0.4
    assert egate.pool_cosine([{"cosine": -0.3}, {"cosine": None}, {"cosine": -0.1}]) == -0.1
    assert egate.pool_cosine([{"cosine": 0.0}, {"cosine": None}]) == 0.0
    assert egate.pool_cosine([{"cosine": None}, {}]) is None   # all missing: unavailable
    assert egate.pool_cosine([]) is None


def test_gate_pr_unavailable_never_abstains_and_equality_answers():
    T = 0.5444804656968488
    items = [(None, False), (T, False), (0.2, False), (None, True), (T, True), (0.1, True)]
    prec, rec, fp = egate.gate_pr(items, T)
    # only the two items strictly below T abstain: one empty (correct), one with a positive (wrong)
    assert (prec, rec, fp) == (1 / 2, 1 / 3, 1)


def test_best_threshold_ignores_unavailable_signals():
    items = [(None, False), (0.1, False), (0.5, True), (0.6, True)]
    t = egate.best_threshold(items, min_answer_recall=0.99)
    assert t == 0.5   # abstains on 0.1 (empty) only; the unavailable one is answered, not abstained


def test_validate_rejects_repeated_ids_and_bad_grades(tmp_path):
    _good(tmp_path)
    _write(tmp_path, "candidates.json", {"a": [{"id": 1, "score": .1, "cosine": .5, "content": "c"},
                                               {"id": 1, "score": .05, "cosine": None, "content": "d"}]})
    _write(tmp_path, "labels.json", {"a": {"1": 2}})
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [])
    _good(tmp_path)
    _write(tmp_path, "labels.json", {"a": {"1": 3, "2": 0}})
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [])
    _good(tmp_path)
    _write(tmp_path, "r.json", {"a": [{"id": 1, "score": 1.0}, {"id": 1, "score": 0.5}]})
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [str(tmp_path / "r.json")])


def test_validate_rejects_run_that_repeats_a_candidate_id(tmp_path):
    # same id SET as the pool, but id 2 listed twice: only the uniqueness check catches it
    _good(tmp_path)
    _write(tmp_path, "r.json", {"a": [{"id": 1, "score": 1.0}, {"id": 2, "score": 0.5}, {"id": 2, "score": 0.4}]})
    with pytest.raises(SystemExit):
        egate.validate(_args(tmp_path), [str(tmp_path / "r.json")])
