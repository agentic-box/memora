#!/usr/bin/env python3
"""Item 508 phase 1: measure a rerank + abstain gate on top of memora's v2 hybrid search.

OFFLINE and READ-ONLY. Works on a COPY of a store file (never the live DB, never
D1) and on a copy of the read ledger. All private data (queries, memory text,
labels, candidate lists) lives in --work, which must stay out of git.

Stages (each reads/writes JSON files in --work; run them in this order):
  queries      ledger -> queries.json: distinct memory-store search queries (deduplicated by
               text; the ledger keeps only the first 200 characters of a query but hashes the
               whole input, so the stage reports how many queries sit at the 200-char limit)
  add-queries  merge synthetic queries: --synthetic KIND=FILE (one query per line, KIND
               "far" or "near") -> all_queries.json (the evaluated set; tool = synthetic-KIND)
  candidates   --store-copy PATH: baseline search_v2 top --depth (default 20) per query ->
               candidates.json (score, cosine, content)
  (labels)     labels.json = {qid: {memory_id: 0|1|2}} for EVERY candidate id; made outside this
               script (rubric: 2 directly answers / is the record sought, 1 clearly related but
               not the core answer, 0 otherwise; shared project names alone are not relevance)
  (rerank)     scripts/eval_rerank_run.py writes <name>.json per model, over the same pool
  score        metrics for the baseline, the cosine gate and every --runs file; per-source
               (real vs synthetic) abstain results; paired nDCG bootstrap vs baseline
  gates        threshold-free AUC of each abstain signal, per source
  hook         the hook callers' engine (storage.hybrid_search, RRF k=60): counterfactual
               abstain behaviour of their min_score cuts and of the cosine gate on that engine

Every stage that reads labels or runs first validates that queries, candidates, labels and
runs cover the same query ids and the same candidate ids per query, and fails otherwise.

The store is opened ONLY through --store-copy (an existing regular file) with a read-only
SQLite connection and no schema setup; the registry/replication/remote settings
(MEMORA_DATABASES, MEMORA_REPLICAS, MEMORA_REPLICATION) must be unset, or the stage refuses.
Dense leg (same as the server): MEMORA_EMBEDDING_MODEL, OPENAI_EMBEDDING_MODEL,
MEMORA_EMBEDDING_BASE_URL, MEMORA_EMBEDDING_API_KEY.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def _dump(obj, path):
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=1)


def open_store_readonly(path):
    """Read-only connection to an explicit local store COPY; fails closed.

    Never goes through storage.connect()/current_backend(): those pick the backend from
    MEMORA_DATABASES / MEMORA_STORAGE_URI / defaults (a registry, a default path or a remote
    store) and run schema setup. Here the path must be an existing regular file, the
    registry/replication settings must be absent, and the connection is the local backend's
    no-create read-only opener (no schema setup, no writes possible)."""
    if not path:
        raise SystemExit("refusing: --store-copy is required")
    if "://" in str(path):
        raise SystemExit("refusing: --store-copy must be a plain local file path")
    for var in ("MEMORA_DATABASES", "MEMORA_REPLICAS", "MEMORA_REPLICATION"):
        if os.environ.get(var, "").strip():
            raise SystemExit(f"refusing: {var} is set; unset it for offline measurement")
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        raise SystemExit(f"refusing: {path} is not an existing regular file")
    from memora.backends import LocalSQLiteBackend
    return LocalSQLiteBackend(real).connect_read_only()


def pool_cosine(pool):
    """The abstain signal: the largest dense cosine among pool items that HAVE one (items found
    only by the lexical/identifier legs carry None and are ignored). None = unavailable (no pool
    item has a cosine): a gate must never abstain on an unavailable signal."""
    vals = [c["cosine"] for c in pool if c.get("cosine") is not None]
    return max(vals) if vals else None


def source_of(q):
    return "synthetic" if q["tool"].startswith("synthetic") else "real"


def stage_queries(a):
    seen, out, at_limit = set(), [], 0
    with open(a.ledger) as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("tool") not in ("memory_hybrid_search", "memory_semantic_search"):
                continue
            if r.get("store") != a.store or not r.get("query"):
                continue
            if r["query"] in seen:   # same text (the ledger hashes the full input, keeps 200 chars)
                continue
            seen.add(r["query"])
            at_limit += len(r["query"]) >= 200
            out.append({"qid": r["query_hash"], "query": r["query"], "tool": r["tool"],
                        "ts": r["ts"], "ledger_ids": [m["id"] for m in r["memories"]]})
    _dump(out, os.path.join(a.work, "queries.json"))
    print(f"{len(out)} distinct {a.store} search queries; {at_limit} at the 200-char ledger limit")


def stage_add_queries(a):
    qs = _load(os.path.join(a.work, "queries.json"))
    have = {q["query"] for q in qs}
    for spec in a.synthetic or []:
        kind, _, path = spec.partition("=")
        if kind not in ("far", "near") or not path:
            raise SystemExit("--synthetic KIND=FILE with KIND far|near")
        with open(path) as fh:
            for line in fh:
                text = line.strip()
                if text and text not in have:
                    have.add(text)
                    qs.append({"qid": hashlib.sha256(text.encode()).hexdigest()[:16], "query": text,
                               "tool": "synthetic-" + kind, "ts": "", "ledger_ids": []})
    _dump(qs, os.path.join(a.work, "all_queries.json"))
    n = sum(source_of(q) == "synthetic" for q in qs)
    print(f"{len(qs)} queries ({len(qs) - n} real, {n} synthetic)")


def stage_candidates(a):
    from memora.retrieval import search_v2
    qs = _load(os.path.join(a.work, a.queries_file))
    conn = open_store_readonly(a.store_copy)
    out, lat = {}, []
    for q in qs:
        t0 = time.perf_counter()
        res = search_v2(conn, q["query"], top_k=a.depth, min_score=0.0, read_only=True)
        lat.append(time.perf_counter() - t0)
        out[q["qid"]] = [{"id": r["memory"]["id"], "score": r["score"], "cosine": r["cosine"],
                          "content": r["memory"]["content"],
                          "tags": r["memory"].get("tags")} for r in res]
    _dump(out, os.path.join(a.work, "candidates.json"))
    lat.sort()
    print(f"{len(qs)} queries, depth {a.depth}, search p50={lat[len(lat)//2]:.2f}s p95={lat[int(len(lat)*.95)]:.2f}s")


def validate(a, run_paths=()):
    """Fail unless queries, candidates, labels and runs cover the same ids. Returns the data."""
    qs = {q["qid"]: q for q in _load(os.path.join(a.work, a.queries_file))}
    cands = _load(os.path.join(a.work, "candidates.json"))
    labels = _load(os.path.join(a.work, "labels.json"))
    problems = []
    if set(qs) != set(cands):
        problems.append(f"queries vs candidates differ ({len(qs)} vs {len(cands)})")
    if set(cands) != set(labels):
        problems.append(f"candidates vs labels differ ({len(cands)} vs {len(labels)})")
    sizes = {len(v) for v in cands.values()}
    if len(sizes) != 1 or 0 in sizes:
        problems.append(f"pools are empty or unequal sizes: {sorted(sizes)}")
    runs = {}
    for path in run_paths:
        runs[os.path.basename(path).rsplit(".", 1)[0]] = _load(path)
    for q, pool in cands.items():
        ids = {c["id"] for c in pool}
        if len(ids) != len(pool):
            problems.append("a pool repeats a candidate id")
            break
        if q in labels and (ids != {int(i) for i in labels[q]} or len(labels[q]) != len(pool)):
            problems.append("label ids != candidate ids for a query")
            break
    if any(g not in (0, 1, 2) for l in labels.values() for g in l.values()):
        problems.append("a label grade is outside {0, 1, 2}")
    for name, run in runs.items():
        if set(run) != set(cands):
            problems.append(f"run {name}: query ids differ")
            continue
        for q, items in run.items():
            got_list = [c["id"] for c in items] if isinstance(items, list) else list(items["order"])
            if len(got_list) != len(set(got_list)) or set(got_list) != {c["id"] for c in cands[q]}:
                problems.append(f"run {name}: candidate ids differ from the pool")
                break
    if problems:
        raise SystemExit("validation failed: " + "; ".join(problems))
    return qs, cands, labels, runs


def split_of(qid, seed="item508", dev_frac=0.5):
    h = int(hashlib.sha256((seed + qid).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "dev" if h < dev_frac else "test"


# ---- metrics ---------------------------------------------------------------

def ranking_metrics(order, rel, ks=(5, 10)):
    """order: ids best first; rel: {id: grade 0..2}. Returns recall@k, mrr, ndcg@10."""
    relset = {i for i, g in rel.items() if g > 0}
    m = {}
    for k in ks:
        m[f"recall@{k}"] = len(relset & set(order[:k])) / len(relset) if relset else None
    rr = 0.0
    for r, i in enumerate(order, 1):
        if i in relset:
            rr = 1.0 / r
            break
    m["mrr"] = rr if relset else None
    dcg = sum((2 ** rel.get(i, 0) - 1) / math.log2(r + 1) for r, i in enumerate(order[:10], 1))
    ideal = sorted(rel.values(), reverse=True)[:10]
    idcg = sum((2 ** g - 1) / math.log2(r + 1) for r, g in enumerate(ideal, 1))
    m["ndcg@10"] = dcg / idcg if idcg > 0 else None
    return m


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def gate_pr(items, thr):
    """items: [(top_score, has_relevant)]. Abstain when top_score < thr.
    Positive class = 'nothing relevant' (should abstain)."""
    # a None signal (unavailable) never abstains and counts as answered
    ab = lambda s: s is not None and s < thr
    tp = sum(1 for s, h in items if ab(s) and not h)
    fp = sum(1 for s, h in items if ab(s) and h)         # wrongly abstained
    fn = sum(1 for s, h in items if not ab(s) and not h)  # failed to abstain
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    return prec, rec, fp


def best_threshold(items, min_answer_recall=0.95):
    """Highest-F1 threshold on dev subject to keeping >= min_answer_recall of the
    answerable queries (abstaining on a query that has an answer is the costly error)."""
    cands = sorted({s for s, _ in items if s is not None})
    n_ans = sum(1 for _, h in items if h)
    best = (None, -1.0)
    for t in cands:
        p, r, fp = gate_pr(items, t)
        if n_ans and (n_ans - fp) / n_ans < min_answer_recall:
            continue
        f1 = 0.0 if not p or not r else 2 * p * r / (p + r)
        if f1 > best[1]:
            best = (t, f1)
    return best[0]


def stage_score(a):
    qmap, cands, labels, extra = validate(a, a.runs or [])  # labels: {qid: {id(str): grade}}
    runs = {"baseline": None}
    # (c) no new model: same order, but the abstain gate reads the pool's best dense
    # cosine instead of the top fused RRF score.
    runs["gate_cosine"] = {q: {"order": [c["id"] for c in p], "gate": pool_cosine(p)}
                           for q, p in cands.items()}
    runs.update(extra)
    report = {}
    for name, run in runs.items():
        pooled = {}
        per = {"dev": [], "test": []}
        gate = {"dev": [], "test": []}
        gsrc = {}
        for qid, lab in labels.items():
            rel = {int(i): g for i, g in lab.items()}
            pool = cands[qid]
            if run is None:
                order = [c["id"] for c in pool]
                top = pool[0]["score"] if pool else 0.0
            else:  # run: {qid: [{"id","score"}...]} best first, or {"order":[ids],"gate":x}
                items = run[qid]
                if isinstance(items, dict):
                    order, top = items["order"], items["gate"]
                else:
                    order = [c["id"] for c in items]
                    top = items[0]["score"] if items else float("-inf")
            sp = split_of(qid)
            has = any(g > 0 for g in rel.values())
            gate[sp].append((top, has))
            gsrc.setdefault((sp, source_of(qmap[qid])), []).append((top, has))
            if has:
                per[sp].append(ranking_metrics(order, rel))
                pooled[qid] = ranking_metrics(order, rel)["ndcg@10"]
        rep = {}
        rep["pooled_ndcg_by_qid"] = pooled  # ranking is untuned, so dev+test may be pooled
        thr = best_threshold(gate["dev"])
        for sp in ("dev", "test"):
            rep[sp] = {k: mean([m[k] for m in per[sp]]) for k in ("recall@5", "recall@10", "mrr", "ndcg@10")}
            rep[sp]["n_answerable"] = len(per[sp])
            rep[sp]["n_abstain"] = sum(1 for _, h in gate[sp] if not h)
            p, r, fp = gate_pr(gate[sp], thr) if thr is not None else (None, None, None)
            rep[sp].update(abstain_precision=p, abstain_recall=r, wrongly_abstained=fp)
        rep["threshold_tuned_on_dev"] = thr
        rep["signal_unavailable_queries"] = sum(1 for sp in gate for t, _ in gate[sp] if t is None)
        # per source: the abstain gate at the dev-tuned threshold, counts and rates
        rep["by_source"] = {}
        for (sp, src), items in sorted(gsrc.items()):
            n_empty = sum(1 for _, h in items if not h)
            p, r, fp = gate_pr(items, thr) if thr is not None else (None, None, None)
            rep["by_source"][f"{sp}/{src}"] = {
                "n": len(items), "n_no_judged_positive": n_empty, "n_answerable": len(items) - n_empty,
                "abstained_no_positive": sum(1 for sc, h in items if sc is not None and sc < thr and not h) if thr is not None else None,
                "abstained_with_positive": fp, "answered_no_positive": n_empty - sum(1 for sc, h in items if sc is not None and sc < thr and not h) if thr is not None else None,
                "precision": p, "recall": r}
        report[name] = rep
    import random
    base = report["baseline"]["pooled_ndcg_by_qid"]
    for name, rep in report.items():
        cur = rep["pooled_ndcg_by_qid"]
        ids = sorted(base)
        d = [cur[i] - base[i] for i in ids]
        rnd = random.Random(508)
        boots = sorted(sum(rnd.choice(d) for _ in d) / len(d) for _ in range(2000))
        rep["ndcg10_delta_vs_baseline_pooled"] = {"n": len(d), "mean": sum(d) / len(d),
                                                  "ci95": [boots[50], boots[1949]]}
    for rep in report.values():
        del rep["pooled_ndcg_by_qid"]
    print(json.dumps(report, indent=1))
    _dump(report, os.path.join(a.work, "report.json"))


def auc(pos, neg):
    """P(score_pos > score_neg) + 0.5 ties; pos = answerable (should answer)."""
    w = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return w / (len(pos) * len(neg))


def stage_gates(a):
    """Threshold-free gate quality (AUC of 'has a relevant memory' vs 'none') on ALL labelled
    queries, no tuning involved, with a bootstrap CI; overall and per source."""
    import random
    qmap, cands, labels, runs = validate(a, a.runs or [])
    sig = {
        "fused_top": {q: cands[q][0]["score"] for q in labels},
        "max_cosine": {q: pool_cosine(cands[q]) for q in labels},
    }
    for name, run in runs.items():
        sig[name + "_top"] = {q: run[q][0]["score"] for q in labels}
    has = {q: any(g > 0 for g in l.values()) for q, l in labels.items()}
    out = {}
    for name, d in sig.items():
        for src in ("all", "real", "synthetic"):
            qs_all = [q for q in labels if src == "all" or source_of(qmap[q]) == src]
            qs = [q for q in qs_all if d[q] is not None]   # unavailable signals are excluded ...
            unavailable = len(qs_all) - len(qs)             # ... and counted
            pos = [d[q] for q in qs if has[q]]
            neg = [d[q] for q in qs if not has[q]]
            if not pos or not neg:
                out[f"{name}/{src}"] = {"auc": None, "n_answerable": len(pos), "n_abstain": len(neg),
                                        "unavailable": unavailable}
                continue
            rnd = random.Random(508)
            bs = sorted(auc([rnd.choice(pos) for _ in pos], [rnd.choice(neg) for _ in neg]) for _ in range(500))
            out[f"{name}/{src}"] = {"auc": auc(pos, neg), "ci95": [bs[12], bs[487]],
                                    "n_answerable": len(pos), "n_abstain": len(neg),
                                    "unavailable": unavailable}
    print(json.dumps(out, indent=1))
    _dump(out, os.path.join(a.work, "gates.json"))


def stage_hook(a):
    """Counterfactual: the hook callers (claude-plugin/hooks-handlers/session_start.py and
    post_tool_use.py) call storage.hybrid_search (v1: RRF k=60, semantic boost), not search_v2.
    Re-run every query through that engine and report what their min_score cuts and the cosine
    gate would do on it. Query-level truth only (does the v2 judged pool hold a relevant
    memory); the v1 pool is not re-judged. NOT a measurement of what the hooks inject (post_tool_use
    calls are mostly dedup/placement checks); it only shows how the cuts behave on this engine."""
    from memora import storage
    qmap, cands, labels, _ = validate(a)
    conn = open_store_readonly(a.store_copy)
    has = {q: any(g > 0 for g in l.values()) for q, l in labels.items()}
    top, cos = {}, {}
    for q in labels:
        res = storage.hybrid_search_scored(conn, qmap[q]["query"], top_k=a.depth,
                                           min_score=0.0, read_only=True)
        top[q] = res[0]["score"] if res else None      # None: v1 returned nothing at all
        cos[q] = pool_cosine(res) if res else None     # None: no result, or no cosine in any result
    out = {"max_top_score_seen": max(v for v in top.values() if v is not None),
           "queries_with_empty_v1_result": sum(v is None for v in top.values()),
           "queries_with_unavailable_cosine_v1": sum(v is None for v in cos.values()),
           "queries_with_unavailable_cosine_v2": sum(pool_cosine(cands[q]) is None for q in labels)}
    for src in ("all", "real", "synthetic"):
        qs = [q for q in labels if src == "all" or source_of(qmap[q]) == src]
        n_has = sum(has[q] for q in qs)
        row = {"n_answerable": n_has, "n_no_judged_positive": len(qs) - n_has}
        for thr in (0.02, 0.1, 0.15):
            ab = [q for q in qs if top[q] is None or top[q] < thr]
            row[f"v1_min_score_{thr}"] = {"abstained_no_positive": sum(not has[q] for q in ab),
                                          "abstained_with_positive": sum(has[q] for q in ab)}
        if a.cosine_cut is not None:
            ab = [q for q in qs if cos[q] is not None and cos[q] < a.cosine_cut]  # unavailable never abstains
            row[f"v1_cosine_below_{a.cosine_cut}"] = {"abstained_no_positive": sum(not has[q] for q in ab),
                                                      "abstained_with_positive": sum(has[q] for q in ab)}
        out[src] = row
    print(json.dumps(out, indent=1))
    _dump(out, os.path.join(a.work, "hook.json"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["queries", "add-queries", "candidates", "score", "gates", "hook"])
    ap.add_argument("--work", required=True, help="private working dir (not in git)")
    ap.add_argument("--ledger")
    ap.add_argument("--store", default="memora")
    ap.add_argument("--queries-file", default="all_queries.json")
    ap.add_argument("--store-copy", help="existing local COPY of a store file (candidates, hook)")
    ap.add_argument("--synthetic", action="append", help="KIND=FILE (add-queries); KIND far|near")
    ap.add_argument("--cosine-cut", type=float, help="hook: also report this dense-cosine gate")
    ap.add_argument("--depth", type=int, default=20)
    ap.add_argument("--runs", nargs="*", help="score files from rerank candidates")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    {"queries": stage_queries, "add-queries": stage_add_queries, "candidates": stage_candidates,
     "score": stage_score, "gates": stage_gates, "hook": stage_hook}[a.stage](a)


if __name__ == "__main__":
    sys.exit(main())
