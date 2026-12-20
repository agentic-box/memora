# Changelog

Release notes for memora, newest first.

CONSOLIDATED 2026-08-22 from four version-stamped files
(RELEASE_NOTES_0.3.0.md .. RELEASE_NOTES_0.3.3.md). Those grew one per release
and could not be linked to from anywhere stable -- a link to
RELEASE_NOTES_0.3.2.md is stale the day 0.3.3 ships. This file has a fixed
name, so README, docs and issues can point at it and never rot.

The content was CONCATENATED rather than discarded: git tags exist for every
version, but the GitHub releases page only carries 0.3.2 and 0.3.3, so the
0.3.0 and 0.3.1 notes lived nowhere else. Add new releases at the top.

## Unreleased

## 0.5.7.21 — 2026-12-20

- **Token estimates in read responses (Item 530).** `memory_get`, `memory_list`, `memory_list_compact`, `memory_semantic_search`, `memory_hybrid_search` and `memory_context` now report `estimated_tokens` per returned memory/hit/digest (estimated from the preview or full content actually returned) and a top-level `estimated_tokens` total for the returned payload. The heuristic is `ceil(len(text.encode("utf-8")) / 4)`, dependency-free with roughly 25-30% error on English prose and larger error (commonly 40-50%) on non-Latin scripts and emoji; it is a reporting signal only, computed at response time with no storage or schema change. Under an explicit `fields` projection the output is unchanged unless `estimated_tokens` is requested in `fields`; `memory_context` keeps its character budget unchanged.

## 0.5.7.20 — 2026-12-20

- **Embedding endpoint failover (Item 527).** New optional atomic pair `MEMORA_EMBEDDING_FALLBACK_BASE_URL` + `MEMORA_EMBEDDING_FALLBACK_API_KEY` (both set and non-empty, or neither; unset leaves behaviour unchanged). With a fallback configured, the primary uses a short timeout with no SDK retries; a connection error or timeout (never a request-caused 4xx) replays the same single or batch request on the fallback, and the primary is skipped for a brief cool-down before being tried again. A fallback whose returned dimension differs from the primary’s observed or the store’s configured/stored dense dimension is refused with a clear error and no vector is written, so stores cannot mix dimensions. Strict mode and the existing failure behaviour apply after both endpoints fail. Health and the deploy preflight report which endpoint is in use; README documents the configuration.

## 0.5.7.19 — 2026-12-20

- **Usage-aware retrieval, phase 1 (local only, Item 523).** `memory_get`, `memory_hybrid_search` (v1 and v2), `memory_semantic_search` and `multi_query_hybrid_search` now record a batched access increment for the memories they return, in a local-only `memories_access` table (not in `SYNC_TABLES`, so reads never enqueue an outbox row or write D1; D1 and read-only connections/sessions skip tracking). A tracking failure is logged and swallowed. Hybrid ranking (single and multi-query) applies a bounded multiplicative boost from `importance_score` of at most +10%, enough to break near-ties without overriding a clearly more relevant result.

## 0.5.7.18 — 2026-12-07

- **`GET /api/v1/{store}/health?include=memory_count` adds the store's `memory_count` (Item 446).** The total number of memories, for the clmux sidebar MEMORY row. It is an opt-in extension: the frozen v1 health schema forbids unknown fields, so a request without `include=memory_count` gets exactly the contract's body, warm count or not, and starts no count. With the opt-in (token required as always) the count is computed off the request path: a single-flight background thread attempts it at most once per 60 s per store, and a health call never waits for it. If an attempt fails, the last successful total is still reported until it is 5 minutes old, then the field is dropped; it is also absent for an unknown store or before the first success. The readiness path is unchanged. Runtime note: `contracts/memora-api/v1` is byte-identical and does not list the field or the query parameter; clients must treat `memory_count` as optional, and an older server ignores the parameter.

## 0.5.7.17 — 2026-11-10

- **Read-only MCP endpoint `/mcp-read[/<db>]` (Item 267).** Enforces "workers never write memora" in the server, not only in the skill. Same db routing, pre-session guard, process and store as `/mcp/<db>` (one writer, one D1 outbox); on this path `tools/list` returns only `READER_TOOLS` (`memory_semantic_search`, `memory_hybrid_search`, `memory_list_compact`, `memory_get`, `memory_related`, `memory_stats`) and any other `tools/call` is refused with a JSON-RPC error before it runs. A session cannot be reused across `/mcp` and `/mcp-read` (404). `/mcp` is unchanged. Registry deployments only. Switching worker folders to `/mcp-read/<store>` is the operator's change. A guard test requires every registered tool to be a reader tool or listed with a reason.

## 0.5.7.16 — 2026-11-10

- **`memory_context` is now a `leader` tool (Item 266).** 0.5.7.15 shipped `memory_context` hidden by the leader/agent profiles: `memora/tool_profile.py` allow-lists tools and the new tool was in neither set, so the live `leader`-profile server pruned it. It is now in `LEADER_TOOLS` only (leader 20 tools; agent stays 12, workers do not get it). A guard test fails when a registered tool is in neither profile nor an explicit exclusion list with a reason.

## 0.5.7.15 — 2026-11-09

- **`memory_context` (Item 263): one call for the context of a brief or decision.** Returns the newest active project digest (`metadata.kind="digest"`, full content or a prefix of at most half the budget; `null` when there is none) and up to `limit` (default 25) compact hits in retrieval v2 rank order, each `{id, score, preview, tags, created_at, item?}`, within `budget_chars` (default 12000; hits stop before the next would overflow and `truncated` is true). Digest memories are never in `hits`. Same filters as `memory_hybrid_search`. Call it once at the start of a brief or decision, then `memory_get` for the full content of the hits that matter. Read-ledgered. Registered under the `full` tool profile only; adding it to `leader`/`agent` is a separate change.

## 0.5.7.14 — 2026-11-09

- **Retrieval v2 is the default search (Items 260 and 262).** `memory_hybrid_search` now defaults to `engine="v2"`: a bm25-ranked OR keyword leg, exact lookup of identifiers in the query (Item N, ids, paths, snake_case/camelCase names, SHAs, versions) and the dense leg, fused by weighted RRF. On the hard query set R@10 rose from 0.49 to 0.76. `engine="v1"` stays available and unchanged. The result shape is the same (`{score, memory}`); `score` is now the v2 fused ranking value (about 0 to 0.2, only meaningful for ordering within a response), and `semantic_weight` is ignored by v2. `memory_digest`, the `memora search` CLI command and `memora-tidy-eval` read through v2 too. Still on v1, by design: write-path similarity (absorb dedup, supersede checks, crossref linking); `memory_semantic_search`; the `/v1/search` REST endpoint (its byte-frozen contract fixes `mode: "hybrid-v1"` and cosine as the relevance signal, so v2 there needs a new contract version), which also serves any client reading through it; and the graph UI chat (`multi_query_hybrid_search`, which needs a multi-query v2 design).

## 0.5.7.13 — 2026-11-08

- **`memora-tidy-eval` (Item 258): the tidy retrieval check.** Runs a private, git-ignored query set against a read-only store copy through the real hybrid search (`follow="active"`, top 5), unscoped and scoped by project, and reports recall@5, MRR and a digest-first check; `--compare before.json after.json` prints per-query and total deltas. An expected memory that was superseded counts as hit by its live successor, resolved at the leaves of the supersession graph (both `superseded_by` chains and forward-only `supersedes` edges); a retired predecessor never counts. It writes nothing (no ledger, no access counts), calls no model, and stops rather than report keyword-only results when the query embedding is unavailable. `scripts/tidy/queries.json.example` shows the format; see `docs/tidy.md` "Measuring".
- **`memora-tidy --apply` writes the project digest (Item 259).** `bootstrap_digest`, `replace_digest` and `repair_digest` create the sealed digest as a new memory (embedding computed like any create, no model call, no automatic links) and supersede the old one with guarded edges, never deleting it. Digest steps are approved by id only, deferred when a dependency did not commit, refused when a citation is symbolic or no longer a live memory of the project, and a rerun creates nothing. `set_project`/`retag` no longer report the store's own derived `hierarchy` as an anomaly.

## 0.5.7.12 — 2026-11-08

`memora-tidy` digest fixes from the second look at the real clmux report (Item 256). Still dry run only.

- **The digest covers the notes instead of summarising them.** The prompt asks for every current decision, follow-up and constraint, requires item records and decisions to appear in a current or `Overtaken` line, and forbids dropping a decision silently (the real run wrote 9 lines against a cap of 40). New `digest_coverage` in the report lists how each included item record and decision was placed; fewer placed than `digest_min_coverage` (default 0.5, at most the line cap) flags the digest thin and adds a `thin_digest` review row.
- **Each line must say what its quote says.** One extra Haiku call (`digest_check`) reads all lines against their cited notes; unsupported lines are dropped and listed in `rejected`. It fails open and says so (`digest_fidelity.status: unchecked:<why>`). It is reserved with the digest call, so cluster work may use `max_llm_calls - 2`.
- **`memora-tidy --apply` (Item 255), metadata-only:** writes the sealed report's `set_project`, `link` and add-only `retag` steps, chosen by a separate decisions file (`approve`, `reject`, and `approve_ops` with a `min_confidence`; a reject always wins, `needs_approval` steps by id only). Each step is re-checked against the store (state sha, still no project, protection read now, retired, existing edges). Writes use the store's normal path with **no embedding computed**, no content change, no model, no delete (`update_memory(embed=False)`, new internal flag); the D1 outbox gets `U` rows only. Merges, retires and the digest steps are listed as not supported and never written. Result file next to the plan; a rerun applies nothing new. The unit and run scripts never contain `--apply` (tested). See `docs/tidy.md`.

## 0.5.7.11 — 2026-11-08

`memora-tidy` fixes from the first real clmux report (Item 254). Still dry run only.

- **Project backfill:** `memora-tidy --backfill` reports `set_project` proposals for live memories with no `metadata.project` (928 of 1,236 in the real store). Deterministic signals first (project-prefixed tags, an item record's `metadata.repo`, paths that exist in one project's dream mirror tree (`mirrors`, read-only), that only one project's labelled memories mention, or that a configured `repo_paths` prefix covers); Haiku decides only ambiguous cases and may answer "unknown". Never overwrites a project; protected and item-record memories are included but listed apart; capped by `max_backfill` (200). Report plus validator (`validate_set_project`, `revalidate_step`); no apply.
- **Digest no longer presents overtaken decisions as current:** each digest candidate is given the newer memories on its topic (shared reference or rare words); the writer must drop a decision a newer memory completes or contradicts, or move it to an `Overtaken` section citing both ids. Every candidate with newer memories is listed in `digest_flags`; overtaken lines become `review[]` retire-or-contradiction candidates, never auto-retired.
- **Digest input reserves a share for the newest memories** (`digest_recent_share`, default 0.33) before filling by rank and read count; recorded in `digest_input`.
- A rejected cluster gets **one repair call** with the validator's error (counted against `max_llm_calls`); it still fails closed.

## 0.5.7.10 — 2026-11-08

`memora-tidy`: the tidy pass, dry run only (Item 252, design in `docs/tidy-design.md`).

- Clusters the live memories of one project (stored embeddings recomputed as cosine, shared references, typed edges, shared tags; `related_to` is never evidence) and has a judge propose merge, retire, link, retag, keep or a flagged contradiction per cluster, plus one `kind: digest` memory per project. Haiku groups and tags, Sonnet writes merged text and the digest, both through Claude Code (`claude -p`); the models are config values.
- A merge is a proposal checked statement by statement: every source statement must be kept word for word, be an exact duplicate of a kept one, or be held for explicit approval; containment is never a duplicate. Item records, decisions, procedures and digests are never merged or retired. Contradictions are flagged and freeze their members.
- Writes a sealed report (`tidy-1`, digest like dream's plan) with sealed bodies, symbolic ids (`@c1`), per-step write charges (merge 1+2N) and caps. **No store write and no `--apply`**: it reads a store copy only. Shares dream's run lock. Apply-time guards (`revalidate_step`, `check_edge_phase`, `substitute_symbols`, `load_tidy_plan`) exist and are tested for the later apply phase.
- Weekly systemd user unit and timer in `scripts/tidy/` (never `--apply`). See `docs/tidy.md`.

## 0.5.7.9 — 2026-11-08

`memora-dream` can run its judge through Claude Code (Item 250), because gpt-4o-mini returned malformed answers for 15% of memories on the full run.

- `MEMORA_DREAM_JUDGE=claude-code` runs `claude -p` (model from `MEMORA_DREAM_MODEL`, e.g. `haiku`) on the user's Claude subscription. Unset or `openai` keeps the OpenAI judge exactly as before; unknown values are refused; no fallback either way.
- The child has no tools, MCP servers, hooks, settings or saved session, runs in an empty temp dir in its own process group (killed whole on timeout), and has `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `OPENAI_API_KEY` removed. Claude Code's token is never read or reused. See `docs/dream.md`.

## 0.5.7.8 — 2026-11-07

`memora-dream` is much stricter about calling a note wrong (Item 244, after the first live dry run of 0.5.7.7 flagged true notes). The rules are heuristics that fail closed; a leader still reviews every proposal.

- Absence is never `wrong` by default. A reference that is not found is `missing` (reported, never corrected). `wrong`/`stale` needs a membership construction that joins that very reference to the repository the evidence came from ("<ref> is tagged in the <repo> repo", "tagged <ref> in this repo", "landed on dev as <ref>"), with no negation, history or other subject; a repository name merely nearby does not count.
- Pre-squash and review-round commits (`squash of X`, `round N`, `PASS` lines), references whose context names another project (`ghostty`, `upstream`, `pin`, ...) and bare file names that are not a path are `unverifiable`.
- A proposed correction is dropped, with its reason in `correction_rejected`, when it contains the judge prompt envelope, is not a full rewrite, or removes most of the note. Corrections are **off by default**: set `"corrections": true` in the dream config to get `supersede` proposals.
- `--apply` honours the config (no supersede unless corrections are on), re-checks each correction and its claims, and refuses a plan made by an older version (`rules` field); run a new dry run.

## 0.5.7.7 — 2026-11-07

The "dreaming" pass: re-check the REFERENCES in stored memories against their sources (Item 242). It checks that the commits, tags, files and item numbers a note mentions exist; it does not verify behaviour or assertions and writes no "verified" stamp (the metadata is `references_checked`).

- `memora-dream` (`python -m memora.dream`) picks a bounded batch of memories, extracts the claims a source can settle (commit SHAs, version tags, "Item N", repo file paths, clmux message ids), gathers evidence from read-only mirror clones (plumbing git only, no build or test) and an optional message-history command, and has an LLM judge each claim as `confirmed`, `stale`, `wrong` or `unverifiable` against ONLY that evidence. Volatile facts, item records and decisions, and frequently read memories (from the read ledger) are checked first.
- The default is a **dry run**: it reads the store and writes a report (also the plan) to `--out`. `--apply --plan FILE` applies exactly that report and only ever adds: `references_checked` metadata, a corrected memory with a `supersedes` edge (an item record, read at write time, gets `related_to`), `related_to` edges for near-duplicate candidates, and dangling-link notes. Every write re-reads the memory and uses `expected_row`. It never deletes a memory, edits content in place or removes an edge, and runs no LLM and no git.
- Fails closed: no judge, an exception, or ANY deviation from the exact answer schema (missing, unknown, repeated or non-string id, extra key) makes every claim of the memory `unverifiable`; a quote that is not in the supplied evidence does the same for that claim, and a failed negative (a git error, or "not found" in a mirror not fetched this run) is unknown, not evidence. The judge sees the whole note, its metadata and a modality hint, and may call a reference wrong only when the note asserts it exists; open tasks and proposals are never wrong for a file they have yet to create. There is no default model (`MEMORA_DREAM_MODEL` is required) and no fallback provider.
- Hard limits: one run at a time (file lock), `nice` / `ionice`, caps per run on memories, LLM calls, wall time and writes, and a mirror-size cap checked before every fetch. Scheduled-job templates and the runbook are in `docs/dream.md`; nothing installs them.

## 0.5.7.6 — 2026-10-21

A read effectiveness ledger (Item 118), off by default.

- `MEMORA_READ_LEDGER=<path>` makes the server append one JSON line per `memory_hybrid_search`, `memory_semantic_search`, `memory_list`, `memory_get` and `memory_related` call (time, caller label, store, tool, query hash and the first 200 characters of the query, returned ids and `updated_at`, count, latency). No memory content, tags, metadata or tokens. The line goes to a bounded queue and one writer thread, so a slow or failing disk never delays or fails a read (a full queue drops lines, one warning); the live file and its one rotation together stay under a byte cap (default 20 MiB). `scripts/deploy-memora-all.sh` takes an optional `DEPLOY_READ_LEDGER_DIR` (bind-mounted at `/ledger`, never the data volume), which makes the remote parameters 28.
- `scripts/memora-ledger` keeps the leader's decision ledger (`draft`, `label`, `missed`, `read-back`) and prints the `report` that joins it with the telemetry. See `docs/read-ledger.md` for what is logged and the decision rule.

## 0.5.7.5 — 2026-10-20

A d1:// primary refuses to start when D1 read replication is on (Item 110).

- Opening a d1:// database as the primary reads `read_replication.mode` from the D1 REST metadata (the same parser the shadow applier uses). Anything other than `disabled`, including a mode that cannot be read, refuses startup and names the database id. `MEMORA_D1_ALLOW_READ_REPLICATION=1` starts anyway and logs a warning. The same check covers add-store bootstrap and `local_primary.py compare`. The replicator is unchanged: its D1 connection is a write-only replica target. A metadata error whose own text is empty still refuses (startup does not treat it as a transient pre-warm warning). The refusal drops the account id and the token when that error included them.
- This item checks add-store bootstrap and `local_primary.py compare` only, by leader decision. The permission probe, rollback, resume, shadow-night, verify-replication, and embedding preflight are an unchecked follow-up: neither exempt nor claimed safe.

memora-all recovers by itself (Item 108).

- On 2026-10-17 a `docker kill` of every container on the deploy host left memora-all down until it was restarted by hand: a kill counts as a manual stop, so `--restart unless-stopped` never restarted it, and the container had no health check. The probe is the authority: liveness is `GET /health` answering, never the runtime's state.
- `scripts/deploy-memora-all.sh` gives the container a Docker HEALTHCHECK on its own `/health` (interval 30 s, timeout 10 s, 3 retries, start period 120 s) and installs a watchdog service on the deploy host after the new container is verified (`scripts/install_memora_watchdog.sh`: a systemd user service `memora-watchdog-<container>`; a deploy that verified a container but could not install it fails).
- `scripts/memora_watchdog.py` (the macOS launchd supervisor) now also supervises a Docker/Podman container (`MEMORA_WATCHDOG_RUNTIME`), pauses while a **hold** is set (`hold|release --container C`, expires by itself, default 45 min; the deploy holds before it stops the container and releases after verification; `switch-embedding-host.sh` too), and gives up after `MEMORA_WATCHDOG_MAX_RESTARTS_PER_HOUR` attempts in a rolling hour (alert once, no further action until `/health` answers; 0 = no cap, the launchd default). It can only send inspect, stop, kill, start and unpause to the runtime: never create, run, rm or anything on a volume.
- `scripts/memora_watchdog_alert_clmux.sh` sends one clmux message on each restart attempt and on giving up to `MEMORA_WATCHDOG_ALERT_TO` (from `~/.config/memora/watchdog.env`; no default recipient is tracked; token-like strings redacted; unreachable clmux is logged and ignored). The sender is unverified until clmux can attribute a non-interactive service: the message arrives as clmux's "unknown sender" and says so in its text. Rehearsed on the deploy host with a scratch container: kill restarted in 26-28 s, a 503 process in 38 s, a hung process in 97 s, a hold respected, the cap reached and the alert delivered.

## 0.5.7.4 — 2026-10-18

Absorb leaves item records alone, and a retired memory says why (Item 104).

- `memory_absorb` never supersedes an item record (`metadata.kind = "item-record"` or tag `item-record`), whatever the verifier says and whatever the fact's type: the gate returns `related` with `gate: "protected"`, the fact is still written and linked `related_to`. A leaf that becomes an item record between the gate and the write is re-gated. Structured todos and issues were already protected by the type boundary (memora issue 1126), which the plain-typed item records bypassed.
- Deleting any version of a supersession lineage retires every version; this is unchanged and is now documented. `memory_get` (default `follow=latest`) on a retired id answers `not_found` with `retired: true` and a message naming the delete ("retired by deleting #N"); `follow=all` reads it. A `supersedes` edge added to a retired id does not restore it (the reported retired-lineage case). Rows retired by earlier deletes carry no deleting id and say so. No stored row is rewritten; only the reason text of lineage members retired from now on carries `(lineage of #N)`.

## 0.5.7.3 — 2026-10-17

The replicator token no longer defaults to the D1 read token, and a replicator that cannot write is caught at deploy time (Item 99).

- `scripts/deploy-memora-all.sh`: `DEPLOY_D1_REPLICATOR_TOKEN_FILE` defaults to `cloudflare-api.token` (write-capable), not `d1-read.token`. After the 2026-10-17 deploy the replicator of every store ran with the read-only token (D1 400, code 7500, backoff) while the deploy reported all stores verified, because nothing was pending.
- The six `DEPLOY_*_TOKEN_FILE` names are now optional keys of `instances/deploy.env` (the environment variable wins), validated as plain file names.
- The write-mode replicator sends one no-op write at start, after its halted and replica checks and inside the store's write gate (the allow-listed `DELETE FROM memories WHERE id = NULL`: `= NULL` is never true, so it matches no row whatever D1 holds; D1 is assumed to refuse it for a read-only token, from Cloudflare's documentation and the 2026-10-17 production code 7500, not measured) and reports `write_probe` in its status: `ok`, `refused` (D1's definite code 7500) or `unproven` (any other outcome, retried every 30 s). The deploy fails a store on `refused`; on `unproven` it prints "write capability unproven" as a warning, never as success. `scripts/d1_permission_probe.py` (in the image) can measure the refusal on a throwaway `memora-probe-*` D1 database; it has not been run.
- `local_primary.py bootstrap-d1` (step 1 of `add_store.sh`) refuses when the replicator token is the read token.

## 0.5.7.2 — 2026-10-16

The add-store tooling accepts the production credential layout (Item 97).

- `lp.load_credential_file` (every credential/token file of the operator tools: `bootstrap-d1`, the admin and health token files, `verify-replication`, the copy tool) no longer refuses a 0600 file owned by another uid when it sits on a read-only mount, the deploy's `/run/secrets/memora` read by memora-all as root (found in the first production run of `add_store.sh`, which stopped at step 1 with "not owned by this user"). The mode must still be exactly 0600, symlinks and non-regular files are still refused, and on a writable path the owner must still be the reading (effective) uid, root included.

## 0.5.7.1 — 2026-10-16

Add-store tooling (Item 95); deploying this build is what lets `scripts/add_store.sh` run (it refuses on a v0.5.7 image).

- Add a new, empty store to memora-all, and copy memories into it (Item 95; `docs/add-store-runbook.md`). `local_primary.py bootstrap-d1` gives a pinned, brand-new, empty D1 database exactly the app's own schema (a statement guard refuses everything `ensure_schema` does not send), `pre-freeze` / `clear-freeze` manage the persisted freeze of a store before it is first served, `scripts/add_store.sh` prepares the store up to the unchanged `cutover_store.sh`, and `scripts/copy_memories.py` copies memories between stores through the destination's running server (provenance markers, idempotent, links last, source read-only). `scripts/rehearse_add_store.sh` is the podman rehearsal (local stores only). The image now also carries `scripts/copy_memories.py`; `local_primary.py bootstrap-status` / `verify-replication` and `add_store.sh --verify-first-write` prove the preconditions and the first replicated write.

- Cutover backups of `instances/all.env` can no longer leak into a commit. `scripts/cutover_store.sh --apply-env` writes its 0600 backup to `DEPLOY_BACKUP_DIR` (new `instances/deploy.env.example` key; default `~/memora-backups/cutover-env`, created 0700) and refuses a directory inside the checkout. `.gitignore` also covers `instances/*.bak*`, `instances/*.env.*` (the committed examples stay tracked) and `.mcp.json.bak*`, so a hand-made copy of a local config cannot be `git add -A`-ed either.

## 0.5.7 — 2026-09-25

`/api/v1` absorb writes are real on local-primary stores (API2).

- `POST /api/v1/<store>/absorb` runs the L4 transactional absorb and is exactly-once: a claim in `api_idempotency` plus a fenced `done` row written in the same transaction as the effects; the same key and request replays the stored response, a live claim answers 409 `in_progress`, a different request under the same key answers 409 `key_conflict`, and an expired claim is taken over with `fence+1`.
- `/health` reports `writes: "transactional"` for a local SQLite primary; D1 and read-only stores stay `unsupported` and the absorb route still 501s there.
- Tags `landing`, `clmux` and `memora` are in `DEFAULT_TAGS`; the deploy smoke asserts `writes=transactional` when a smoke token exists.

## 0.5.6 — 2026-09-25

The deploy can turn on the `/api/v1` JSON API (API1).

- `deploy-memora-all.sh` sets `MEMORA_API_TOKENS_FILE` when `api-tokens.json` (sha256 digests only) is in the secrets dir; the smoke check then requires 401 without a token and, with an optional `api-smoke.token`, 200/403 per store. Without the file the API stays off (404), as before.
- New `scripts/mint_api_token.sh`: mints a token into a new 0600 file and adds its digest to `api-tokens.json`; prints nothing.
- The tokens file may be owned by another user when it sits on a read-only mount (rootful docker reads the operator's file as root); every other check stays.
- An unset `MEMORA_API_TOKENS_FILE` is logged at INFO, not ERROR (issue 1131).

## 0.5.5

Pages viewer crash fixes, matching memora-all's graph handling.

- The Pages `/api/graph` no longer answers 500 on unusual stored values (keys like `constructor` or `__proto__`, `null` tags or metadata, malformed paths); it handles them exactly as memora-all does. Ships with the next Pages deploy.
- Flaky tests made load-independent.

## 0.5.4

memora-all's graph API returns exactly what the Pages viewer returns.

- `/api/graph` is now built by a port of the Pages code (`memora/graph/payload.py`): document fragments with `?docs=1`, typed and scored edges, supersession lineage and its flags, the same labels, colours, sizes and clusters. Both viewers now show the same graph for the same store.
- The default edge threshold is 0.40, as on Pages (`?min_score=` still overrides it).
- One deliberate difference: rows of an unfinished import are not shown.

## 0.5.3

Correct graph clusters, and nightly compares of the local primaries.

- Graph clusters are computed as the Pages viewer computes them (over the stored cross-references), instead of over every pair of memories. Clusters no longer collapse into a few giant groups, and the graph builds in well under a second instead of up to minutes.
- `scripts/nightly_compare.sh` runs from cron on the deploy host: a nightly compare of every live local primary against D1, a weekly barrier compare on Sunday, one store at a time under a lock, with a log line per store and a non-zero exit on any diff, halt or refusal.

## 0.5.2

- `reconcile --accept` can accept an open D1 write intent again: the evidence digest now covers what was read, not when it was read, and the accept re-reads D1 itself, refusing when D1 changed or could not be read. Digests shown by earlier versions no longer match; show the intents again.

## 0.5.1

Graph viewer served by memora-all, and embedding fixes.

- memora-all serves the graph UI (and the force-graph 2D/3D view) for every configured store, selected with `?db=`, behind its own graph token and a login form; it is published only on a private address. Edits go through the normal store path, so a local primary's edits replicate; a frozen store is read-only.
- A search never rebuilds or writes embeddings any more. The embedding fingerprint no longer includes the embedding server's host, so moving that server no longer triggers full rebuilds. A real model mismatch refuses semantic search and shows `embeddings.repair_needed` in `/health/db`; the repair is the explicit `memory_rebuild_embeddings`.
- Stores written before this release, with no recorded model, are searched when their vectors fit the current model; `memory_verify_integrity(record_model=true)` records it.
- Deploy preflights: `python -m memora.embedding_preflight` refuses a deploy under which any store would refuse semantic search, and the import check reads a live local primary read-only.

## 0.5.0

The local-primary release: a store can be served from a local SQLite file on memora-all's data volume and replicated to its D1 database. Every store stays on `d1://` until it is cut over, one at a time; without `MEMORA_REPLICAS` and `MEMORA_REPLICATION`, memora-all runs as before. Design: `docs/local-primary-implementation.md`; cutover steps: `docs/cutover-runbook.md`; tokens and who holds them: `docs/local-primary-credentials.md`.

- **Replicator:** replays local changes to D1 in order, with a statement allow-list, a guard that halts on mass deletes, a dry "log" mode, and replication status in `/health/db`.
- **Write gate and D1 intent journal:** a store can be frozen, writes from `d1://` stores are journaled before they are sent, and uncertain writes are reconciled by an operator (`/admin/*`, behind an admin token).
- **Operator tool `scripts/local_primary.py`:** verified export and recheck, seed, snapshot to R2, restore, conflict review, rollback, compare with D1 and resume. It runs in a one-off container of the current image (`scripts/lp_container.sh`); operations that need memora-all stopped also take the store's lock.
- **Absorb** on a local store runs in one transaction; live primaries use WAL and enforce foreign keys like D1.
- **Shadow mode:** a D1 store can be mirrored to a local file, with a nightly check that the mirror and the replication log both match D1.
- **Deploy:** named data volume with a startup mount check, tokens read from mounted files (never printed), `scripts/cutover_store.sh` for one store's cutover, and a rehearsal on a real container runtime (`docs/deploy-rehearsal.md`).
- **D1 is written only by memora:** the Pages viewer is read-only (edits answer 405), retired scripts that wrote D1 are inert, and `scripts/d1_write_guard.py` blocks new D1 writers in CI and before every Pages deploy.
- Client configuration tools: `scripts/audit_configs.py` finds configurations that reach D1 directly, and `scripts/repoint_mcp_config.py` repoints MCP clients to memora-all.
- `scripts/apply_backfill_47.py` applies an approved issue #47 backfill preview, row by row, with verification.

## 0.4.6

A plain JSON API (Phase 0 of the clmux memora daemon), the absorb type
boundary, and typed tags no longer taken as project evidence.

**The API is OFF unless configured:** its routes are registered ONLY when
`MEMORA_API_TOKENS_FILE` is set. memora-all does not set it in this release,
so there the API is not registered at all (every `/api/v1/...` path is 404).
The contract is frozen as `contracts/memora-api/v1` 1.0.0, tagged
`memora-api-v1.0.0`. No configuration change is needed for this release.

### Plain JSON API `/api/v1/<store>/{health,search,absorb}` (Phase 0 of the clmux memora daemon)
- New HTTP routes next to MCP on the streamable-http/sse transports, outside the MCP session machinery: `GET health` (200 ok, or a 503 health document: down `probe_error`/`store_missing`/`store_locked`/`integrity_fault`, degraded `unproven`/`stale`), `POST search` (hybrid-v1 with `follow="active"`, raw `cosine`, `fused` order, 1-based `rank`, `preview`, `project` and `tags_any` filters, `unscored` coverage count) and `POST absorb` (validated, then 501 `writes_unsupported`: no store is transactional yet). The versioned contract lives in `contracts/memora-api/v1` (1.0.0: schemas, fixtures, manifest; `scripts/memora_api_contract.py` validate / live), and `scripts/memora_api_smoke.py` is a live gate.
- **Off unless configured:** the routes are registered only with `MEMORA_API_TOKENS_FILE` (sha256 token -> stores, re-read on change at most once a second, strict file and parent-directory checks); every request needs a token for the store. Request order: 401, 404, 403, 404, 413 (64 KiB body cap, counted at the ASGI receive boundary), 400, 429 (`MEMORA_API_MAX_INFLIGHT`, default 8), result. One error envelope for every non-2xx except health's 503.
- **Reads never write, set up a schema or create files:** the API search is strictly read-only (no embedding rebuild on a model mismatch: 503 `store_degraded`; no vector repair: `unscored`), and the API and the readiness probe (`/health/db` too) connect without schema setup. A local SQLite store opens read-only under a new per-store in-process reader-writer lock that every local writer connection's open and close takes (so no in-process writer can open or close during a read); a missing store, schema or usable WAL sidecars answers 503 instead of being created. Writers in another process are out of scope. The read-only corpus snapshot is single-flight and shares the corpus cache's budget.
- **Thread contract:** a local SQLite connection keeps stock sqlite3's `check_same_thread` behaviour exactly -- every public Connection and Cursor method, cursors returned by `execute`/`executemany`/`executescript`, blobs and `iterdump`, verified against native sqlite3 -- although the native connection underneath is opened with `check_same_thread=False` so a close by the garbage collector can happen under the store lock. GC closes never block; one that cannot take the lock at once is deferred and drained inside the next writer section.
- `memora-server` now pins uvicorn to `http="h11"`, `loop="asyncio"`, `h11_max_incomplete_event_size=16384` (the stated body bound -- 64 KiB plus one transport read -- depends on it: the largest ASGI body message was measured at 262144 bytes in the image runtime itself, CPython 3.12.14 and uvicorn 0.53.0, with `docker run --rm -i memora:latest python - < scripts/measure_asgi_body_messages.py` (17 messages for a 4 MiB chunked body); additional data points, all 262144: uvicorn 0.53.0 and 0.42.0 on CPython 3.12.8, uvicorn 0.42.0 on CPython 3.13.1). A local SQLite store's directory is now created on its first writing connection rather than when the backend object is built.

### Typed tags are not project evidence
- A typed tag (`<project>/issues`, `/todos`, `/sections`, `/documents`, `/knowledge`) says what a memory IS, not which project it belongs to: the old default put `memora/issues` and `memora/todos` on every issue and todo whatever its project, so many clmux issues carry `memora/issues` as their only memora tag. Project inference from tags now ignores typed tags; a memory's project comes from an explicit `project`, `metadata.project`, or a non-typed configured project tag (`clmux/tui`).
- A memory's own typed tags (a system kind matching its `metadata.type`, bare or under any project prefix, the old default included) stay exempt from the tag allowlist and are exported as `system_tags`. They are **re-prefixed to the memory's project once one is resolved**: an update that sets `metadata.project` or adds a non-typed project tag, or an import that declares a project, turns `memora/issues` into `clmux/issues`. With no resolved project they are left as they are. On import, the only legacy form accepted without a project is the old default `memora/<kind>`; any other prefix in `system_tags` is refused as a forged system tag.
- `scripts/preview_backfill_47.py` is a READ-ONLY preview of the #47 backfill with an explicit approval list (every row `"approved": false`); it creates nothing and may refuse: a local WAL store with sidecars (a writer process such as the server) is refused, with a non-zero exit. It supports local SQLite and D1 stores only: any other store URI (`s3://` or unknown) is refused from the configured URI text, before any backend is built or memora is imported, because a cloud backend creates its cache directory and syncs its cache; with a registry present, `MEMORA_STORAGE_URI` is pinned to the selected store for the run so memora's import-time backend is never a cloud one. Contradictions (stored section vs the project the old typed-tag rule gave) get a proposed target only from agreeing non-typed evidence (metadata.project, non-typed tags, section); keyword-only rows only where the section came from content keywords; everything else is `needs-human`. A proposal sets `metadata.project` and re-prefixes the typed tags, with a `<project>/<subsection>` marker tag listed as an alternative.

### Absorb: a supersession never crosses memory types
- Absorb could let a plain narrative fact supersede an open todo when the verifier judged the fact to "reiterate and confirm" it, so the task vanished from `follow="active"` lists (memora issue memory 1126: #1122 superseded open todo #1118). The per-leaf supersede gate now checks the **type boundary first**, before the similarity floor and without an LLM call: a leaf whose `metadata.type` (`todo`, `issue`, `section`, `document_root`, `document_fragment`, or none for a plain memory) differs from the new fact's (the absorb call's `metadata.type`) is downgraded to a related link. The decision's `supersede_check` and `leaf_checks` report `gate: "type"`, `type_mismatch: true`, `old_type` and `new_type`.
- The same rule applies to the concurrent-sibling (fork heal) pair check: siblings of different types never collapse.
- For a same-type pair the supersede verifier now sees both sides' type.
- A leaf check is reused at the write boundary only while the leaf's fingerprint is unchanged, and the fingerprint now covers its type and `metadata.project` as well as text and tags: a metadata-only patch between classification and the write (e.g. to `type: "todo"`) forces a re-gate. The fingerprint also covers the leaf's stored vector (every metadata change re-embeds a memory), and a reused verdict is still refused if the fresh similarity is below the supersede floor.

## 0.4.5

Project identity is explicit (issue #47), and the import hardening that fixing
it forced. **Configuration change:** set `MEMORA_PROJECTS` (below); without it
no project is inferred from tags, so only memories given an explicit project
get sections and project-prefixed tags. The MCP tool count is now 44 (new
admin tool `memory_import_sweep`, `full` profile only).

### Project identity is explicit, never guessed (issue #47)
- **Removed** keyword-based project detection (`_detect_project`, `_PROJECT_INDICATORS`, `_TAG_PROJECT_MAP`, `_KNOWN_PROJECT_PREFIXES`). Generic words such as "embedding", "workspace", "daemon" or "sidebar" no longer put a memory into `memora` or `clmux`; that misfiled memories, prefixed their generic tags with the wrong project (`clmux/architecture` on pi facts, #1109-#1114) and fed a wrong supersession (#1082).
- A memory's project now comes, in order, from: an explicit **`project`** argument (new, optional, on `memory_create`, `memory_create_issue`, `memory_create_todo`, `memory_absorb`, the CLI `absorb --project`, and the storage functions); else the memory's `metadata.project`; else exactly one tag naming a project configured for the store. Otherwise it has no project. An explicit project is also recorded as `metadata.project`.
- **`MEMORA_PROJECTS`** (new, optional): the projects a store holds, as a JSON list (every store) or `{store: [projects]}` (`"default"` for a single-store deployment). Unset: no project is inferred from tags, and explicit projects are accepted as any valid name (`[a-z0-9_-]{1,64}`). Set: a project outside the store's list is rejected (`invalid_input`), whether it arrives as the `project` argument or as `metadata.project` (on create, import and update). The whole value, including stores this server does not open, is validated at startup, and the server refuses to start on a malformed one. Deployments that relied on `memora/...` and `clmux/...` tags implying a project should set it, e.g. `MEMORA_PROJECTS='["memora","clmux"]'`: under it, memora-tagged content still resolves to memora, so the memora store keeps its conventions.
- Section/subsection assignment and generic-tag prefixing (`architecture` -> `<project>/architecture`) now act only on that resolved project; the memora/clmux section conventions are unchanged when the project is given, and now work for any project.
- LLM-suggested absorb tags are kept when the configured tag allowlist permits them (`MEMORA_ALLOW_ANY_TAG` permits any project-prefixed tag), instead of only `memora/` and `clmux/`; with an explicit project, a suggestion naming a different configured project is dropped. The classify prompt no longer uses `memora/research` and `clmux/architecture` as examples.
- **Typed tags follow the project, with no memora default:** `memory_create_issue`, `memory_create_todo`, `memory_create_section` and `memory_store_document` (new `project` argument on the last two) tag `<project>/issues`, `/todos`, `/sections`, `/documents`, or bare `issues`, `todos`, `sections`, `documents` without a project (previously always `memora/...`). `memory_create`'s type-based tag suggestions (`<project>/todos`, `/issues`, `/knowledge`) use the memory's own project, never another's. These typed tags are memora's own and are **exempt from the tag allowlist**, so the tools work under the default policy; user-supplied tags are still enforced (a caller cannot hand-apply `pi/issues` under a policy that does not allow it). A system tag is bound to the memory's `metadata.type` (`issues` only on an issue, and so on) and to its own project, and only internal paths can apply one: a `memory_create_batch` entry carrying `system_tags` is rejected (`invalid_batch`). An update may keep a memory's own typed tags; adding one it never had is enforced like any user tag.
- Generic tags are prefixed with the project (`plan` -> `<project>/plan`) only when the tag policy permits the prefixed form; otherwise they stay bare, so an explicit project never turns an allowed tag into a rejected one.
- Existing memories are not modified, and **`backfill_tags` does not remediate them**: it keeps an existing section and treats legacy `clmux/...`/`memora/...` tags as identity. `scripts/report_project_detection.py` is a read-only **remediation preview**: it lists memories whose stored section or project-prefixed tags came from the removed keyword heuristics and would change under a remediation (a separate item).
- A document's tag follows its resolved project: explicit, else `metadata.project`, else a configured project tag. The graph viewer's issue and todo filters, and the digest's todo and issue buckets, accept any `<project>/issues`, `<project>/todos` or bare tag, the legacy `memora/...` ones included, as well as `metadata.type`.

### Import and export (hardening forced by #47)

**A D1 replace is NOT atomic.** D1 has no transactions: every statement
commits on its own. If a replace stops part-way, the store may hold part of
the old contents, part of the new, or neither; the result says exactly what
happened (below). **Recovery: keep the export file and re-run the same
`memory_import(..., strategy="replace")` from it** -- clearing is idempotent,
and the re-run replaces whatever the stopped one left. (If the stopped import's
process died, its lease still blocks the re-run with `import_in_progress` until
it expires, at most 30 minutes; `memory_import` also has a 60 s cooldown.) Local SQLite imports
are one transaction and are all-or-nothing.

- **Export:** records gain a `system_tags` field (the typed tags memora applied); import re-applies them through the same type-bound validation, so an export restores under the default tag policy.
- **Prepare before delete:** every entry is validated and embedded before anything is written. A replace with any failing entry aborts with nothing deleted (`replaced: false`); it used to clear the store first and then reject entries one by one.
- **Local SQLite:** the replace's DELETEs and every INSERT are one transaction; any write error rolls back to the unchanged store (`replaced: false`).
- **D1 staged clear:** a replace clears crossrefs, embeddings, FTS, then memories last, each stage retried. A stage that still fails stops with `replaced: "partial"` and `clear_stage`; every memory is still present until the last stage.
- **D1 rows:** written in order, each retried a bounded number of times. Every INSERT carries a per-import, per-row marker (`metadata.import_attempt`, with the row's own time), stripped once the row is complete by a compare-and-set followed by a read-back. Only a row carrying that marker is ever adopted after a lost response or removed after a failed write, so a pre-existing memory with the same text is never touched. A row found removed before completion is inserted again, and **a row is never counted until it is verified complete**. A failed row's cleanup deletes the memory row before its vector and then checks it is gone.
- **Truthful partial results:** the import stops at the first row that still fails and reports `failed` and `written_ids` (exactly the rows it added), `replaced: "partial"` for a replace, and a `message`. Also, when they apply: `orphan_ids` (a failed row the cleanup could not remove; present without a vector, hidden from reads, removed by the sweep), `left_marked` (a row left marked when the lease was lost; for the sweep), `unconfirmed_ids` (a row completed just before the lease was lost: a normal memory, reported apart), and `post_write` (below). A replace is never reported as done with errors.
- **One import per store (D1):** every strategy (replace, merge, append) first takes the store's single import lease (new table `import_lease`), before the sweep, the merge read and preparation. A second import on the same store fails fast with `error: "import_in_progress"` and writes nothing; it does not wait. The lease is valid 30 minutes and renewed at least every 30 s; renewal only extends an unexpired lease this import still owns, so an expired lease is never revived. Ownership is proven by a fresh read before each clear stage, each row's INSERT, its completion and its counting; an import that loses its lease stops at once and writes nothing further.
- **Post-write steps under the lease:** restoring a replace's embedding-integrity baseline and rebuilding cross-references (with the rebuild's lazy embedding backfill) run only after a clean row phase and only while the lease is proven, fenced before every write. `post_write` is `"done"`, `"skipped"` (row phase incomplete) or `"incomplete"` (lease lost during the rebuild); otherwise `post_write_note` says to run `memory_rebuild_crossrefs`. The lease is released after these steps.
- **Stale-marker sweep:** rows left marked by a crash or a failed cleanup are finished by any later run. The sweep never touches rows of an import holding a live lease; otherwise it completes each marked row at least 10 minutes old that has its vector (strips the marker) and removes each one that has none. It runs at the start of every import, at server startup (every configured store, on a background thread), and on demand with the new admin tool **`memory_import_sweep`** (`older_than_minutes`, default 10).
- **Pending rows are hidden from every read:** until finished, a marked row is not a memory. List, keyword and semantic search, hydration, `get`, export, the graph viewer's `/api/memories` (and, through list/get, `/api/graph` and `/api/memories/{id}`), tags, tag validation, the hierarchy, related-metadata batches, duplicate pairs, link/boost/update, `backfill_tags`, merge-import dedupe and the R2 image migration all skip it; `memory_stats` counts it separately as `import_pending`. Neither the corpus repair pass, the embedding integrity audit nor a rebuild embeds it.
- `import_attempt` is a reserved metadata key: a create or update carrying it is rejected, and an import strips it.

## 0.4.4

Fast reads. Prompted by live timings from the Mac against memora-all:
`memory_semantic_search` 10-14 s even warm, `memory_get` 2 s, `memory_list`
1.3 s, with clmux meant to become memora's only client.

### Read paths
Fake-D1 bench (`scripts/measure_read_roundtrips.py`: 964 rows, the real MCP
tool functions, one statement == one D1 request). "Warm" is a repeat call,
"cold" the first call after a write. Seconds are **modeled** at 0.2 s per
request, not measured live.

| tool | warm requests | warm seconds (modeled) |
|---|---|---|
| `memory_semantic_search` | 16 -> 3 | 3.3 -> 0.6 |
| `memory_hybrid_search` | 17 -> 4 | 3.5 -> 0.8 |
| `memory_get` (current) | 8 -> 1 | 1.6 -> 0.2 |
| `memory_get` (stale id -> leaf) | 20 -> 8 | 4.1 -> 1.8 |
| `memory_get` `follow=full_history` | 37 -> 9 | 7.5 -> 1.8 |
| `memory_list` | 4 -> 2 | 0.8 -> 0.4 |
| `memory_related` (empty stored list, cold) | 21 -> 1 | |

The first search after a write still costs ~25 requests (integrity audit on
the new epoch + a cold corpus reload); not addressed in this release.

- Semantic and hybrid search score against the epoch-validated in-process corpus snapshot (metadata, tag and date filters applied before top-k, same tie-breaks) and hydrate only the ranked results. The snapshot's repair pass replaces the inline embedding backfill.
- One `memories_meta` read feeds both the integrity check and the corpus-cache freshness check.
- `follow=active` / `latest`: superseded, retired and malformed-link status for a whole page in one statement; `latest` walks only superseded items, through one shared bounded view.
- `memory_get`: one statement (row, crossrefs, retirement); walks a chain only when one exists.
- `memory_related` recomputes score against the snapshot.
- Results are identical to the previous read paths: `tests/test_fast_reads.py` compares every fast path against the old one on SQLite and fake D1. Any SQL failure, a neighbourhood past the view bounds, or crossref data the old walks read quirkily falls back to the old reads (one WARNING per process for SQL failures).

### D1 transport
- One persistent HTTPS connection per worker thread (keep-alive across tool calls; reconnect after 25 s idle). A request is retried at most once, only for a `SELECT`, only on a reused socket, and only when no response byte arrived; writes are never re-sent. The old urllib path is kept whenever an HTTP(S) proxy variable is set. Not reflected in the bench above (it saves a TCP + TLS handshake per request live).

### Query-embedding cache
- Search query embeddings are cached in-process (LRU 256), keyed by backend, model, endpoint and query; empty results and failures are never cached.

### Bounded corpus cache
- The corpus snapshot is now also cached for databases that are only searched (before, only after an absorb). About 93 KB per row with 1024-dim vectors (measured; vectors dominate).
- Least-recently-used eviction of whole snapshots under a byte budget across all stores: **`MEMORA_CORPUS_CACHE_BUDGET_MB`** (new, optional, default 384; valid values are finite, > 0 and <= 1 TiB, anything else uses the default). A snapshot larger than the budget is served uncached. A store's entries cached under a previous embedding model are evicted on its next load. Evictions are logged at INFO; an evicted store just reloads cold.

### Read profiles
- `memory_semantic_search`, `memory_hybrid_search`, `memory_get`, `memory_list`, `memory_list_compact` and `memory_related` return a `profile` field (per-phase seconds and D1 request counts), also logged at INFO (visible with `MEMORA_LOG_LEVEL=INFO`).

### Behaviour changes
- `memory_related`: a memory whose stored crossref list is **empty** now gets that empty list back; it is recomputed only with `refresh=True` or `memory_rebuild_crossrefs`, the same staleness rule every non-empty list already had. Previously an empty list was recomputed (a full-store scan) on every call, which also let a list stored empty while the store had no neighbours heal itself on the next read; it now stays empty until refreshed. A memory whose crossrefs were never computed (no stored row) is still computed on read.
- **Malformed tags JSON** (e.g. from a bad import) is read as untagged everywhere instead of raising: every filter mode (tags_any, tags_all, tags_none, dates, none) and hybrid search treat the row as untagged, and search, get and list return it with `"tags": []` plus `"tags_invalid": true` (the marker appears only on such rows). The embedding rebuild (including semantic search's auto-rebuild) and the corpus snapshot load also read it as untagged. A warning is logged once per memory. Previously any search that scanned such a row, and any get/list that returned it, failed with a JSON error.

## 0.4.3

Absorb: far fewer D1 round trips, and supersessions that must be verified
against the exact memory they hide. Prompted by live `memory_absorb` calls
failing the caller's 300 s timeout on update-heavy batches while the server
kept committing, and by #1082 (a parked design idea) being superseded by
#1109 (unrelated work that only shared "clmux agent delivery").

### Absorb: D1 round trips
- Measured offline with `scripts/measure_absorb_roundtrips.py` (a 9-fact update-heavy absorb against a 964-row store through the FakeD1 double; modeled 0.2 s per D1 request, 0.1 s per embedding, 2 s per LLM call): **550 D1 requests / ~120 s -> 204 / ~49 s**, with identical decisions (the script asserts this against a pre-change run). These are modeled seconds, not a live measurement.
- Phase 1 is batched across facts: one tombstone-hash lookup, one embedding batch, one hydration of every fact's candidates, one bounded retirement lookup (was per fact, and per candidate).
- Supersession graph reads use a bounded neighborhood view: one `memories LEFT JOIN memories_crossrefs` query per BFS level plus two retirement queries, instead of per-node crossref and existence reads (each walk re-read nodes several times). Loaded fresh per call, never reused across a graph write; falls back to per-row reads past 1000 nodes.
- `add_link` checks existence with `SELECT 1` instead of fetching both full memories.
- Phase-3 storage embeddings go out as one batch on the dense backend.
- Writes, their order, and corpus-cache invalidation are unchanged. What batching writes would take is in `plans/absorb-write-batching-notes.md` (not in the repo; plans/ is git-ignored).

### Absorb: per-phase profile
- Every call returns `result["profile"]`: exclusive wall time and DB request count per phase (`corpus_load`, `phase1_prep`, `embeddings`, `classification`, `supersede_plan`, `supersede_verify`, `phase3_insert`, `phase3_link`, `supersede_resolve`, `supersede_link`, `fork_heal`, `final_checks`, `inflight`, ...) plus counters (LLM calls, embedding requests, late/re-gated/sibling checks). Also logged at INFO.
- `D1Connection.request_count` counts HTTPS POSTs.

### Absorb: supersede gate
- A classifier UPDATE is only a proposal. Absorb supersedes a memory only after gating **every leaf it would actually supersede** (the classifier's candidate is resolved to the current live leaves of its supersession chain first): the fact's similarity to that leaf must be at least 0.55, and a second, narrow LLM check (`_verify_absorb_supersede_llm`) shown both texts in full, their tags and the caller's context must answer an explicit yes to same project, same entity and full replacement. No LLM, an error or an unparseable answer never supersedes.
- Leaves that fail stay live: an **intentional fork**, reported in the decision (`intentional_fork`, `not_superseded`, `leaf_checks`). If no leaf passes, the new memory is linked RELATED to the closest leaf instead (or left unlinked if the check calls them unrelated).
- The write boundary re-resolves and re-reads every leaf: a check is reused only if the leaf's fingerprint (text + tags) is unchanged since it was made, so an `update_memory` edit in between is re-gated; a leaf that appeared in between is gated then.
- Fork heal no longer lets a concurrent absorb's new memory supersede this call's new memory on the strength of both having passed against the same old leaf: that exact pair must pass the gate, or both stay live.
- The classifier sees 800 characters per candidate (was 300) and a strict UPDATE definition.
- Every supersede and every downgraded UPDATE is logged at INFO with target, score, gate, both reasons, old text and new text.
- Calibration (`scripts/measure_supersede_gate.py`, 19 labelled pairs in `tests/fixtures/supersede_gate_pairs.json`, live bge-m3 + `openai/gpt-4o-mini`): precision 7/7, recall 7/7, 0 false supersedes; true updates scored 0.79-0.89, the #1082/#1109 analogue 0.47. A project-tag-prefix rule was tried and **removed**: it blocked a genuine update tagged `clmux/` vs `memora/`, and the verifier (which sees the tags) rejected every cross-project pair on its own. 19 pairs is a small set.
- Prompt-injection framing: stored and caller text goes into nonce-delimited data blocks with marker runs defanged, and the prompt says the blocks contain no instructions. **Limit:** this stops stored text escaping its block, not semantic injection inside it; the tests prove the framing only. What bounds the damage is structural (explicit yes on all three fields, fail-closed parsing, the score floor, the audit log).

### Operations
- New opt-in `MEMORA_LOG_LEVEL` (e.g. `INFO`): attaches a stderr handler to the `memora` loggers. Nothing configured logging before, so every memora INFO line (including the absorb profile and supersede audit above) was silently dropped. Unset keeps the old behaviour. The memora-all deploy sets it to `INFO`; note that the supersede audit lines put up to 500 characters of memory text into the container log.
- No other new env vars or config. `MEMORA_LLM_MODEL` is unchanged (`openai/gpt-4o-mini`). Each UPDATE now costs one extra LLM call per leaf it would supersede.

## 0.4.2

Absorb classification fix for the v0.4.1 gpt-4o-mini switch — a same-day
follow-up.

### Absorb
- The classify response parser now recovers `memory_id` from a real `int`, or a string that is (optional whitespace +) exactly one of `482`, `#482`, `[#482]` — whole-string only, nothing else in the value. `openai/gpt-4o-mini` was found — live, against the real model — to consistently echo the prompt's own `[#482]` match-display notation back as the value rather than the bare number the prompt asks for, which the old parser rejected outright: every classification on the v0.4.1 deploy came back `LLM classify empty; preserving as related` despite OpenRouter returning 200 on every call. The accepted forms are deliberately narrow: stripping every non-digit character out of an arbitrary string is unsafe, since e.g. `"#482 and #483"` would strip to `482483` and `"1. [#482]"` to `1482` — both digit-run concatenations that can coincide with a genuine candidate id in the same fact's match set and silently misroute the classification onto the wrong memory. Ambiguous text is dropped, not guessed at.
- `json.loads` now retries against the outermost `{...}` span if the first parse fails, recovering a JSON object a model prefixed with reasoning or commentary text despite being told not to.
- The classify prompt is more explicit that `memory_id` must be the bare number, not the bracketed form — a second line of defense, not a substitute for the parser fix, since this model didn't comply with the prior wording either way.
- The raw LLM response is now logged at debug level whenever the model answers but nothing survives validation, so this class of bug is diagnosable from logs without a live repro.

## 0.4.1

Absorb latency and embedding-rebuild throughput, plus a proxy container-resolve
hardening pass.

### Absorb
- `memory_absorb`'s per-fact LLM classification calls are dispatched concurrently (bounded, `MEMORA_ABSORB_CONCURRENCY`, default 4) instead of one at a time; embeds and searches stay sequential (cheap, and the DB connection isn't safe to touch from worker threads). Measured 3.5x from concurrency alone, up to ~18.5x combined with a faster model, on a 7-fact absorb.
- A single classify call failing in the concurrent phase degrades to a pending create with reason `classify failed: <type>` instead of aborting the whole batch; the sequential path (always exactly one call in flight — this is also what `scripts/measure_absorb_classifier.py`'s live measurement mode exercises) is unchanged and still propagates a raise immediately.
- `absorb_inflight` tracking now begins before phase 1, not just phase 3's writes, and is heartbeated after each concurrent classify call — a multi-fact batch no longer goes silent for minutes before the first memory is created.
- The classify prompt identifies each candidate match by its bracketed id only; a prior `"{i+1}. [#{id}]"` numbering let some models return the list position instead of the id, which failed validation and silently produced an empty classification. The response validator also accepts a bare `"id"` key defensively.

### Embeddings
- `memory_rebuild_embeddings` processes rows in chunks (`MEMORA_REBUILD_CHUNK_SIZE`, default 32) — one batched embedding call and one commit per chunk. The dominant cost was the rebuild-lease heartbeat's D1 round trip, which fired twice per row; chunking collapses that to twice per chunk. Measured 332.3s -> 103.7s (3.2x) rebuilding a 237-row D1 store.

### Deployment tooling
- `scripts/memora_proxy.py`'s container-IP resolver is now single-flight (concurrent callers on an expired cache collapse into one `container list` subprocess instead of one each) with stale-while-revalidate serving inside a bounded grace window, and closes three follow-on races in that change (a follower observing an unrelated mutation instead of the flight it joined, a stale connect failure deleting a newer successful resolve, a failed-thread-start leaking a flight permanently). Not deployed by this release — the running proxy is a separate, manual step.

## 0.4.0

Multi-database release. One memora process now serves every workspace from its
own store, with per-database health, images and identity.

### Multi-database routing
- `MEMORA_DATABASES` registers named stores (`{name: uri}`); a workspace reaches its own at `/mcp/<name>`. Unset keeps single-store behaviour.
- Names are one URL path segment, matched on component boundaries; an unknown store gets a generic 404 that does not disclose the registry.
- A malformed registry, a duplicate name, an empty URI or an unusable backend is fatal at startup rather than silently serving the wrong store.
- `memory_identity` reports which database the session is bound to (#997).

### Health and readiness
- `GET /health` is liveness with no database I/O — the only signal a supervisor may restart on. `GET /health/db` is per-database readiness, `GET /health/db/{name}` a single store.
- Probes run off the event loop, bounded and concurrent; a timed-out probe is truly abandoned rather than left to land later.
- Readiness refreshes on its own schedule (`MEMORA_HEALTH_REFRESH_INTERVAL`), so a proxy deployment with no loopback caller no longer reports `unknown` while every database is fine.
- Detailed bodies are token-gated (`MEMORA_HEALTH_TOKEN`); an unauthenticated caller sees aggregate status only, because FastMCP custom routes are unauthenticated even when MCP auth is configured.
- A staleness budget bounds how old a cached result may be before it stops counting as ready.
- A watchdog supervises the shared container (#987).

### Session and transport hardening (#999)
- A hard ceiling on live sessions, counted atomically, with admission refunded when a request is rejected — a rejected request no longer costs a session.
- Routing mirrors the SDK's own acceptance rules and the transport's security settings, closing a POST bypass that reached deployments unguarded.
- Terminated transports are purged rather than ignored; idle sessions are reaped.

### Images
- Object keys are namespaced per database, so two stores cannot collide in one bucket (#965 phase 3).
- Images are keyed by `(name, uri)` rather than name alone — the same name at a new URI is a new image, not a stale hit.

### Absorb
- The corpus is cached across calls, keyed on a monotonic database epoch, and loaded once per call instead of once per fact. Absorb of many facts no longer re-reads the store for each one.

### Tool profiles (#981)
- `MEMORA_TOOL_PROFILE` exposes `full` (43 tools), `leader` (19) or `agent` (12). An unknown value refuses to start rather than guessing.
- Gating is attested through the public handler path and fails closed if the profile cannot be verified.

### Deployment
- Every runtime call routes through `CONTAINER_BIN`, not just `run` (#996).
- Routing is instance-owned; a credential file can no longer supply it.

### Docs
- Four version-stamped release-notes files consolidated into this CHANGELOG, which has a stable name README and issues can link to without rotting (#1000).
- README rewritten around the container path, which is what a running memora actually is.

## 0.3.3

Search accuracy and hardening release.

### Search
- Full-text search now queries the FTS index correctly, improving keyword relevance; substring matching remains only as an explicit fallback.
- `limit` is honored on `memory_hybrid_search` and `memory_semantic_search` (`top_k` still accepted).
- Searches and lists with lineage filtering (`follow=active/latest`) fill the requested result count even when top-ranked candidates are superseded, scanning beyond the previous 5,000-row window with a loud error at the safety bound instead of silent truncation.

### Absorb & lineage
- Absorb updates supersede the current version of a memory, resolving through the supersession chain to the leaf.
- New classifier measurement harness: labeled fixture pairs, per-class precision/recall and confusion matrix, dry-run safe, with a `--min-macro-f1` gate for regression testing.
- All LLM calls are bounded by an explicit timeout (`MEMORA_LLM_TIMEOUT`, default 60s). Measurement mode fails loud; runtime absorb degrades gracefully.

### Tag policy
- The Cloudflare graph app validates tag writes (memory edit and chat) against a versioned policy stored per database, failing closed when the policy is unavailable.
- Wildcards support slash namespaces (`memora/*`) alongside dot namespaces; tags are capped at 100 characters, counted identically (Unicode code points) in Python and TypeScript and guarded by a shared conformance fixture.

### Graph UI
- The WebGL canvas tracks its container through drawer transitions via ResizeObserver, fixing a sizing race under load.

### CI
- New `clean-install` workflow: builds the wheel, installs into an empty environment, and runs the suite — on push, tags, and a daily schedule.
- New `graph-ui` workflow: browser tests for the graph UI (drawers, top bar, render-idle power behavior, database selector), tag-policy write tests, and lineage logic tests against a seeded local D1.

### Docs
- Install instructions lead with PyPI (`pip install memora-mcp`); absorb, supersession lineage, and digest documented in Features; `MEMORA_TAG_FILE` format corrected (JSON array).

---

## 0.3.2

Consolidated 0.3.x release. Notes for the earlier 0.3.x tags remain in the repo as
the 0.3.1 and 0.3.0 sections below.

### Fresh installs work again

`mcp` 2.0.0 removed `mcp.server.fastmcp`, and our dependency was an unbounded `mcp>=1.0.0`, so every
fresh install resolved to the new major and the server died at import with
`ModuleNotFoundError`. Now constrained to `mcp>=1.0.0,<2` (the 1.x line is maintained in parallel).

The failure was invisible from both sides: a dead stdio MCP server looks identical to one exposing no
tools, and existing environments had `mcp` pinned to a working 1.x, so every test suite passed.

Reported and fixed by [@BillyBunn](https://github.com/BillyBunn) in
[#44](https://github.com/agentic-box/memora/pull/44).

### Breaking

**Embeddings.** memora could be configured — following its own installer and README — into a state
where no embedding was ever computed and nothing said so. `install.sh` generated
`openai/text-embedding-3-small` while the README recommended OpenRouter as the base URL, and
OpenRouter serves no embeddings endpoint. Every call 404'd, one warning went to a log nobody reads,
and stores silently filled with TF-IDF keyword bags. In the store where this was found, 756 memories
had been keyword vectors for months.

- **Every store needs one embedding rebuild.** The model fingerprint now records backend, model,
  endpoint host and representation, so the old bare `"openai"` stamp no longer matches.
- **Dense backends no longer fall back to TF-IDF.** A provider failure raises instead of persisting a
  wrong vector. Set `tfidf` explicitly if you want it.
- **`MEMORA_EMBEDDING_API_KEY` / `MEMORA_EMBEDDING_BASE_URL` are an atomic pair** — set both or
  neither. A partial pair is rejected rather than borrowing the missing half from `OPENAI_*`, which
  could previously send one provider's secret to another provider's host.

**Issues are no longer inferred.** `memory_create_issue` and `memory_create_todo` are now the only
ways a memory becomes typed; `memory_absorb` and plain creates stay untyped knowledge. A keyword
classifier had mislabelled 130 knowledge memories as open issues. Existing typed memories are
untouched.

### Added

- `memory_verify_integrity` — read-only doctor reporting representation counts, coverage and
  offending ids, with concrete remediation.
- `MEMORA_EMBEDDING_STRICT=1` (**recommended**) turns a broken endpoint into a named error instead of
  silent degradation.
- Integrity derived from SQL and invalidated by a DB-owned change epoch, so an external writer cannot
  leave a stale "healthy" verdict behind.

### Fixed

- Batch embedding responses are validated for cardinality, index coverage and uniform dimensions, and
  reconstructed **by index** — a reordered response could previously attach a vector to the wrong
  memory.
- Coverage uses indexed anti-joins in both directions; counting by subtraction let one orphan cancel
  one missing embedding.
- `absorb` no longer leaves untracked partial rows.
- Concurrent `ensure_schema` no longer raises on duplicate columns.
- `install.sh` and the README no longer generate or document the broken configuration.

### memora-graph

- **Supersession is visible.** Superseded memories render dimmed amber with a `SUPERSEDED` badge and
  directed lineage arrows; a toggle collapses to current-state only. Only `supersedes` edges count as
  lineage — `references`/`contradicts`/`implements` were previously drawn as supersession. Half-written
  crossrefs are detected rather than shown as current, and the page reports
  `LINEAGE UNAVAILABLE` instead of a confident zero when it cannot tell.
- **The 3D view no longer burns the CPU.** Its render loop repainted 60×/sec forever, whether or not
  anything changed — measured at ~227% CPU on an idle page. The loop now stops once the layout
  settles and wakes on interaction: **~227% → 0.4%**. Kill switch:
  `localStorage.setItem("memora-graph.noIdle","1")`.
- Resizable timeline and detail drawers with independently persisted widths; per-tab panel widths in
  the default view.
- The database selector lists every configured database in both views (it was hardcoded in one).
- The top bar no longer hides behind open drawers.

### Known issues

- **Epoch time-of-check window** — a query can use data that changed mid-call; the next call detects
  it. Transient, self-healing.
- **`memories_embedding_repairs` is unbounded** with no foreign key to memory lifetime; explicit id
  reuse can mark an unrelated row as recurring.
- **D1 ownership recovery after a lost response** lacks bounded retry and a unique operation record.
- **External writers must populate the new columns.** A writer emitting a thresholded/sparse encoding
  of a dense vector is reported as an encoding fault by id, and auto-rebuild is skipped deliberately.
- **The default `index.html` view lacks force-graph's database-switch protection** — after a switch or
  live refresh an already-rendered list can briefly show another store's authority state. Memory ids
  overlap across databases, so this is worth knowing.

### Upgrading

1. Upgrade, then run `memory_verify_integrity` before anything else.
2. If it reports a repairable mismatch, run an embedding rebuild.
3. Set `MEMORA_EMBEDDING_STRICT=1`.
4. **Verify by looking at a stored vector**, not at your config — it should have your model's
   dimension count with numeric keys covering `0..N-1`. Configuration that looks correct is what hid
   the original problem.

---

## 0.3.1

A patch release. No schema change, no embedding rebuild, no action required on upgrade.

Two things motivated it: the graph UI was heating the machine badly, and 0.3.0 shipped with an
internally inconsistent version number.

### The power problem

**force-graph's 3D view repainted 60 times a second forever, whether or not anything changed.**
Measured on a reporter's Mac with the page completely untouched: **~227% CPU** — over two full cores —
with the browser's GPU helper process alone pinned at 140%. The 2D view cost ~37% under the same
conditions. A static picture of a settled graph was doing continuous work.

**Idle now costs essentially nothing: ~227% → 0.4%.** Once the layout settles the render loop stops,
and the GPU helper process drops out of the process list entirely. It wakes instantly on zoom, drag,
click or scroll.

This was measured end to end in the reporter's own browser (LibreWolf) against a real 771-memory
store, before and after — not inferred from a synthetic benchmark.

#### Why this needed care

An earlier attempt at exactly this fix was reverted for two bugs: zoom would stick, and after a while
motion would stop altogether. The idea was never wrong — the mechanism was. `wake()` called the
library's `resumeAnimation()` **unconditionally** and was wired to `pointermove`, so adding a
timer-driven pause meant pause and resume interleaving dozens of times a second, desyncing the
library's own frame bookkeeping.

The fix makes `renderPaused` the single source of truth and calls the library's pause/resume **only on
a real state transition**. High-frequency callers just re-arm a timer. Discrete input
(`pointerdown`/`wheel`/`touchstart`) goes through a separate path that resyncs unconditionally — safe
precisely because those events are rare, and it is the escape hatch if the flag ever drifts. Pausing
additionally requires the physics engine to have settled, so a layout is never frozen mid-settle.

Both historical bugs are covered by regression tests that reproduce them on purpose. Renders are
counted via the WebGL draw counter rather than a `requestAnimationFrame` probe — a raw rAF counter
keeps ticking while the library is paused and would pass vacuously.

**Kill switch:** `localStorage.setItem("memora-graph.noIdle", "1")` disables idling entirely and
restores the previous always-render behaviour, no redeploy needed. Remove the key to re-enable.

### Also in the graph UI

- **Resizable drawers in force-graph.** The timeline and the memory-detail drawers now have
  independent drag handles. Each remembers its own width, clamped between 280px and 90% of the
  viewport, re-clamped on window resize so a width saved on a large display cannot swallow a laptop
  screen. Double-click a handle to reset that drawer.
- **Per-tab panel widths in the default graph view.** The side panel hosts several tabs; a timeline
  list reads fine narrow while memory content wants to be wide, so each tab now keeps its own width.
  The old cap of 800px is gone.
- **The 2D/3D choice persists.** Previously every reload silently returned you to the expensive
  renderer even if you had chosen 2D.
- **Cheaper frames while active:** the WebGL pixel ratio is capped at 1.5 (an uncapped Retina display
  was drawing ~4x the pixels it needed — measured 1.78x less fill per frame), sphere geometry is
  lighter, and the renderer asks the OS for the energy-efficient GPU.

### Fixed

- **`agent.yaml` and `pyproject.toml` disagreed on the version.** 0.3.0 bumped the package but not the
  manifest, so the published tag claimed two different version numbers. A test for exactly this
  already existed and was not run before tagging. Both sources now move together.

### Known issues

Unchanged from 0.3.0 and still open — see the 0.3.0 notes for detail: the epoch time-of-check window;
`memories_embedding_repairs` being unbounded with no foreign key to memory lifetime; D1 ownership
recovery after a lost response lacking bounded retry; and the default `index.html` view not carrying
force-graph's database-switch protection.

### Upgrading

Nothing to do. If you were avoiding the 3D graph because of heat, it is worth another look.

---

## 0.3.0

**Read this before upgrading. This release forces a one-time rebuild of every stored embedding.**

### Why this release exists

Memora could be configured — following its own README and its own installer — into a state where
**no embedding was ever computed and nothing said so**. Every semantic search silently became a
keyword search, and the store filled with keyword bags while reporting healthy.

The trigger: `install.sh` generated `OPENAI_EMBEDDING_MODEL="openai/text-embedding-3-small"` and the
README recommended OpenRouter as an `OPENAI_BASE_URL`. **OpenRouter serves no embeddings endpoint**
— its catalogue lists 400 models and zero with an embedding task. Every embed call returned 404,
memora logged one warning to a server's stderr, fell back to TF-IDF, and carried on.

In the store where this was found, 756 memories had been keyword vectors for months.

### Breaking

- **Every existing store will require one embedding rebuild.** The stored model fingerprint now
  records backend, model id, endpoint host and representation, so the old bare `"openai"` stamp no
  longer matches. First use after upgrade reports a mismatch and rebuilds.
- **Dense backends no longer fall back to TF-IDF.** With `openai` or `sentence-transformers`
  configured, a provider failure now raises instead of silently persisting a keyword vector.
  *A wrong embedding is worse than a missing one.* Configure `tfidf` explicitly if you want it.
- **Embeddings and the LLM are configured separately.** `MEMORA_EMBEDDING_API_KEY` and
  `MEMORA_EMBEDDING_BASE_URL` are an **atomic pair** — set both or neither. A partial pair is
  rejected rather than borrowing the missing half from `OPENAI_*`, which previously could send one
  provider's secret to another provider's host.

### Added

- `memory_verify_integrity` — a read-only doctor reporting representation counts, coverage, and
  bounded lists of offending ids, with concrete remediation.
- `MEMORA_EMBEDDING_STRICT=1` (**recommended**) turns a broken endpoint into a hard, named error
  instead of silent degradation. This is the flag whose absence let the failure above run for months.
- Integrity is derived from SQL and invalidated by a database-owned change epoch maintained by
  triggers, so an external writer — a sync script, a Worker, another process — cannot leave a stale
  "healthy" verdict behind.
- Per-row `representation`, `dimension`, `encoding_source`, `writer_token`. Rows written by an
  unrecognised writer are marked unknown rather than assumed valid.

### Fixed

- Credential pairs can no longer cross providers (embedding key sent to the LLM host, or vice versa).
- Batch embedding responses are validated for cardinality, index coverage and uniform dimensions, and
  are reconstructed **by index** — a partial or reordered response could previously attach a vector to
  the wrong memory.
- `absorb` no longer leaves untracked partial rows; ownership is recorded at INSERT and compensation
  verifies an operation nonce **before** any destructive work.
- Coverage uses indexed anti-joins in both directions. Counting by subtraction previously let one
  orphan embedding cancel one missing embedding, hiding a memory that was invisible to search.
- Concurrent `ensure_schema` from several processes no longer raises on duplicate columns.
- `install.sh` and the README no longer generate or document the broken configuration.

### memora-graph (web UI)

The graph viewer previously drew superseded memories exactly like current ones — a memory the store
*knew* had been replaced looked like live truth.

- **Supersession is now visible.** Superseded memories render dimmed amber with a `SUPERSEDED` badge,
  and lineage draws as directed arrows newer → older. A toggle collapses to current-state only.
- **`references` / `contradicts` / `implements` are no longer drawn as lineage.** Every non-`related_to`
  edge was previously marked directed and painted as supersession, asserting relationships that did
  not exist. Lineage now keys strictly on `edge_type === "supersedes"`.
- **Half-written lineage is detected.** A supersession where only one side of the crossref survived —
  the case the nightly rebuild exists to repair — is now found rather than silently shown as current.
- **The page no longer reports confident zeros when it cannot tell.** When crossrefs are unavailable
  it shows `LINKS UNAVAILABLE · DUPS UNAVAILABLE · LINEAGE UNAVAILABLE (cannot confirm current)` and
  *disables* current-only mode instead of filtering nothing and implying success.
- **In force-graph**, switching databases can no longer paint one graph's lineage onto another
  graph's identical ids, and an open detail panel refreshes rather than showing stale authority.
  (The default `index.html` view does not yet carry this protection — after a database switch or a
  live refresh, an already-rendered list can briefly show another store's authority state until it
  is reopened. Memory ids overlap across databases, so this is worth knowing.)

### Known issues

- **Epoch time-of-check window.** A single query can use data that changed mid-call; the next call
  detects it. Transient and self-healing, not persistent staleness.
- **`memories_embedding_repairs` is unbounded** and has no foreign key to memory lifetime. Explicit
  id reuse (reachable via `sync-to-d1 --replace`) can mark an unrelated row as recurring.
- **D1 ownership recovery after a lost response.** If an INSERT commits remotely but the response is
  lost, ownership recovery lacks bounded retry and a unique operation record.
- **External writers must populate the new columns.** A writer that emits a thresholded/sparse
  encoding of a dense vector is reported as an encoding fault naming the rows, and auto-rebuild is
  skipped deliberately rather than looping on something a rebuild cannot fix.

### Upgrading

1. Upgrade, then run `memory_verify_integrity` before anything else.
2. If it reports a repairable mismatch, run an explicit embedding rebuild.
3. Set `MEMORA_EMBEDDING_STRICT=1`.
4. **Verify by looking at a stored vector**, not at your config: it should have the dimension count
   your model produces, with numeric keys covering `0..N-1`. Configuration that looks correct is what
   hid this problem in the first place.
