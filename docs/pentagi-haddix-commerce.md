# PentAGI + Haddix Methodology + Commerce Quote Coverage

This integration supports two engines:

- **BugHunter-native investigation (primary):** uses the already-selected BugHunter model through `RunManager` and the existing approval/policy gateway. Claude Code, Codex, Gemini CLI subscriptions, local Ollama/Crucible, and cloud/API providers retain their existing credentials, pricing checks and local-only settings. No extra AI key is necessary.
- **External PentAGI (optional):** runs as a separate, independently managed deployment. BugHunter can read its flow summaries and explicitly launch, check or stop flows for local or deployed project URLs. CLI subscriptions are not interchangeable with PentAGI's API provider credentials.

The handoff generator uses [Jason Haddix's Bug Hunter's Methodology](https://github.com/jhaddix/tbhm) topic structure to create a scoped investigation checklist. This is an authored adaptation, **not** a verbatim reproduction of Haddix's material.

## TBHM from the Library

The checklist above is linked to 33 TBHM sections built from the two "Bug Hunter's Methodology Live" decks stored in the Library (Day One Recon, Day Two Application Analysis); each section names its deck pages. At runtime the app reads those pages, and the matching talk recordings, to cite real slide and talk excerpts (`backend/bughunter/tbhm.py`). Sources are found by title, so a fresh install with the decks imported works the same; without them the sections fall back to the authored outline and say so.

- Website tasks in chat receive a TBHM outline plus the sections that match the request.
- Both agents have `tbhm_methodology` (outline or one cited section) and `tbhm_progress` (per-project coverage with the deck's green/orange/red legend).
- The investigation started by **Run with selected BugHunter AI** gets the stage-to-section links and the TBHM workflow in its plan.
- RPC: `tbhm.outline`, `tbhm.section`, `tbhm.progress`, `tbhm.record`.

## Use the existing BugHunter AI

Open **Web testing > Tests** and select a saved, scoped project. Click **Run with selected BugHunter AI**. This starts an investigation with `RunManager.start` and a Haddix/commerce plan, using the model currently selected in BugHunter Settings. The run stays within BugHunter's existing action-approval workflow.

The selected provider may be Claude Code, Codex or Gemini CLI subscription, Ollama/Crucible local inference, or an already configured paid/hosted API provider. No `PENTAGI_*` environment variables are necessary for the native run. Existing local-only restrictions and paid-provider preflight checks remain in force.

An independently deployed PentAGI service can reuse a reachable Ollama server when configured separately, but it cannot directly use BugHunter's signed-in CLI subscription sessions. API keys saved in BugHunter's keyring are not exported into PentAGI.

## Configure the optional external PentAGI connection

Deploy PentAGI separately using its [upstream documentation](https://github.com/vxcontrol/pentagi). Create a Bearer token under PentAGI Settings > API Tokens.

Start the BugHunter backend with the following environment variables:

```sh
export PENTAGI_API_URL="https://127.0.0.1:8443"
export PENTAGI_API_TOKEN="your-private-api-token"
# The exact provider name configured in PentAGI, not the BugHunter model selection.
export PENTAGI_MODEL_PROVIDER="your-pentagi-provider"
# Optional: provide your PentAGI server's trusted CA certificate.
export PENTAGI_CA_BUNDLE="/path/to/ca.pem"
```

The bridge uses PentAGI's `GET` and `POST /api/v1/flows/` and `GET` and `PUT /api/v1/flows/{id}` endpoints. TLS verification stays enabled. An HTTP origin is accepted only for loopback development. The token is not written to BugHunter's SQLite database or included in RPC responses.

Open **PentAGI automatic scan launcher** under **Web testing > Start** or **Web testing > Tests**. Select a project with recorded scope and authorization, review its URLs, check the launch box, then select **Start PentAGI scan**. Deployed HTTP(S) websites and local URLs are supported. The PentAGI instance may run locally or at a configured HTTPS endpoint, and its execution environment must be able to reach the project URLs. BugHunter records the returned PentAGI flow ID for status refresh and stop. PentAGI executes requests outside BugHunter's policy gateway, so its own configuration controls the scan.

Open **PentAGI flow history** under **Web testing > Start** or **Web testing > Suggested checks**, then select **Read PentAGI flows**. The list shows flow titles and statuses from the configured instance, regardless of the selected BugHunter project.

In **Chat**, send **Show PentAGI flow history** or `/pentagi history`. BugHunter saves the flow titles and statuses in that conversation. For a scoped read-only website review, send **Audit my authorized website** and review the target and allowed paths before starting.

### Launch directly from Chat

After configuring the three `PENTAGI_*` variables above, send a website URL by itself or an explicit command in a regular chat:

```text
https://your-site.example/shop
Scan https://your-site.example/shop with PentAGI
/pentagi scan https://your-site.example/shop
```

This launches automatically from your message, without selecting a BugHunter model or opening a setup panel. The external PentAGI instance and its provider must already be running and configured. BugHunter does not install the instance or generate API credentials.

With no project selected, BugHunter creates or reuses a project scoped to that exact URL prefix and records the direct chat request. With a project selected, the URL must fit its existing scope and exclusions; the scan receives only the submitted URL prefix. Both deployed and local HTTP(S) targets are accepted. URLs with credentials, query parameters, or fragments are rejected. For local targets, loopback addresses refer to the PentAGI execution environment; use a URL reachable from its container. No automatic URL rewriting occurs.

The reply contains a persistent flow card with automatic status polling, **Refresh PentAGI status**, and **Stop PentAGI scan**. You can also send `/pentagi status` or `/pentagi stop` for the latest flow in that conversation. **Stop all** and deleting the conversation request cancellation of its active external flows. Closing a chat view leaves the external flow running; reopening the conversation restores its controls.

Repeated submissions reuse an active flow for the same target, and request IDs prevent resubmitting the same request after a lost reply. If PentAGI does not return a confirmed flow ID, BugHunter records the diagnostic and blocks another automatic submission. Inspect the instance's flow history; if no flow was created, explicitly send `/pentagi retry <URL>`.

## Commerce lab coverage

The disposable 127.0.0.1 cart lab now tests:

- Client-controlled item pricing and invalid quantities
- Coupon eligibility, stacking, minimum spend, replay
- Food delivery fee and menu/add-on price integrity
- Synthetic checkout quote: shipping amount, currency, client total and payment-state claims

Checkout tests remain **quote-only**. Neither variant can create an order, process a payment, or fulfill a purchase. Each test is executed against a deliberately vulnerable variant and a fixed control, then correlated with actual action/traffic receipts. Findings remain lab-marked drafts.

## Verification

```sh
cd backend
uv run pytest -q tests/test_pentagi_chat.py tests/test_pentagi_bridge.py tests/test_checkout_lab.py tests/test_commerce_audit.py
cd ..
npx tsc --noEmit
```

The bridge unit tests use mocked responses. Chat integration tests use a temporary HTTP contract server on loopback to verify project creation, local and deployed target handling, the actual launch/status/stop HTTP requests, duplicate handling and cancellation. Deployed target URLs are fixture data; no requests are sent to those websites. They do not run a real PentAGI scan. A real launch check requires a running PentAGI instance, a configured provider and token, and a reachable target.

## Native autonomous pentest engine (no external PentAGI required)

BugHunter now reproduces PentAGI's model on its own stack, so the AI runs PentAGI's techniques without deploying or depending on an external PentAGI server (`backend/bughunter/pentest/`).

- **Faithful catalog** (`catalog.py`): every PentAGI agent role (orchestrator, pentester, coder, installer, searcher, memorist, adviser, enricher, reporter, generator, refiner, reflector, assistant) and every agent function (`terminal`, `file`, `browser`, `web_search`, `search_in_memory`/`store_in_memory`, `search_guide`/`search_answer`/`search_code`, the specialist delegation tools, and the flow-control functions `get_flow_status`/`stop_flow`/`submit_flow_input`/`patch_flow_subtasks`/`wait_flow_completion`) is mapped to the BugHunter tool that performs the same job. Security binaries (nmap, nuclei, ffuf, httpx, sqlmap, hydra, …) run through BugHunter's own adapters; ones not installed are marked `needs_tool`.
- **Faithful state model** (`flows.py`): Flow → Task → SubTask → Action with PentAGI's exact statuses, derived from a real investigation run, its plan and its events.
- **Engine** (`engine.py`): a flow is one autonomous investigation run driven by a PentAGI-style orchestrator prompt built from a profile's phases (recon → enumeration → analysis → vulnerability discovery → confirmation → reporting). Profiles: `web_app`, `ecommerce`, `api`, `network`. Everything runs through the scoped policy gateway, approvals, adapters, TBHM, route review and site monitoring.
- **RPC**: `pentest.catalog|profiles|list|create|start|status|stop|patch_subtasks|submit`. **Agent tool**: `pentest_flow` (both the chat agent and the investigation agent). **UI**: the cart-lab PentAGI panel's "Autonomous pentest (native PentAGI engine)" section starts a flow and shows its Flow→Task→SubTask→Action state live.
- The optional external PentAGI connector also launches flows for local or deployed project targets, but it is not required for native testing.
