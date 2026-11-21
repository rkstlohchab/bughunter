# ARTEX and Hinoki integration guide

BugHunter presents website testing as one application workflow. The selected AI reasons over the request and retrieves data and tools as needed. Native discovery runs through the existing Python gateway. The advanced assessment engine runs ARTEX as its original Go service with PostgreSQL. Hinoki Offensive One is an optional hosted reasoning provider for the same app harness.

Reference date: 21 November 2026. ARTEX source is pinned to `2411943de6fece8d606960c516906a428b0f1010` from [BaaRai/ARTEX](https://github.com/BaaRai/ARTEX/tree/2411943de6fece8d606960c516906a428b0f1010). The [upstream project](https://github.com/Autumn-27/ARTEX) and AGPL-3.0 license are recorded in `integrations/artex/source.json`; the complete license is retained alongside it.

## Daily workflow

Use “Guide me through testing this website” for step-by-step help with the selected AI. Guidance uses the text-and-Library path and starts no scanner or execution task. When typing a website-test request, the Chat composer also offers **Guide me** and **Run for me**. The existing Plan execution mode forces guidance rather than starting a scan.

1. Configure the primary AI in Settings → AI connections. Hinoki appears under Paid APIs alongside the existing providers.
2. Configure the advanced service once under Advanced workspaces → Assessments → Connection & setup.
3. Say “Test https://your-site.example/”, “Scan the website at https://your-site.example/”, or “Can you audit this website?” with a selected scoped project. A command prefix and engine name are optional.
4. Native discovery starts and, when connected, the advanced assessment is attached to the conversation. A missing advanced connection leaves native discovery available. An advanced-service failure is reported without discarding native results.
5. Follow native results and advanced progress in Chat. Open assessment details for graphs, findings, traffic, approvals and the report.
6. Stop all latches the app stop state, cancels native work and requests a pause for linked advanced tasks. Resume tasks enables future work; it does not replay previous scans. Advanced tasks can be resumed individually.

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

The Go engine is not translated into Python or loaded into the React process. The adapter handles authenticated API requests, durable task links and evidence transfers. Main-app model credentials and advanced-worker model profiles are separate. Selecting Hinoki as the main AI does not silently copy its key into the advanced engine.

## ARTEX features and access

The pinned upstream provides a planner/worker loop, shared assets, per-task exploration graphs, linked anchors, scanner execution, custom tools, MCP servers, skills, persistent memory/workspaces, traffic capture, findings, retests, coverage and reports. It also provides its own scope/target gates, approvals, noise profiles, budgets, LLM profiles and provider rotation. See the [upstream reference](https://github.com/BaaRai/ARTEX/blob/2411943de6fece8d606960c516906a428b0f1010/README.md).

BugHunter directly integrates task creation and history, linking existing tasks, pause/resume, model-profile selection and rotation, pending-action decisions, activity, exploration and asset graphs, coverage, captured traffic inspection, finding details/import and Markdown reports. The full console remains available for engine administration, browser capture extension setup, custom tool/MCP configuration, skills and advanced upstream features.

The AI discovers the enabled tool catalog and exact schemas on demand. It may request any enabled catalog tool through the main-agent task API. That API accepts an instruction; execution belongs to the engine and its agent bindings. Acceptance is not proof that a requested tool ran. Activity and tool-result receipts establish execution. Disabled tools remain disabled, and missing executables or MCP connections must be reported.

This integration does not expose an invented universal direct-execution API. The upstream main agent dispatches tools and workers through its existing machinery. Finding retests and other specialized operations can be requested through available engine tools or administered in the full console.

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

Open `http://127.0.0.1:8787/setup`. Use the one-time setup token printed in `artex:logs` to set the ARTEX password. Configure the service's LLM profiles. In BugHunter's assessment connection form, enter the service URL and password or an existing session token. The session token is stored in the OS credential store, bound to this BugHunter data directory and service origin. Passwords and session tokens are not stored in the SQLite connection settings.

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
5. Enter current account pricing and the desired budget, confirm pricing, and save the connection. Existing paid-provider budget controls apply.
6. Test the connection. The metadata check verifies the selected model is listed; a real task is still needed to verify inference and tool behavior.

Hosted inference requires no local GPU or model download. Requests go to the configured provider. Local-only inference blocks Hinoki. Existing tasks retain their provider snapshots; new tasks use the selected primary connection.

The provider is connected to regular Chat, investigation runs, the operator/harness tool loop, model discovery, stored credentials and explicit model routing. Native function calls are passed through the same app tools as other providers. The existing prompt tool protocol is used when the endpoint rejects native tool parameters. Model and task quality still depend on actual model behavior; protocol wiring alone does not prove reliable use of every tool.

To use Hinoki for ARTEX's planner/workers as well, configure an OpenAI-format LLM profile in the advanced console using the same documented base URL, account key and exact model ID. Choose that profile when launching an assessment. The app does not export API keys or CLI subscription sessions automatically.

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

Task-harness `app_features` also exposes `testing.capabilities`, `testing.guide`, `testing.tools`, `testing.start`, `testing.status`, `testing.delegate`, `testing.tasks`, `testing.task`, `testing.control`, `testing.resource`, `testing.finding`, `testing.import_finding` and `testing.export`. The harness binds project IDs and linked tasks to the current conversation's project. Plan mode exposes inspection only. Credentials and approval decisions are not model tools.

The primary AI should select relevant tools across the app, inspect actual availability, retain citations and report observed results. It should not tell users to learn internal command names or present the product as a collection of repositories.

## Evidence, scope and lifecycle

Task launch records the project's URL scope and exclusions, enables the upstream target gate and includes exclusion rules in the task payload. The service has its own execution and approval controls. BugHunter's native HTTP gateway does not enforce individual requests made by the separate ARTEX service. Upstream URL rules and target approvals must not be represented as an identical copy of the local gateway's enforcement.

Imported findings retain their originating instance, task/finding IDs, remote verification status and a redacted evidence snapshot. They enter BugHunter as hypotheses. A remote `verified` label is preserved as provenance and does not create a local confirmation. Existing imports are returned rather than duplicated or overwritten after local review.

Traffic is a shared service capture filtered by project host. It is not falsely labeled task-exclusive. Full exchanges are checked against local project URL scope and exclusions before being returned. Secrets are redacted; raw stored traffic remains in the originating service.

Durable launch receipts prevent automatic replay after timeouts, malformed responses or interrupted submissions. When a submission is unconfirmed, inspect task history and link the accepted task before submitting another. A task ID is never guessed from an error. Stop and resume generation checks handle a stop arriving while a launch or resume is in flight. Cancellation failures retain task links and report the failure.

## Performance and operating limits

The assessment UI is a separate lazy-loaded frontend chunk. Opening ordinary Chat does not contact ARTEX, start Docker, enumerate its tools or fetch its graphs. Graphs, reports, traffic and coverage load when their views are opened. The graph overview renders at most 80 nodes and offers the complete snapshot separately. Activity is bounded to 300 events per fetch; approval and traffic history use 50-row pages. HTTP responses are capped at 12 MiB with connection and request timeouts.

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

The tests use upstream-shaped contract responses and check real application dispatch, task binding, duplicate prevention, stop races, approvals, evidence import, raw HTTP handling, tool discovery/delegation and Hinoki request formats. They do not prove that a live model reasoned correctly or that an upstream scanner executed successfully.

The pinned upstream Go service also compiled successfully on this Mac. A live check against that binary and a disposable PostgreSQL instance passed setup/authentication, readiness, profile and task APIs, activity, findings, both graphs, coverage, approvals, report export and pause. That check configured no inference provider and ran no target tools; it does not establish Hinoki inference or scanner execution.

For a repeatable live check, compile `./cmd/artex` from the pinned source checkout with `go build -o /absolute/path/artex ./cmd/artex`, then run from the BugHunter repository:

```sh
backend/.venv/bin/python scripts/smoke_artex_service.py --binary /absolute/path/artex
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

Read the upstream [ARTEX README](https://github.com/BaaRai/ARTEX/blob/2411943de6fece8d606960c516906a428b0f1010/README.md) for engine administration and the [official Hinoki site](https://hinoki.security/) for current account access. Vendor performance claims do not establish that either component is the best choice for every workload.
