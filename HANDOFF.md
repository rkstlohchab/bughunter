# Handoff: engine-aware memory mapping and live analysis

Updated 2026-11-17. Plan: `~/.claude/plans/just-draft-a-plan-delightful-wave.md`.

## Request

Improve the app's game runtime for the user's build: Unity and Unreal memory-mapping techniques, realtime memory analysis, and durable findings, surfaced through the chat agent. Everything added is read-only against the target.

## What exists now

- `backend/bughunter/game_runtime/engine_map/`: engine detection (`detect.py`), IL2CPP metadata reader (`il2cpp_metadata.py`), IL2CPP runtime probes (`il2cpp_runtime.py`: class, instances, field), Unreal probes (`unreal_runtime.py`: name pool, object layout and object array), and resumable bounded sweeps (`memview.py`, `probe.py`).
- `backend/bughunter/game_runtime/live_analysis.py`: pure slot classification (timer with measured rate, counter, flag, pointer, vector3 candidate), dissect and diff.
- `backend/bughunter/memory_engine/analysis.py`: helper lane for `analysis_action` requests (engine_detect, probe, probe_close, watch, dissect, snapshot, diff). Requests arrive as broker `read`/`read_only` operations, so there is no Rust or contract change. Each action has a deadline of at most 15 s, a byte budget and a cancel event in the discovery registry; state is released with the task.
- `backend/bughunter/game_runtime/findings.py`: findings are created only from succeeded read receipts. A second operation reproducing a finding moves it from `candidate` to `observed`; `abs:` findings are scoped to one process.
- `service.py`: `engine_detect`, `metadata_search`, `engine_probe`, `object_dissect`, `watch` (+ repeat pump), `watch_stop`, `snapshot`/`snapshot_diff`, `findings`, `finding_promote`; findings and watches appear in `status()`; agent recipe text added to `context()`.
- Agent tools in `operator_tools.py`: `game_engine_detect`, `game_metadata_search`, `game_engine_probe`, `game_object_dissect`, `game_watch`, `game_watch_stop`, `game_snapshot`, `game_findings`, `game_finding_promote`. All except promote are in `READ_TOOLS` and so usable in Plan mode.
- Chat panel `src/GameRuntimeActivity.tsx`: an engine tag, a Findings fold, and watch/probe/diff facts on operations.

## Measured facts (this machine)

- Combat Master: `discover_installed()` already qualifies it (arm64 slice, UnityPlayer.dylib + GameAssembly.dylib, metadata hashed); no `targets.py` change was needed.
- `global-metadata.dat` version 39: header of 31 int32 (offset, size, count) triples from byte 8 to 380, tiling all 17,519,268 bytes. Identifier section = section 2 (offset 912468, size 3014764, 155,691 identifier-like names, e.g. `_chargedAmmoLeft`, `ActiveWeaponTotalAmmoLeft`, `IsNoAmmo`). Parse time is 0.09 s.
- Real attach path on a disposable target: backend `lldb`; watch achieved about 5.2 samples/s for one 64-byte window and 5.25/s for two addresses read as one covering span (3.6/s before that change, using a transaction).

## Builds and tests (2026-11-17)

- `cd backend && .venv/bin/python -m pytest tests -q`: 1522 passed, 2 skipped, exit 0. New files: `test_game_runtime_engine_map.py` (12), `test_game_runtime_live_analysis.py` (10), `test_game_runtime_findings.py` (8), `test_game_runtime_analysis_native.py` (1, uses the real lldb attach against `tests/_engine_target.py`).
- `npx tsc -p tsconfig.json --noEmit`: exit 0. `npx playwright test tests/ui/game-runtime.spec.ts`: 1 passed (extended with findings and analysis facts).
- `cargo test --manifest-path src-tauri/Cargo.toml durable_backend_executor_fixture_read_write_cleanup`: passed when run alone (exit 0). It failed once while the full Python suite was running in parallel; the helper was interrupted as `helper_exited`, consistent with a missed 5 s executor lease under load. Run it on its own.

## Not verified / gated

- Not verified in-game: Combat Master was not running during this session.
- Unreal probes have only been verified against synthetic images; no Unreal build is installed.
- The IL2CPP type-definition layout for metadata v39 is not sourced, so names are not mapped statically to their owning types; the live class probe does that instead. Cpp2IL compatibility with v39 was not tried.
- The Unreal index block shift cannot be determined from names in block 0 only; the probe reports it as `null` with its candidates.

## Next verifiable step

Start Combat Master in offline mode, then in a game-mode chat: `game_targets` → `game_session` → `game_engine_detect` → `game_metadata_search query=ammo` → `game_engine_probe probe=il2cpp_class name=<owning class>` (continue with `job_id` until complete) → `il2cpp_instances` → `game_object_dissect` with `il2cpp_name_slot` → `game_watch` on the instance while firing and reloading. Store evidence under `artifacts/game-verification/game-runtime-v1/combat-master-live-001/`. Over lldb, a full sweep of a large process may need several probe calls; the receipt shows covered and total bytes.

# Website testing: TBHM + ChatGPT branch (2026-11-17)

- `origin/feat/pentagi-haddix-commerce` is merged into the working tree with `--no-commit` (MERGE_HEAD present, nothing committed). Only `backend/bughunter/policy.py` conflicted; our version was kept because the branch's change is a subset of ours (both remove the autonomy short-circuit; ours also moves auto-approval into `PolicyService.queue`, failing closed). Commit or `git merge --abort` when reviewed. The game-runtime work above is still uncommitted in the same tree.
- `backend/bughunter/tbhm.py`: 33 TBHM sections mapped to pages of the stored "Bug Hunters Methodology Live" Day One/Day Two decks, with cited slide and transcript retrieval, per-project coverage (`tbhm_progress` entity), website-intent context for chat tasks, and `tbhm_methodology`/`tbhm_progress` tools for both the chat agent and the RunManager investigation agent. The branch's `checklist()` and PentAGI plan now link to these sections.
- Measured on a scratch copy of the production DB: all four TBHM sources detected by title; sections return page-cited slides and timestamped talk excerpts; context for a website request is about 7.4k characters.
- Tests: backend full suite 1543 passed, 2 skipped (before the two harness tool-set expectations were updated; both pass now). Playwright: 121/124; the 3 `mapping-research.spec.ts` failures reproduce on clean HEAD in a separate worktree, so they predate this work. The PentAGI panel's TBHM coverage block is type-checked only, not exercised in a browser.

# Live-site protection: route review + attack monitoring (2026-11-17)

- `backend/bughunter/route_review/`: route discovery (Express/Fastify/Hono, Next.js pages/app/server actions, SvelteKit, Remix, Flask/FastAPI, Django, Rails, Laravel, Spring, NestJS, Go, ASP.NET) and per-route flags with file:line, fix, TBHM section and live check. Source: local folder or https GitHub/GitLab/Bitbucket URL (shallow clone into app storage; private repos use the user's git credentials). Real check: expressjs/express cloned and reviewed, 55 routes in 1.7 s.
- `backend/bughunter/site_monitor/`: auto-detected nginx/Apache combined, AWS ALB, W3C (CloudFront/IIS/Azure), and JSON (Vercel/Netlify drains, Cloudflare HTTP/firewall, GCP, Azure Front Door); incremental ingest with rotation and gzip; signature + per-client behaviour detection; incidents with severity, possibly-successful hits, fix and nginx/Cloudflare block rules; optional background watch per source.
- Not built: an HTTP log-drain receiver (hosts that push logs need a public endpoint) and cloud log APIs; today logs must be on disk (synced, exported or mounted). Monitoring never changes the server.
- Tests: backend full suite 1566 passed, 2 skipped. New: test_site_monitor.py (18), test_route_review.py (3). Not verified against the user's real site, repo or logs.

# Native PentAGI-style autonomous pentest engine (2026-11-18)

- `backend/bughunter/pentest/` makes PentAGI's functionality native: `catalog.py` (every PentAGI role + function mapped to a BugHunter tool, confirmed against vxcontrol/pentagi's tool definitions), `flows.py` (Flow→Task→SubTask→Action state derived from a real run/plan/events), `engine.py` (flow = one investigation run driven by a profile-based orchestrator prompt). No external PentAGI server is used; the connector stays optional.
- Profiles: web_app, ecommerce, api, network. RPC `pentest.*`; agent tool `pentest_flow` for both agents (read actions allowed in Plan mode, create/start/stop/patch/submit gated). Panel section added to `src/PentagiBridgePanel.tsx`.
- The engine launches via `RunManager.start` (the proven scoped agent loop); SubTasks are the run's real `plan` subtasks (phase-grouped by keyword), Actions are the run's tool events. Honest limits: security binaries run through adapters and are marked needs_tool when not installed; Automation mode is autonomous and `submit` after a pause seeds a fresh continuation run.
- Tests: `backend/tests/test_pentest_engine.py` (8). Full backend suite 1579 passed, 2 skipped. UI 122 passed; the 3 mapping-research failures pre-date this work (reproduce on clean HEAD). Not yet exercised against a live target.

# ARTEX import, full native AI control, and Hinoki live check (2026-11-25)

Request: make ARTEX work with Hinoki without reducing ARTEX functionality; let the app's AI natively understand and control every part of ARTEX (adding UI only if missing); import the latest ARTEX; and test the app against the live site shop.keniindustries.com with both the Hinoki and the Claude Opus engines, in the app, with both chats visible.

## Measured facts (this machine, this session)
- Hinoki is live. `GET https://inference.hinoki.security/v1/models` with the stored key returned HTTP 200 and model `hinoki-offensive` ("Hinoki Offensive One", DeepSeek-V4.1-Flash-1017 base, 1M context, input $0.8/M, output $1.2/M). A minimal `chat/completions` returned HTTP 200, content "OK", 516 tokens. The app's selected provider is `hinoki`, model `hinoki-offensive` — matches.
- No Anthropic/Claude key is stored (keyring account `anthropic` is empty), so the Claude Opus engine cannot run yet.
- ARTEX service is not running locally (`/api/ready` and `/api/health` on 127.0.0.1:8787 refuse). The desktop app/backend is not running.
- Live target shop.keniindustries.com is up: HTTP/2 200, Next.js on Vercel (server: Vercel, x-powered-by: Next.js), HSTS set, home response `cache-control: private, no-store`.
- Project already exists and is authorized: `project_5f6c1ad755b14ad8aab7f7e4d9fb2c37` "shop.keniindustries.com — public review", scope `https://shop.keniindustries.com/`.

## ARTEX upstream import
- Vendored source `integrations/artex/runtime/source` is a gitignored local clone of https://github.com/BaaRai/ARTEX.git. Fetched and checked out HEAD `3cb06383fd99ffe7686abe1d375de11da7cfad54` (was `2411943…`, 176 commits). Local untracked extras preserved (`.env`, `scripts/poc`, `skills/edr-bypass-re`, `skills/php2shell`).
- Contract verified compatible before bumping: `server/dto.go` LLMProfileDTO change is additive only (`custom_headers_set`); agent keys stay `goals/planner/worker/mainagent` (`server/task_llm.go`); no route or createTask-payload changes in `server/server.go`; license still AGPL-3.0.
- Pins updated: `integrations/artex/source.json`, `artex_bridge.UPSTREAM_COMMIT`, and the three refs in `resources/artex-hinoki.md`.

## Hinoki <-> ARTEX binding (verified faithful, nothing reduced)
- `artex_bridge._hinoki_profile` builds a task-only OpenAI-format profile (base_url, model, pool_exclude=true, streaming=false), reads it back against the real DTO fields, binds it to the task and checks all four agent roles for overrides that would bypass Hinoki. These field names and role keys match the upstream DTO exactly. ARTEX still runs as its full independent Go+Postgres service; the bridge adds project scoping and Hinoki binding on top without removing capability.

## Full native AI control of ARTEX (new)
- The chat agent (`model_tools.py`) gained two tools covering the whole managed bridge surface: `get_artex` (status, profiles, task, finding, traffic, exchange, approvals, report) and `artex_control` (scan, attach, pause, resume, import_finding, decide). `get_artex` is plan-mode readable; `artex_control` is action-only. Allowing a held ARTEX action (`decide allowed`) follows the operator's Autonomous-requests setting; deny and pause are always permitted. `list_artex_tasks`/`get_artex_evidence` kept.
- The task-harness facade (`testing_service.py` aliases + `harness_actions.py`) gained `testing.profiles/attach/pending/decide/traffic/exchange/import_finding`, with the same decide-autonomy gate and project scoping. `artex.launch` stays closed behind `testing.start` (the catalog filter blocks `launch`).
- Prose/guide updated: `testing_capabilities.py` and `resources/artex-hinoki.md` now list the complete tool/action surface.
- UI: `src/ArtexPanel.tsx` already surfaces every part (connect, launch with profile selection/rotate/timeout, attach, pause/resume, Activity/Findings+inspect+import/graphs/Coverage/Approvals+allow-deny/Traffic+exchange/Report+download). No new screen was needed; the AI surface was brought to parity with it.

## Builds and tests (2026-11-25)
- `cd backend && .venv/bin/python -m pytest tests/test_artex_integration.py tests/test_hinoki.py -q`: 83 passed. The ARTEX integration test was extended to exercise the new `get_artex`/`artex_control` actions, the new `testing.*` catalog methods, and the decide-autonomy gate.
- Regression batch (artex, hinoki, agent_burp, website_audit, website_scanner, scan_outcome, chat_controls, chat_durable_work, gateway_direct): 138 passed.
- `npx tsc -p tsconfig.json --noEmit`: 0 errors.
- Full backend suite: 18 pre-existing failures, unrelated to this work and present before it. Root causes: 12 are autonomous-API-loop/harness tests whose in-test scripted HTTP doubles lack `reply.is_success`, which the uncommitted `providers.py` refactor now calls (production httpx path is fine); 5 are environmental (Playwright Chromium binary not installed — `playwright install chromium`); 1 is `test_reference_pack` seed-while-stopped behaviour. None involve ARTEX/Hinoki.

## Live two-engine test: status and exact steps
"Both engines" = the native website assessment run once per provider; ARTEX advanced is optional and separate.
- Hinoki side is ready now: provider already `hinoki`, project scoped+authorized, site up, Hinoki inference verified.
- Claude Opus side is blocked only by a missing key: Settings -> AI connections -> Anthropic API -> paste key -> select an Opus model (model IDs come from the account, like Hinoki).
- To run in-app and see both chats:
  1. Start the desktop app (backend + UI).
  2. With provider Hinoki and project "shop.keniindustries.com — public review", open Chat and send: `Test https://shop.keniindustries.com/ and report issues with evidence and coverage gaps.` -> Hinoki chat + findings.
  3. Switch the selected AI to Claude Opus (after adding the key); open a new Chat on the same project; send the same prompt -> Claude chat + findings. Compare both in the project's findings.
  - Optional ARTEX advanced: start the Go service + Postgres (see resources/artex-hinoki.md "Install and manage ARTEX"), connect it in the ARTEX panel, then `/artex scan https://shop.keniindustries.com/` binds the Hinoki connection to its planner/workers.
- Not done by me: I cannot drive the desktop GUI or supply the Anthropic key, so I did not execute the in-app runs or claim results. Everything I could verify without them is verified above.

## Next verifiable step
Add the Anthropic key and start the app, then run steps 2-3 above; the two chats and their findings are the deliverable to compare.

## Full-engine passthrough (2026-11-25, follow-up)
- Added `ArtexBridge.api(method, path, params, body)` and exposed it as chat-agent tool `artex_api` and harness alias `testing.api`, giving the AI direct control of the entire ARTEX REST API (agents, profiles, skills, custom tools, MCP, settings, templates, archives, intercept, traffic hooks, retests, companies, triggers, notify, and all reads). It flows through the existing `_request` (auth, TLS, 12 MiB cap, redaction) and calls `require_desktop_owner` on writes.
- Two boundaries kept inside `api()`: `POST /api/tasks` is refused and routed to the scoped `artex_control scan` (so target traffic still inherits project scope/exclusions via `validate_scope`), and `/api/auth/*` writes are refused (credentials stay in the connection panel). Path is validated (`/api/` prefix, no traversal/scheme/query/fragment).
- Note: the app is already fully autonomous by default (`autonomy.enabled` defaults True → every approval/effect/`approved=` guard short-circuits). The only always-on check is `policy.validate_scope` (per-target authorization), intentionally preserved.
- Tests: extended `test_artex_integration.py` to cover `artex_api`/`testing.api` reads, writes, and both refusals. `pytest tests/test_artex_integration.py tests/test_hinoki.py tests/test_agent_burp.py tests/test_chat_controls.py -q` → 95 passed.
