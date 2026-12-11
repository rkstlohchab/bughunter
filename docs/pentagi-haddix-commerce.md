# Native assessments, PentAGI reference and commerce coverage

BugHunter uses the supplied PentAGI repository as a reference for assessment responsibilities and phase planning. The native flow runs inside BugHunter with the selected AI, existing tools, Library, scope, evidence store and Chat reports. It does not require an external PentAGI server or a second AI credential. The optional external connector remains available for a separately managed deployment.

## Run from Chat

Use Hinoki or any configured reasoning model and describe the work normally:

```text
Find vulnerabilities in https://your-site.example/shop
Check this API for security weaknesses: https://your-site.example/api
```

The current model chooses whether to answer, start routine website QA, start a native vulnerability assessment, or continue with the broader agent tools. You do not need to name PentAGI, ARTEX or a scanner. Generic website requests also reach the model's tool selection instead of forcing the same QA workflow for every task. Greetings and explanations can receive an ordinary answer; the explicit Guide mode stays read-only.

The native assessment uses the profile's phase plan and current task access settings. Its progress card provides cancellation; the finished report appears in the originating Chat with a download button. Existing direct commands remain shortcuts: `/pentagi scan <URL>`, `/pentagi status` and `/pentagi stop`. `Show PentAGI flow history` and `/pentagi history` read saved native flows without invoking a model. `/scan <URL>` retains the explicit bounded discovery path.

With no project selected, BugHunter creates or reuses a project scoped to the submitted URL prefix. With a project selected, the target must fit its recorded scope and exclusions. URLs containing credentials, query parameters or fragments are rejected. Requests use the existing gateway and action workflow. Auto uses the access you selected; Full access can include command and installation tools; Plan mode does not start execution. Missing tools or grants remain explicit blockers.

Closing Chat does not cancel work. Deleting the conversation or using Stop all cancels active work; resuming global tasks does not replay assessments. Request IDs make a lost-reply retry reuse the original submission. Reports have durable delivery receipts, survive restarts, preserve concurrent replies, and can be downloaded from the saved copy without another model call.

## Use the existing AI tool surface

Both agent runtimes expose `pentest_flow`. Hinoki can create an assessment, inspect or update its phases, use project tools and Library knowledge, and read the report. Creating a flow from an agent attaches its plan to that agent's current run, avoiding a competing child run. The agent continues with the same model and permissions.

Both runtimes also expose `model_candidates` and `consult_model`. The coordinator can discover saved connections and account model catalogs, then choose a model for bounded planning, code review or evidence analysis with a recorded reason. Consultations use that connection's credentials and spending controls, preserve local-only restrictions, and leave global model selection unchanged. Consulted models receive the supplied subtask context without target-action tools. Their suggestions still require real execution evidence. A task allows at most six consultations. Models with unknown prices cannot inherit another model's verified rates; a finite budget requires the chosen model's own rates. With provider-limit mode and no finite local cap, account-discovered model IDs can be used without invented rates.

The profile phases are recon, enumeration, analysis, vulnerability discovery, confirmation and reporting. Profiles are `web_app`, `ecommerce`, `api` and `network`; a profile is a plan, not proof that every check ran. The catalog maps PentAGI-inspired responsibilities to native capabilities. It does not launch separate upstream specialist agents or claim identical coverage. Registered adapters, installed binaries, gateway readiness and task grants determine executable checks.

Shared tools include Library search/read, methodology guidance, scoped HTTP/browser tools, adapter discovery, source review where configured, evidence capture and draft findings. In the task harness, `app_features` discovers `pentest.*`, `tools.*` and `testing.*` actions; `app_action` executes their validated project-scoped interfaces. Native assessment execution does not depend on the ARTEX connection. ARTEX remains an available separate worker engine.

RPCs:

- `pentest.catalog`, `pentest.profiles`, `pentest.list`
- `pentest.create`, `pentest.start`, `pentest.status`, `pentest.stop`
- `pentest.patch_subtasks`, `pentest.submit`, `pentest.export`
- `chat.pentest_scan`, `chat.pentest_status`, `chat.pentest_stop`

Web testing > Tests also has a native assessment card. Starting from that panel creates a native run; Chat delivery applies when a run is linked to a conversation. The older Haddix/commerce plan preview and **Run with selected BugHunter AI** entry remain available.

## Evidence and completion

Coverage follows the actual run plan. A model finishing with unfinished phases produces an `incomplete` report. Waiting for request approval, paused work, cancellation, limits and errors retain their own states. Reports include run-attributed findings and execution evidence, excluding unrelated findings from earlier project work. Continuations produce a separate report snapshot per attempt.

Findings retain their existing draft/review status. Reproduced behavior and unverified impact must be distinguished. No recorded findings does not establish that a site has no vulnerabilities.

Native API calls use the selected connection's spending settings. Hinoki's daily/provider-limit mode can run without invented prices. A finite daily budget requires verified rates and uses pre-call reservations. Existing local-only restrictions and credentials remain in force.

## TBHM and commerce coverage

The authored checklist adapts [Jason Haddix's Bug Hunter's Methodology](https://github.com/jhaddix/tbhm). It is not a verbatim reproduction. When the two TBHM Live decks and matching talks are imported into the Library, `tbhm_methodology` retrieves cited sections. Missing material falls back to the authored outline and is identified as such. Both agents can record per-project coverage with `tbhm_progress`.

The disposable loopback commerce lab compares deliberately vulnerable and fixed controls for client pricing, quantities, coupon eligibility/stacking/replay, delivery fees, add-on pricing, shipping, currency, client totals and checkout-state claims. Tests are quote-only: they do not create orders, process payments or fulfill purchases. Findings stay lab-marked drafts linked to actual action/traffic receipts.

## Optional external PentAGI

Deploy and configure PentAGI separately using its [upstream documentation](https://github.com/vxcontrol/pentagi). Configure the BugHunter backend with:

```sh
export PENTAGI_API_URL="https://127.0.0.1:8443"
export PENTAGI_API_TOKEN="your-private-api-token"
export PENTAGI_MODEL_PROVIDER="your-pentagi-provider"
# Optional trusted CA for the service certificate:
export PENTAGI_CA_BUNDLE="/path/to/ca.pem"
```

Use the external scan launcher or explicitly request `Scan https://your-site.example/shop with external PentAGI`. Its saved flow card provides status and stop controls. The external history panel reads that instance's flows. Ordinary `/pentagi` commands use the native engine.

External PentAGI requires its own provider configuration; saved BugHunter keys and CLI subscriptions are not exported to it. It sends target traffic from its own environment, outside BugHunter's request gateway. Local targets must be reachable from that environment. TLS verification stays enabled; HTTP service origins are accepted only for loopback development.

## Verification

From the repository root:

```sh
cd backend
.venv/bin/python -m pytest tests/test_chat_automation.py tests/test_pentest_engine.py tests/test_native_pentest_integration.py tests/test_pentagi_chat.py tests/test_pentagi_bridge.py -q
cd ..
npm run test:ui -- tests/ui/pentagi-chat.spec.ts tests/ui/chat-controls.spec.ts
npm run build
```

The native integration test starts with a plain-language request. The loopback Hinoki-compatible coordinator discovers a review model, consults it, and selects a native assessment. The real agent loop and gateway compare an arbitrary-origin CORS response with a control, save an evidence-linked draft finding and deliver a downloadable report with the model consultation receipt. This verifies execution and integration with deterministic inference; it does not test a live Hinoki account's reasoning or general website vulnerability coverage. External connector tests use a loopback HTTP contract fixture rather than a live upstream scan.
