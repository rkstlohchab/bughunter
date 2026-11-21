# Website crawling and endpoint scanning

Open **Web testing > Start**, select your project, and enable **Discover routes and endpoints**. The scanner uses real GET requests through the built-in policy gateway. It starts and verifies that gateway when needed. Burp and an AI provider are optional for this native scan.

In Chat, send `/scan https://your-site.example/` or `Crawl website routes and endpoints at https://your-site.example/`. It starts immediately with 60 URLs, 120 requests and depth 4; no model or setup questions are required. The command records GET rules for the submitted path and its subtree within the project's scope and exclusions. Without a selected project, a scan project is created automatically while the conversation stays in All knowledge. `/pentagi scan <URL>` continues to use the separately configured external PentAGI engine.

## Scope and controls

The project scope and exclusions bound every request. Approve the GET paths that may be visited: `/` covers only the homepage, `/public/*` covers that subtree, and `/*` covers GET paths inside the recorded target scope. Script and API paths need to be included for discovery. Existing project rules are used as recorded.

Configure up to 200 observed URLs, 400 total requests, and crawl depth 0–8 (RPC `max_depth`, default 4). The default request budget is 80. The scan also has a five-minute runtime limit, and project rate/concurrency/request limits apply. CORS comparisons consume the same request budget. Stop controls and Stop all prevent subsequent requests; an already transmitted request cannot be recalled. Scope or GET-rule changes stop the current discovery run.

## Discovery and checks

- HTML links, forms and parameter names, script URLs, inline scripts and literal fetch/axios/XHR calls.
- JavaScript module imports and literal API URLs; dynamic request methods remain unknown.
- Scoped `robots.txt`, `sitemap.xml`, `openapi.json` and `swagger.json` discovery probes, plus sitemap entries and OpenAPI methods/parameters. OpenAPI JSON is supported; YAML is not currently parsed.
- Security headers, cookie transport flags, insecure form targets, directory listings, verbose error syntax and server error responses.
- Optional CORS baseline/control comparisons using an unrelated test Origin, without credentials.

The final Chat response and scan panel show a conclusion, distinct issues with fixes, affected URL counts, coverage limits and untested areas. Repeated warnings are grouped; missing-header warnings from error pages are excluded from this conclusion. Opening an older scan chat regenerates its conclusion from saved evidence without sending website requests. Endpoint inventory and receipts remain expandable. The downloadable Markdown report includes the conclusion followed by endpoints, checks and technical evidence; task JSON preserves the full results.

Forms and write methods are inventoried without submission. Query values, credentials, template substitutions and unknown methods are not guessed. External URLs outside project scope, sensitive routes, disallowed GET paths and unsupported binary assets are listed as skipped. Redirect targets are not followed. A discovered endpoint is a candidate until its own request has an observed receipt.

Findings from these generic checks are saved as hypotheses. CORS reflection alone does not prove access to private data, and missing headers do not establish exploitability. Authentication, account-isolation checks, business rules, checkout flows and state-changing tests require application-specific inputs and controlled test cases. JavaScript execution and authenticated SPA navigation are not part of this static discovery mode; the separate public browser review captures declared page assets.

## Reproducible local checks

```sh
cd backend
uv run pytest -q tests/test_website_scanner.py tests/test_website_audit.py tests/test_gateway_integration.py
cd ..
npx playwright test tests/ui/website-scan.spec.ts tests/ui/public-review.spec.ts tests/ui/chat-controls.spec.ts
npm run build
```

Tests use local fixtures. The gateway integration test runs a real HTTP site and the packaged policy gateway on loopback, discovers a script endpoint, records its request receipts, and observes a deliberately permissive CORS response. No deployed website is contacted by these tests.
