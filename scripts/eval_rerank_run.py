#!/usr/bin/env python3
"""Item 508: run a cross-encoder reranker over candidates.json (see eval_retrieval_gate.py).

Writes <work>/<name>.json = {qid: [{"id", "score"}...]} best first, and
<name>.timing.json with per-query latency (query + top-N documents, model warm).
--device cuda|mps|cpu. Reads private data from --work only (never in git).
"""
import argparse, json, os, resource, time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--depth", type=int, default=20)
    ap.add_argument("--max-chars", type=int, default=2000)
    ap.add_argument("--max-length", type=int, default=512)
    ap.add_argument("--limit", type=int, default=0, help="only the first N queries (latency sampling)")
    a = ap.parse_args()
    from sentence_transformers import CrossEncoder
    cands = json.load(open(os.path.join(a.work, "candidates.json")))
    queries = {q["qid"]: q["query"] for q in json.load(open(os.path.join(a.work, "all_queries.json")))}
    t0 = time.perf_counter()
    model = CrossEncoder(a.model, device=a.device, max_length=a.max_length)
    load_s = time.perf_counter() - t0
    qids = list(cands)[: a.limit or None]
    model.predict([(queries[qids[0]], "warm")] * 2)  # warm-up
    out, lat = {}, []
    for qid in qids:
        pool = cands[qid][: a.depth]
        pairs = [(queries[qid], c["content"][: a.max_chars]) for c in pool]
        t = time.perf_counter()
        s = model.predict(pairs, batch_size=a.depth)
        if a.device == "cuda":
            import torch; torch.cuda.synchronize()
        lat.append(time.perf_counter() - t)
        out[qid] = sorted(({"id": c["id"], "score": float(x)} for c, x in zip(pool, s)),
                          key=lambda r: -r["score"])
    lat.sort()
    json.dump(out, open(os.path.join(a.work, a.name + ".json"), "w"))
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    timing = {"model": a.model, "device": a.device, "depth": a.depth, "n": len(lat), "load_s": load_s,
              "p50_s": lat[len(lat) // 2], "p95_s": lat[int(len(lat) * .95)],
              "peak_rss_mb": rss / (1024 * 1024 if os.uname().sysname == "Darwin" else 1024)}
    json.dump(timing, open(os.path.join(a.work, a.name + ".timing.json"), "w"), indent=1)
    print(timing)


if __name__ == "__main__":
    main()
