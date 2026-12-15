# Rerank + abstain gate on memora retrieval: measurement (Item 508, phase 1)

Question: would a second-stage reranker and/or a "nothing relevant" gate improve on today's
`memory_hybrid_search` (engine v2: BM25-OR + identifier + dense, weighted RRF)? Phase 1 changes no
production behaviour. Everything is offline and read-only, on a copy of one store taken 2026-12-15
(1380 memories). Private data (queries, memory text, labels, candidate lists) stayed out of git.
Tools: `scripts/eval_retrieval_gate.py`, `scripts/eval_rerank_run.py` (stages and inputs are in the
first script's docstring).

**How far to trust this.** The relevance labels are LLM-made (Sonnet judges), judged only on the
baseline's top-20 candidates and only on the first 900 characters of each memory. They are
exploratory, pool-relative evidence, not ground truth; nobody validated them by hand. Two judges
agree on 84% of 500 pairs (kappa 0.65). Only 3 of the 147 real queries have no judged positive in the top-20, so
nearly all evidence about *abstaining* comes from 80 synthetic queries that I wrote. Numbers below
are reported per source for that reason.

## Findings

1. **A reranker does not improve ranking here.** Baseline top-20 is already strong (test MRR 0.90,
   nDCG@10 0.77). Both cross-encoders were slightly worse on nDCG@10 (paired delta over the 166
   queries with a judged positive: -0.027 [-0.054, +0.001] MiniLM, -0.021 [-0.049, +0.008] bge-reranker).
2. **A reranker is costly to host.** The production server has no GPU. bge-reranker-v2-m3 takes
   5.5 s (Apple M1 Metal) / 11.7 s (M1 CPU) per search of 20 documents; MiniLM 0.28 / 0.69 s.
3. **As an abstain signal, the evidence is weak and mostly synthetic.** Pooled AUC looks good
   (0.86 fused score, 0.88 max cosine, 0.92 for either reranker) but that mixes sources:
   within the synthetic queries alone the AUCs are 0.60 / 0.71 / 0.80 / 0.74 (CIs below), and within
   the 147 real queries there are too few with no judged positive (3) to say anything. A gate's measured precision
   on this set says how well it separates "clearly off-topic or near-miss" synthetic queries from real
   leader queries, not how it behaves on real traffic.
4. **The hook callers use a different engine, and their cuts cannot fire as written.** See "Hook
   callers" below. This is the most actionable finding.

## Recommendation (shadow only)

- **Do not add a reranker.** Revisit only if shadow data shows the cosine signal is inadequate.
- **Add a shadow-only abstain signal on the existing dense cosine, no new model, no behaviour change.**
  Rule to log, per search: the *pool* is the engine's candidate list before any `min_score` cut
  (top-20); the signal is the largest dense cosine among pool items that have one; items found only by
  the lexical or identifier legs have no cosine and are ignored; if no pool item has a cosine (dense leg
  missing or failed) the signal is "unavailable" and nothing would be suppressed. "Would abstain" =
  signal < T. Log the raw signal and the would-abstain decision in the read ledger. Candidate T =
  0.5444804656968488 (the observed pool value that maximised dev F1; rule `signal < T`, so a signal exactly equal to T answers),
  a single data point from a noisy search, not a calibrated constant; shadow data should refit it.
  The value is specific to the bge-m3 embedder behind the production endpoint.
- **Callers:** log for hook recall (session_start and post_tool_use), `memory_context` and leader
  `memory_hybrid_search` separately (they differ in query shape).
- **Going live needs a later decision** based on shadow logs: compare the would-abstain decisions (and, for the rerank
  alternatives, their reorder/abstain decisions) with what the callers actually used (read ledger follow-up `memory_get` calls, leader decision ledger),
  plus a leader-audited sample of would-abstain cases. Default enablement is not recommended before that.
- **LLM-judge rerank (b): not recommended.** Estimated cost: about 7.8k input tokens and 170 output
  tokens per search (character counts / 3.5 chars per token, 20 candidates of at most 2000 characters; not
  measured with a tokenizer) = about $8.6 (Haiku-class) to $26 (Sonnet-class) per 1k searches at assumed list
  prices of $1/$5 and $3/$15 per million input/output tokens (check current prices), plus seconds of latency.
  Not run: the labels already come from an LLM judge, so a judge-vs-judge run would be circular, and no
  paid key was created.

## Hook callers (counterfactual)

`claude-plugin/hooks-handlers/session_start.py` and `post_tool_use.py` call `storage.hybrid_search`
(engine v1: RRF k=60 plus a small semantic boost), not `search_v2`. Their cuts (`min_score` 0.02 in
session_start; 0.1 / 0.15 in post_tool_use, where the calls are mostly duplicate/placement checks rather than
recall injection) are on that engine's scale, and the v2 scale is different (v2 uses k=20 and weights
1.5/1.0/1.0). I therefore re-ran all 227 queries through the v1 engine (`hook` stage):

| v1 `min_score` | no-judged-positive queries that return nothing | with-judged-positive queries that return nothing |
|---|---|---|
| 0.02 (session_start) | 0 of 61 | 0 of 166 |
| 0.10 (post_tool_use) | 61 of 61 | 166 of 166 |
| 0.15 (post_tool_use) | 61 of 61 | 166 of 166 |

The largest v1 top score seen over all 227 queries is 0.0606; the reviewer's formula-based upper bound is about 0.077
(even at cosine 1.0), so the 0.1 / 0.15 conclusion rests on the formula, the 0.0606 only illustrates it. So a cut of 0.1 or 0.15 on `storage.hybrid_search` can never pass: those calls
always return nothing. The 0.02 cut returned a non-empty response for all 227 queries here (the top score is at
least 0.02), which says nothing about lower-ranked hits it may still drop. This is a counterfactual on this query set (mostly
leader-style queries, not the hooks' own long queries), but the bound comes from the formula, so it holds
for any query. **LEADER DECISION / follow-up for the leader:** check what the post_tool_use calls with 0.1 /
0.15 are meant to do; as written they look dead.
For reference, a dense-cosine cut of 0.5444804656968488 on the v1 pool would abstain on 30 of the 61 no-judged-positive
queries and 5 of the 166 with a judged positive (real: 1 of 3 and 1 of 144; synthetic: 29 of 58 and 4 of 22).

## Method

- **Queries (227).** 147 real: every distinct `memory_hybrid_search` / `memory_semantic_search` query on this
  store in the read ledger (Item 118 telemetry), deduplicated by text. The ledger keeps only the first 200
  characters of a query but hashes the whole input; 2 of the 147 sit at that 200-character limit; no two queries
  share text or a 100-character prefix. That rules out shared prefixes only; other near-duplicates were not searched for
  and could straddle the dev/test split. Hook recall
  queries cannot be told apart in the ledger (no caller header), so long brief-style queries are under-represented.
  80 synthetic: topics absent from memory and near-misses (adjacent to real topics, never recorded). Their label comes
  from the judges, not from how they were written: 22 of the 80 turned out to have a relevant memory. Result: 61 of
  227 (26.9%) have no judged positive in the top-20 (58 synthetic + 3 real). The 25% must-abstain target is met only
  under the top-20 labels: after the deeper check below, 55 of 227 (24.2%) have none in the top-60.
- **Candidates:** baseline `search_v2` top-20 per query (read-only; production embedder through the same
  embedding endpoint), 20 for all 227 queries. Rerankers reorder these 20; recall is measured inside this pool.
- **Labels:** 0/1/2 by LLM judges (Sonnet, separate contexts, 20-30 queries each), for every (query, candidate)
  pair, candidates shuffled, text cut to 900 characters. Rubric: 2 = directly answers the query or is the record
  sought; 1 = clearly related and would help (same topic/decision/item) but not the core answer; 0 = not relevant,
  shares words only, or another topic; shared project names alone are not relevance. Grades over 4540 pairs:
  0: 3351, 1: 866, 2: 323. Second independent judge on 25 random real queries (500 pairs): 84% agreement on
  relevant/not relevant, Cohen kappa 0.65, 24 of 25 queries agree on "has a relevant memory". Judges reported
  grading from visible text only; one noted it filtered grades for ids outside a query's list.
- **Primary labels vs the deeper check.** All metrics in this document use the primary labels (top-20 only): 61 of 227
  queries (26.9%) have no judged positive. A separate deeper check graded ranks 21-60 (2440 notes, first 900 characters) of
  those 61 with three more judges: 55 still have none in the top-60 (24.2% of 227, **below the 25% target**), 6 have one or
  two grade-1 notes (adjacent topics), none a grade-2. The original dev/test labels were retained; the 25% target is met only
  under the top-20 labels. Sensitivity of the cosine gate (T = 0.5444804656968488) to re-labelling those six as having a
  positive (aggregate counts, all six are queries the gate answers):

  | split / source | six re-labelled | would abstain | no-positive answered (primary -> if re-labelled) |
  |---|---|---|---|
  | test / real | 2 | 0 | 2 -> 0 |
  | test / synthetic | 3 | 0 | 16 -> 13 |
  | dev / synthetic | 1 | 0 | 13 -> 12 |

  None of the gate's abstentions on no-positive queries (dev 1 real + 14 synthetic, test 15 synthetic) is among the six,
  so its abstention precision is unchanged; only its misses shrink. Nothing beyond rank 60 or beyond the first 900
  characters was judged, so "no judged positive" never means "no relevant memory in the store".
- **Split and tuning:** 50/50 by hash of the query id (dev 118 / test 109). The abstain threshold of each signal is tuned
  on dev only (best F1 keeping at least 95% of the queries that have a judged positive) and reported on test. The split and tuning
  are the primary ones and were not changed after the deeper check. Ranking involves no tuning, so ranking deltas are
  pooled over all 166 queries with a judged positive with a paired bootstrap (2000 draws, seed 508).
- **Pool bias:** relevance was judged only inside the baseline top-20, which favours the baseline for ranking.
- **Rerank models and settings:** `cross-encoder/ms-marco-MiniLM-L-6-v2` and `BAAI/bge-reranker-v2-m3` through
  sentence-transformers 6.3.0 / torch 2.15.0 / transformers 5.27.1, fp32 default, max_length 512, memory text cut to 2000
  characters, batch 20, one query's 20 documents per call, model warm. The gate score of a reranker is its top score.
- **Timing samples:** GPU box (RTX-class): all 227 queries; Apple M1 (16 GB, not idle: load average 2-7): the first 40
  queries. CPU utilisation was not measured.

## Results

Test half (n=76 with a judged positive, n=33 with none in the top-20). Abstain thresholds tuned on dev, rule `signal < T`:
fused 0.089921, cosine 0.5444804656968488, MiniLM -2.129486083984375, bge-reranker 0.119062140583992. The abstain signal is
always available on these 227 queries for both engines (0 queries with no cosine in the pool, 0 empty v1 results).

| system | recall@5 | recall@10 | MRR | nDCG@10 | abstain precision | abstain recall | with-positive queries abstained |
|---|---|---|---|---|---|---|---|
| baseline, gate = top fused RRF | 0.53 | 0.75 | 0.90 | 0.77 | 0.63 | 0.30 | 6 |
| baseline, gate = max dense cosine | 0.53 | 0.75 | 0.90 | 0.77 | 0.88 | 0.45 | 2 |
| MiniLM-L6 rerank, gate = top score | 0.49 | 0.75 | 0.86 | 0.73 | 0.85 | 0.52 | 3 |
| bge-reranker-v2-m3 rerank, gate = top score | 0.52 | 0.77 | 0.87 | 0.74 | 0.78 | 0.55 | 5 |

Dev: fused P 0.79 R 0.39; cosine P 0.83 R 0.54; MiniLM P 0.96 R 0.79; bge P 0.89 R 0.86 (tuned there).

**Per source and gate** (no-positive = no judged positive in the top-20; each cell: no-positive abstained / no-positive
answered / with-positive abstained / with-positive answered; thresholds as above):

| gate | real dev (n=79) | real test (n=68) | synthetic dev (n=39) | synthetic test (n=41) |
|---|---|---|---|---|
| fused RRF | 1 / 0 / 2 / 76 | 0 / 2 / 3 / 63 | 10 / 17 / 1 / 11 | 10 / 21 / 3 / 7 |
| dense cosine | 1 / 0 / 1 / 77 | 0 / 2 / 0 / 66 | 14 / 13 / 2 / 10 | 15 / 16 / 2 / 8 |
| MiniLM top score | 1 / 0 / 0 / 78 | 0 / 2 / 2 / 64 | 21 / 6 / 1 / 11 | 17 / 14 / 1 / 9 |
| bge-reranker top score | 1 / 0 / 0 / 78 | 0 / 2 / 3 / 63 | 23 / 4 / 3 / 9 | 18 / 13 / 2 / 8 |

**On the real held-out queries no gate made a correct abstention: the cosine gate made no abstentions at all (recall 0 of 2,
precision undefined); the fused, MiniLM and bge gates abstained only on queries that had a judged positive (3, 2, 3 of 66).**
For the cosine gate, all 15 correct and both wrong held-out abstentions are synthetic queries.

On the 41 held-out synthetic queries: precision / recall are 0.77 / 0.32 (fused), 0.88 / 0.48 (cosine),
0.94 / 0.55 (MiniLM), 0.90 / 0.58 (bge-reranker): rerank signals are somewhat better at the synthetic task, but
n is small (31 no-positive, 10 with-positive).

Threshold-free AUC ("has a judged positive" vs "none"), bootstrap 95% CI; synthetic-only (22 with a positive / 58 without):
fused 0.60 [0.47, 0.74]; cosine 0.71 [0.60, 0.81]; MiniLM 0.80 [0.70, 0.89]; bge-reranker 0.74 [0.63, 0.84].
Real-only has 3 no-positive queries: AUCs 0.65-0.71 with CIs spanning 0.25-1.0, uninformative. Pooled (mixes sources, so
inflated by the fact that real queries come from people who know the topic is stored): 0.86 / 0.88 / 0.92 / 0.92.

### Cost and latency (20 documents per search)

| | where | p50 / p95 | peak memory |
|---|---|---|---|
| baseline v2 search incl. query embedding | warm, offline copy, n=227 | 0.31 s / 0.41 s (production is about 4 s) | |
| MiniLM-L6 | GPU box, n=227 | 12 ms / 13 ms | 1.6 GB RSS (torch) |
| MiniLM-L6 | M1 Metal, n=40 | 0.28 s / 0.31 s | 0.65 GB |
| MiniLM-L6 | M1 CPU, n=40 | 0.69 s / 0.75 s | 0.81 GB |
| bge-reranker-v2-m3 | GPU box, n=227 | 131 ms / 132 ms | 3.5 GB RSS |
| bge-reranker-v2-m3 | M1 Metal, n=40 | 5.5 s / 6.3 s | 0.9 GB |
| bge-reranker-v2-m3 | M1 CPU, n=40 | 11.7 s / 12.9 s | 2.8 GB |
| cosine signal | in process | 0 | 0 |

## Limits

- LLM labels, pool-relative, 900-character view; kappa 0.65 between two judges; no human validation.
- One store, one date; the abstain evidence is 58 synthetic no-judged-positive queries and 3 real ones; on the real
  held-out queries the gate abstained on none.
- Hook-style long queries are not in the ledger; the hook-engine table is a counterfactual on this query set.
- The cosine cut is specific to the production embedder; refit after any embedding change.

## Reproduce

`queries` -> `add-queries --synthetic far=F --synthetic near=F` -> `candidates --store-copy COPY` -> label
`labels.json` -> `eval_rerank_run.py --model ... --name ...` per reranker (same `--work`) -> `score --runs ...` /
`gates --runs ...` / `hook --store-copy COPY --cosine-cut T`. Work files are private and must stay out of git.
The store must be an explicit local copy; the harness refuses a registry, remote or missing path.
