# ARTEX and Hinoki integration guide

BugHunter presents website testing as one application workflow. The selected AI reasons over the request and retrieves data and tools as needed. Native discovery runs through the existing Python gateway. The advanced assessment engine runs ARTEX as its original Go service with PostgreSQL. Hinoki Offensive One is an optional hosted reasoning provider for the same app harness.

Reference date: 25 November 2026. ARTEX source is pinned to `3cb06383fd99ffe7686abe1d375de11da7cfad54` from [BaaRai/ARTEX](https://github.com/BaaRai/ARTEX/tree/3cb06383fd99ffe7686abe1d375de11da7cfad54) (refreshed from the earlier `2411943…` snapshot). The [upstream project](https://github.com/Autumn-27/ARTEX) and AGPL-3.0 license are recorded in `integrations/artex/source.json`; the complete license is retained alongside it.

## Native PentAGI-inspired assessments

Normal requests such as `Find vulnerabilities in https://your-site.example/` reach the current model's tool selection. No engine name is required. The model can choose routine QA, native vulnerability assessment or the shared agent tools. Both agent runtimes expose `model_candidates` and `consult_model` to discover saved connections/account models and choose a model for a bounded reasoning or evidence-review subtask. The choice and reason are recorded; global model selection, task grants, local-only restrictions and connection spending controls are preserved. Consultations are reasoning, not proof that target actions ran.

`Scan https://your-site.example/ with PentAGI` and `/pentagi scan https://your-site.example/` now run native assessment phases with the selected BugHunter AI, including Hinoki. No `PENTAGI_*` connection or ARTEX service is needed. Both agents expose `pentest_flow`: create attaches to the current run, status/patch_subtasks track coverage, export reads its report, and existing Library, gateway, browser and adapter tools perform the work. In the task harness, discover these interfaces through `app_features` and call them through `app_action`.

The catalog maps responsibilities to shared tools; it does not instantiate upstream PentAGI specialists. Installed scanner integrations and task grants determine executable checks. Auto/Full access settings are inherited; Plan mode does not execute. The finished native report is delivered automatically into its linked Chat, with evidence, draft finding statuses, coverage gaps and a cached download. Unfinished phases produce an incomplete result. Explicitly saying `with external PentAGI` retains the optional separately configured upstream connector. See `docs/pentagi-haddix-commerce.md` in the source repository for commands and verification.

## Daily workflow

Use “Guide me through testing this website” for step-by-step help with the selected AI. Guidance uses the text-and-Library path and starts no scanner or execution task. When typing a website-test request, the Chat composer also offers **Guide me** and **Run for me**. The existing Plan execution mode forces guidance rather than starting a scan.

1. Configure the primary AI in Settings → AI connections for guidance and follow-up questions. Hinoki appears under Paid APIs.
2. Say “Test https://your-site.example/” and choose **Run for me**. The native QA workflow checks the requested page and eligible same-origin links, captured HTML for document language and image alt attributes, and JSON response syntax. It works with any selected provider.
3. Add “in the browser” to request a public Chromium snapshot. In Settings → General, enable automatic browser setup or install the runtime directly. Existing HTTP results stay available if browser setup or rendering is incomplete.
4. Review pass, fail, and skipped results in **Activity and results**. The same run and evidence appear in Tasks. Automatic conversation memory can retain an evidence-backed result within the project. Long chats keep their full local transcript and send a smaller checkpoint plus recent turns to the model.
5. Use the existing **Assessments** workspace for ARTEX configuration, graphs, findings, traffic, and reports. ARTEX service outages leave the last known linked state and completed native results available.
6. Stop all cancels native work and requests a pause for linked advanced tasks. Review interrupted runs in Tasks after reopening.

A request with no URL needs a selected project with exactly one scope URL. Multiple possible targets require an explicit URL. Explanatory questions stay in chat. Requests naming a different engine retain their explicit route.

## Architecture and data flow

```mermaid
flowchart LR
  User[Plain language request] --> App[BugHunter Chat and task harness]
  App <--> Brain[Selected AI including Hinoki API]
  App <--> Library[Cited Library and datasets]
  App --> Native[Native discovery and HTTP gateway]
  App --> Bridge[Python service adapter]
  Bridge --> Go[ARTEX Go planner and workers]
  Go <--> PG[ARTEX PostgreSQL and traffic store]
  Go --> Tools[Enabled scanner custom MCP and skill tools]
  Native --> Evidence[BugHunter evidence and reports]
  Bridge --> Evidence
```

The Go engine is not translated into Python or loaded into the React process. The adapter handles authenticated API requests, durable task links and evidence transfers. When Hinoki is the selected AI, launching an advanced assessment provisions its saved API connection as a task-specific ARTEX model profile for the planner and workers. Choosing explicit ARTEX profiles overrides this default. Connection inspection alone never provisions a profile or calls inference.

## ARTEX features and access

The pinned upstream provides a planner/worker loop, shared assets, per-task exploration graphs, linked anchors, scanner execution, custom tools, MCP servers, skills, persistent memory/workspaces, traffic capture, findings, retests, coverage and reports. It also provides its own scope/target gates, approvals, noise profiles, budgets, LLM profiles and provider rotation. See the [upstream reference](https://github.com/BaaRai/ARTEX/blob/3cb06383fd99ffe7686abe1d375de11da7cfad54/README.md).

BugHunter directly integrates task creation and history, linking existing tasks, pause/resume, model-profile selection and rotation, pending-action decisions, activity, exploration and asset graphs, coverage, captured traffic inspection, finding details/import and Markdown reports. The full console remains available for engine administration, browser capture extension setup, custom tool/MCP configuration, skills and advanced upstream features.

The AI discovers the enabled tool catalog and exact schemas on demand. It may request any enabled catalog tool through the main-agent task API. That API accepts an instruction; execution belongs to the engine and its agent bindings. Acceptance is not proof that a requested tool ran. Activity and tool-result receipts establish execution. Disabled tools remain disabled, and missing executables or MCP connections must be reported.

For complete engine control the agent can call the real ARTEX REST API directly through `artex_api` (chat agent) or `testing.api` (task harness): any `GET/POST/PUT/PATCH/DELETE` to an `/api/...` route — agents and their prompts/config, model profiles and pooling, skills, custom tools, MCP servers, settings, task templates and archives, intercept rules and tool-config, traffic hooks and rewrite rules, finding retests/deepen and status, companies, triggers, notifications, and every read. This is the engine's own API, not an invented one; the upstream main agent still dispatches tools and workers through its existing machinery, so acceptance of a request is not proof a tool ran — activity and tool-result receipts establish execution. Two routes keep their dedicated, scope-aware path and are refused by the passthrough: creating a task (`POST /api/tasks`) goes through the scoped scan so it inherits project scope and exclusions, and ARTEX login/password routes are managed in the connection panel, not by the model.

## Install and manage ARTEX

Requirements: Git, Docker with Compose v2, enough disk space for its source/image/toolchain, and an inference provider for the engine. Start the Docker engine before launching services.

From the BugHunter repository:

```sh
npm run artex:setup
npm run artex:check
npm run artex:up
npm run artex:logs
```

Setup checks out the pinned commit into ignored `integrations/artex/runtime/source`, generates a private `.env` with a random PostgreSQL password, and preserves upstream source and lockfiles. It does not start Docker, install model weights or submit a test target. `artex:up` builds from that checkout and starts PostgreSQL and the Go service.

Open `http://127.0.0.1:8787/setup`. Use the one-time setup token printed in `artex:logs` to set the ARTEX password. In BugHunter's assessment connection form, enter the service URL and password or an existing session token. The session token is stored in the OS credential store, bound to this BugHunter data directory and service origin. Passwords and session tokens are not stored in the SQLite connection settings. Select Hinoki in AI connections for automatic worker binding, or configure and select the service's own LLM profiles.

```sh
npm run artex:status
npm run artex:down
```

Stopping the Compose stack preserves its volumes. The Go service is independent of the desktop lifecycle: closing BugHunter is not a promise that all advanced tasks have stopped. Use Stop all or pause linked tasks before closing when you want testing to stop. Restore the original connection URL to control tasks linked to a different instance.

For a pre-existing service, installation is unnecessary. Connect it from the same form. Remote instances require HTTPS; HTTP is accepted on loopback. A custom CA bundle can be supplied without disabling certificate validation.

Backend environment configuration is also supported:

```sh
export ARTEX_API_URL=http://127.0.0.1:8787
export ARTEX_API_TOKEN='your-session-token'
# Optional: export ARTEX_CA_BUNDLE=/absolute/path/to/ca.pem
```

Environment credentials apply only to the matching configured origin. Remove them from the backend environment to disconnect that connection.

## Get Hinoki and select it as the main AI

The [official Hinoki site](https://hinoki.security/) offers Hinoki Offensive One through its [account console](https://app.hinoki.security/). Public material reviewed did not provide an official downloadable model repository, GGUF, checkpoint, hardware specification or local inference command. No unrelated repository or substitute weights are installed under its name.

The official inference endpoint `https://inference.hinoki.security/v1/models` returned HTTP 401 with a structured authentication error without credentials on the reference date. This verifies a reachable authenticated API surface, not account access, an exact model ID, native tool support or successful inference.

1. Create/sign into the official account and obtain an API key with the required account access and credits.
2. In BugHunter Settings → AI connections → Paid APIs, select Hinoki Offensive One.
3. Save the API key. The default base URL is `https://inference.hinoki.security/v1`; use the account's documented endpoint if it differs.
4. Refresh models and select an exact ID returned by `/models`. If the account requires a documented custom ID, enter that exact value. The app does not invent or hardcode a model ID.
5. Save the connection. The provider applies its own limits by default. A daily Chat budget is shown when verified rates are already saved. It covers Chat, its memory requests, and tasks with only Computer access.
6. Open a chat and send a short message to check inference. **Refresh models** checks the account catalog.

Hosted inference requires no local GPU or model download. Requests go to the configured provider. Local-only inference blocks Hinoki. Existing tasks retain their provider snapshots; new tasks use the selected primary connection.

The provider is connected to regular Chat, investigation runs, the operator/harness tool loop, model discovery, stored credentials and explicit model routing. Native function calls are passed through the same app tools as other providers. The existing prompt tool protocol is used when the endpoint rejects native tool parameters. Model and task quality still depend on actual model behavior; protocol wiring alone does not prove reliable use of every tool.

To run an autonomous assessment with Hinoki and ARTEX:

1. Save Hinoki as the selected AI, including its account key, exact model ID and API base URL. Disable local-only inference for this hosted connection.
2. Connect the running ARTEX service in **Assessments → Connection & setup**.
3. Select a scoped project, enter the assessment goal, leave **Model profiles & limits** without an explicit profile selection, and press **Start assessment**. Alternatively, send `/artex scan https://your-site.example/` in Chat, or use `testing.start` through the app harness. Routine Chat QA remains its existing native workflow.
4. Inspect worker activity, coverage, captured evidence and findings in Assessments. Pause/resume and Stop all apply to the linked ARTEX task. Actions held by ARTEX's existing target and action controls remain visible for review.

The launch adapter reads the Hinoki key from the OS credential store and sends it over the authenticated connection to ARTEX's profile API. ARTEX stores that worker credential in its own profile store. BugHunter stores only profile IDs, provider/model metadata and task links; it never writes the key into its task records or SQLite connection settings. CLI subscription sessions are never exported.

Managed profiles use OpenAI Chat Completions format with streaming disabled and are excluded from ARTEX's global failover pool. Matching profiles are reused. A changed key, model or endpoint creates a new profile, preserving existing task bindings; the global active profile is left alone. Changed or duplicate managed profile metadata requires review instead of automatic overwrite. Missing credentials, invalid endpoints and local-only inference block advanced launch without falling back to another model. Explicit ARTEX profile selections take precedence.

ARTEX's per-agent model assignments take precedence over task profiles. Automatic Hinoki launch checks the goal decomposer, planner, worker and main agent bindings and blocks conflicting overrides. In ARTEX agent settings, leave those agents following the task profile to use automatic Hinoki binding; BugHunter never rewrites global agent assignments. Later console changes remain under ARTEX's runtime configuration.

ARTEX runs independently: its timeout and token/turn budgets govern worker calls. BugHunter's ordinary Chat spending limit does not cover ARTEX calls. `artex.status` and `testing.capabilities` report the default worker inference selection without testing account access; a successful task submission is not evidence of successful Hinoki inference or scanner execution.

## Data and tools available to the primary AI

Models receive one provider-independent testing guide, including plain-language routing, engine features, evidence rules and tool discovery. This applies to API providers, local models and the subscription transports, as well as the task operator. `testing.guide` exposes this full reference in bounded pages.

The existing harness provides Library source discovery, cited search and source reading; dataset/training preparation and status through app features; Burp evidence; source route review; browser/desktop actions; adapters; files and commands when granted; connected plugins; and reports. Hinoki uses these same interfaces. Switching providers does not duplicate datasets, retrain model weights or load the whole Library into every prompt. Project scoping, source citations and task access remain in force.

Investigation-model tools include:

- `get_testing_capabilities` and `get_testing_guide`: discover engine readiness and read setup/tool instructions.
- `start_website_assessment`: start native discovery and attach advanced testing for the current scoped project. `request_id` makes repeated submissions idempotent.
- `get_website_assessment`: read native results and advanced task status for that request ID.
- `list_assessment_tools`: retrieve live tool keys, descriptions, exact schemas and agent bindings. Search and page rather than loading the whole catalog.
- `delegate_assessment_tool`: request a discovered tool for a linked assessment, then inspect activity for the result.
- `list_artex_tasks` and `get_artex_evidence`: read linked tasks, findings, activity, graphs, coverage, scope and outcome.
- `get_artex`: read any other part of the engine — `action` of `status`, `profiles`, `task`, `finding`, `traffic`, `exchange`, `approvals` or `report`.
- `artex_control`: drive the engine — `action` of `scan`, `attach`, `pause`, `resume`, `import_finding` or `decide`. Pausing and denying a held action are always allowed; allowing a held action (`decide` with `allowed`) follows the operator's Autonomous-requests setting. Launches and submissions are acknowledgements, not results.
- `artex_api`: call any engine REST route directly for full control — `method` (`GET/POST/PUT/PATCH/DELETE`) and `path` (`/api/...`), with optional `params` and `body`. Covers agents, profiles, skills, tools, MCP, settings, templates, archives, intercept, traffic hooks, retests, companies, triggers, notifications and every read. `POST /api/tasks` is refused here (use `artex_control` `scan`, which carries project scope) and ARTEX credential routes are not callable.

Task-harness `app_features` also exposes `testing.capabilities`, `testing.guide`, `testing.tools`, `testing.start`, `testing.status`, `testing.delegate`, `testing.tasks`, `testing.task`, `testing.profiles`, `testing.control`, `testing.resource`, `testing.finding`, `testing.traffic`, `testing.exchange`, `testing.pending`, `testing.decide`, `testing.attach`, `testing.import_finding`, `testing.export` and the full-control `testing.api` — the same reach the chat agent has. The harness binds project IDs and linked tasks to the current conversation's project. Plan mode exposes inspection only. Stored credentials are never model tools; allowing a held engine action follows the operator's Autonomous-requests setting, while denying and pausing are always permitted.

The primary AI should select relevant tools across the app, inspect actual availability, retain citations and report observed results. It should not tell users to learn internal command names or present the product as a collection of repositories.

## Evidence, scope and lifecycle

Task launch records the project's URL scope and exclusions, enables the upstream target gate and includes exclusion rules in the task payload. The service has its own execution and approval controls. BugHunter's native HTTP gateway does not enforce individual requests made by the separate ARTEX service. Upstream URL rules and target approvals must not be represented as an identical copy of the local gateway's enforcement.

Imported findings retain their originating instance, task/finding IDs, remote verification status and a redacted evidence snapshot. They enter BugHunter as hypotheses. A remote `verified` label is preserved as provenance and does not create a local confirmation. Existing imports are returned rather than duplicated or overwritten after local review.

Traffic is a shared service capture filtered by project host. It is not falsely labeled task-exclusive. Full exchanges are checked against local project URL scope and exclusions before being returned. Secrets are redacted; raw stored traffic remains in the originating service.

Durable launch receipts prevent automatic replay after timeouts, malformed responses or interrupted submissions. When a submission is unconfirmed, inspect task history and link the accepted task before submitting another. A task ID is never guessed from an error. Stop and resume generation checks handle a stop arriving while a launch or resume is in flight. Cancellation failures retain task links and report the failure.

Chat-started advanced assessments automatically deliver their finished Markdown report into the originating conversation. This includes explicit ARTEX commands, combined native/advanced scans and assessments started through the main agent or task harness. The desktop's background worker retrieves reports without another model call and continues tracking while a different chat or workspace is open. After restarting the desktop, saved pending deliveries and older chat links are recovered without resubmitting or resuming assessments.

Delivery waits for ARTEX's `done` or `failed` state; failed assessments are labeled **partial report**. Running and paused tasks do not produce a finished-report message. A conversation receives one saved report per linked task, including across repeated polling, concurrent replies and restarts. Resuming an already reported task does not replace that snapshot. Start a new task for a new report delivery.

The full redacted report is saved locally and can be downloaded from its Chat message even if ARTEX later becomes unavailable. Chat previews are limited to 60,000 characters; longer reports explicitly indicate that the complete Markdown is available through **Download assessment report**. Delivery never promotes imported findings to local confirmations.

Transient status/report failures retain the pending delivery and retry with backoff from 5 seconds up to 5 minutes. Chat shows delayed-delivery status. Restore the originating ARTEX connection to retrieve its report; credentials for a different instance are never used for that task. Deleted chats are not recreated, and deleting a project removes its delivery records.

## Performance and operating limits

The assessment UI is a separate lazy-loaded frontend chunk. Ordinary chats without assessment links do not contact ARTEX, start Docker or enumerate its tools. Pending linked assessments are checked by the desktop report worker; the visible Chat refreshes locally saved deliveries every 5 seconds. Graphs, traffic and coverage load when their views are opened. The graph overview renders at most 80 nodes and offers the complete snapshot separately. Activity is bounded to 300 events per fetch; approval and traffic history use 50-row pages. HTTP responses are capped at 12 MiB with connection and request timeouts.

The live tool catalog is cached for 60 seconds, returned in filtered pages and omitted from base prompts. No new frontend dependencies are added for the adapter or graph view. Go remains responsible for its own worker concurrency and execution, rather than running through a Python reimplementation.

The bundled Compose override caps ARTEX at 2 CPUs and 3 GiB of RAM, sets `GOMAXPROCS=2`, and caps PostgreSQL at 0.5 CPU and 512 MiB. Override `ARTEX_CPU_LIMIT`, `ARTEX_MEMORY_LIMIT`, `ARTEX_GOMAXPROCS`, `ARTEX_POSTGRES_CPU_LIMIT` and `ARTEX_POSTGRES_MEMORY_LIMIT` in the launch environment when needed. Build-time resource use is separate from these runtime caps. Scanner processes can hit memory limits; check container logs if work is killed.

Generated defaults bound engine tasks to 500,000 tokens and 100 turns, with per-intent limits of 100,000 tokens and 25 turns, and use the balanced noise profile. Per-task wall time defaults to 1,800 seconds. Configure budgets and worker profiles deliberately for the host and inference service.

These controls bound overhead; they are not a measured promise of zero performance regression. Live throughput, latency and memory must be measured with a running service and representative workloads. Hosted Hinoki removes local model computation, while network latency and provider limits remain.

## Verification and troubleshooting

```sh
npm run build
npm run test:routing
cd backend
.venv/bin/python -m pytest tests/test_artex_integration.py tests/test_hinoki.py -q
```

The tests use upstream-shaped contract responses and check real application dispatch, task binding, duplicate prevention, stop races, approvals, evidence import, raw HTTP handling, tool discovery/delegation and Hinoki request formats. They also cover managed worker profile creation/reuse, key/model/endpoint rotation, explicit profile overrides, changed profile metadata, invalid Hinoki configuration and stop during provisioning. They do not prove that a live model reasoned correctly or that an upstream scanner executed successfully.

The pinned upstream Go service also compiled successfully on this Mac. A live check against that binary and a disposable PostgreSQL instance passed setup/authentication, readiness, profile and task APIs, activity, findings, both graphs, coverage, approvals, report export and pause. That check configured no inference provider and ran no target tools; it does not establish Hinoki inference or scanner execution.

For a repeatable live check, compile `./cmd/artex` from the pinned source checkout with `go build -o /absolute/path/artex ./cmd/artex`, then run from the BugHunter repository:

```sh
backend/.venv/bin/python scripts/smoke_artex_service.py --binary /absolute/path/artex
```

Add `--inference-fixture` to run the real Go goal decomposer, planner and worker against a deterministic loopback model implementing the Hinoki wire protocol. The worker performs one GET against a disposable loopback target, calculates its SHA256 digest locally and records that observed tool output. The planner proves the goal using the recorded fact; the background report worker then saves the completed ARTEX report into Chat and verifies its cached download. This check needs `curl` as well as the PostgreSQL CLI tools. It uses no hosted key and does not establish live Hinoki inference or offensive scanner behavior:

```sh
backend/.venv/bin/python scripts/smoke_artex_service.py --binary /absolute/path/artex --inference-fixture
```

This optional check requires `initdb`, `pg_ctl` and `createdb` from PostgreSQL, uses temporary loopback services, and shuts them down before exit.

- Docker engine unavailable: start Docker Desktop/your Docker engine, then retry `artex:up`.
- Setup not complete: read the startup token and finish the upstream `/setup` form.
- Expired service session: reconnect with the password or a fresh token. Upstream sessions expire and may be revoked by password changes.
- No advanced-worker inference: configure a valid LLM profile in the advanced console. A main-app CLI subscription is not an API credential.
- Hinoki HTTP 401: check the account key and official account setup. No local hardware change fixes an invalid hosted credential.
- Hinoki model missing: refresh the catalog or use an exact ID documented for that account.
- Tool absent/disabled: inspect the live catalog, agent bindings, executable installation and MCP connections in the advanced settings.
- A task was accepted but no tool result exists: inspect activity and pending approvals; do not report completion from acceptance alone.
- Unconfirmed submission: inspect task history and link its task. Avoid blind retries.

Read the upstream [ARTEX README](https://github.com/BaaRai/ARTEX/blob/3cb06383fd99ffe7686abe1d375de11da7cfad54/README.md) for engine administration and the [official Hinoki site](https://hinoki.security/) for current account access. Vendor performance claims do not establish that either component is the best choice for every workload.
