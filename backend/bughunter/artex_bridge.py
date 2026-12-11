"""ARTEX service integration, pinned to the contract in integrations/artex/source.json.

The service executes independently. Imported records retain their provenance and
never acquire BugHunter's local execution/confirmation status.
"""
# Wire-format validation deliberately raises ValueError for the RPC boundary.
# ruff: noqa: TRY004
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import threading
from urllib.parse import urlsplit

import httpx
import keyring

from .hinoki import BASE_URL as HINOKI_BASE_URL
from .policy import canonical_url, validate_scope
from .security import redact, redact_text
from .store import new_id, now

UPSTREAM_COMMIT = "3cb06383fd99ffe7686abe1d375de11da7cfad54"
ACTIVE = {"created", "running", "queued"}
MAX_RESPONSE = 12 * 1024 * 1024
API_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def _endpoint(raw: str) -> str:
    try:
        url = urlsplit(raw)
        local = url.hostname in {'localhost', '127.0.0.1', '::1'}
        if (not url.hostname or url.username or url.password or url.path not in ('', '/')
                or url.query or url.fragment or (url.scheme != 'https' and not (local and url.scheme == 'http'))):
            raise ValueError()
        _ = url.port
        return raw.rstrip('/')
    except ValueError as exc:
        raise ValueError('ARTEX URL must be an HTTPS origin, or HTTP on loopback.') from exc


def identifier(value) -> str:
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]{0,18}", str(value)):
        raise ValueError("ARTEX requires a positive numeric identifier.")
    return str(value)


def rows(value, key: str) -> list[dict]:
    values = value.get(key) if isinstance(value, dict) else value
    if values is None and isinstance(value, dict) and key in value:
        return []
    if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
        raise ValueError("Unexpected ARTEX " + key + " response; check the service version.")
    return values


class ArtexBridge:
    def __init__(self, app):
        self.app, self.store = app, app.store
        self._lock = threading.RLock()

    def config(self) -> dict:
        saved = self.store.setting("artex_connection", {})
        raw = os.environ.get("ARTEX_API_URL") or saved.get("origin") or "http://127.0.0.1:8787"
        try:
            origin = _endpoint(raw.strip())
        except ValueError as exc:
            raise ValueError("ARTEX URL must be an HTTPS origin, or HTTP on loopback.") from exc
        return {"origin": origin, "ca_bundle": os.environ.get("ARTEX_CA_BUNDLE") or saved.get("ca_bundle", "")}

    def _account(self, origin: str) -> str:
        return "artex:" + hashlib.sha256((str(self.store.root) + "|" + origin).encode()).hexdigest()

    def _token(self, origin: str) -> str:
        env_origin = os.environ.get("ARTEX_API_URL", "").strip()
        if env_origin and _endpoint(env_origin) == origin:
            token = os.environ.get("ARTEX_API_TOKEN", "").strip()
            if token:
                return token
        try:
            return keyring.get_password("BugHunterClaudex", self._account(origin)) or ""
        except Exception:  # noqa: BLE001 - credential backends can fail independently of the app.
            return ""

    def status(self) -> dict:
        config = self.config()
        settings = self.store.setting('settings', {})
        inference = ({'provider': 'hinoki', 'model': settings.get('model', ''), 'source': 'selected_ai'}
                     if settings.get('provider') == 'hinoki' else
                     {'provider': 'artex', 'source': 'engine_profiles'})
        return {**config, "configured": bool(self._token(config["origin"])),
                "upstream_commit": UPSTREAM_COMMIT, "execution_engine": "artex",
                "worker_inference": inference,
                "detail": "New tasks bind the selected Hinoki connection unless explicit ARTEX profiles are selected; otherwise ARTEX uses its configured profiles."}

    def _request(self, method: str, path: str, *, params=None, data=None,
                 config=None, token=None, public=False, markdown=False):
        config = config or self.config()
        token = self._token(config["origin"]) if token is None else token
        if not public and not token:
            raise ValueError("Connect ARTEX with its password or session token first.")
        headers = {"Accept": "text/markdown" if markdown else "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            with (
                httpx.Client(timeout=httpx.Timeout(20, connect=5), trust_env=False,
                             verify=ssl.create_default_context(cafile=config['ca_bundle']) if config['ca_bundle'] else True,
                             follow_redirects=False) as client,
                client.stream(method, config["origin"] + path, params=params, json=data, headers=headers) as response,
            ):
                if response.status_code in {401, 403}:
                    raise ValueError("ARTEX session expired or access was refused. Reconnect in ARTEX settings.")
                if response.status_code >= 300:
                    raise ValueError(f"ARTEX returned HTTP {response.status_code} for {path}. Check the service logs.")
                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_RESPONSE:
                        raise ValueError("ARTEX response exceeded 12 MiB. Narrow the requested page.")
                if markdown:
                    return redact_text(content.decode("utf-8"))
                return json.loads(content)
        except (httpx.HTTPError, OSError) as exc:
            raise ValueError("ARTEX request failed. Check the service, TLS certificate and connection settings.") from exc
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("ARTEX returned an invalid response; check the configured service URL.") from exc

    def connect(self, origin: str, password: str = "", token: str = "", ca_bundle: str = "") -> dict:
        self.store.require_desktop_owner()
        config = {"origin": _endpoint(origin.strip()), "ca_bundle": ca_bundle.strip()}
        if os.environ.get("ARTEX_API_URL") and config != self.config():
            raise ValueError("ARTEX connection is controlled by environment variables. Update those first.")
        if password and token:
            raise ValueError("Enter either a password or a session token.")
        if password:
            result = self._request("POST", "/api/auth/login", config=config, token="", public=True,
                                   data={"username": "ARTEX", "password": password})
            token = result.get("token", "") if isinstance(result, dict) else ""
        token = token.strip() or self._token(config["origin"])
        if not token or len(token) > 16384 or any(c.isspace() for c in token):
            raise ValueError("Enter a valid ARTEX session token or password.")
        self._request("GET", "/api/tasks", config=config, token=token)
        try:
            keyring.set_password("BugHunterClaudex", self._account(config["origin"]), token)
        except Exception as exc:
            raise ValueError("Could not store the ARTEX session in the OS credential store. Use ARTEX_API_URL and ARTEX_API_TOKEN instead.") from exc
        self.store.set_setting("artex_connection", config)
        self.store.event("artex.connected", {"origin": config["origin"]})
        return self.status()

    def disconnect(self) -> dict:
        self.store.require_desktop_owner()
        config = self.config()
        if os.environ.get("ARTEX_API_TOKEN"):
            raise ValueError("Remove ARTEX_API_TOKEN from the backend environment to disconnect.")
        if self._token(config["origin"]):
            try:
                keyring.delete_password("BugHunterClaudex", self._account(config["origin"]))
            except Exception as exc:
                raise ValueError("Could not remove the ARTEX session from the credential store.") from exc
        return self.status()

    def probe(self) -> dict:
        auth = self._request("GET", "/api/auth/status", public=True)
        ready = self._request("GET", "/api/ready", public=True)
        if not isinstance(auth, dict) or not isinstance(ready, dict):
            raise ValueError("Unexpected ARTEX health response.")
        return {**self.status(), "auth": redact(auth), "ready": redact(ready)}

    def profiles(self) -> list[dict]:
        return [{"id": item.get("id"), "name": item.get("name"), "provider": item.get("format"),
                 "model": item.get("model"), "active": bool(item.get("is_default"))}
                for item in rows(self._request("GET", "/api/llm/profiles"), "profiles")]

    def _hinoki_profile(self, settings: dict, config: dict) -> dict:
        """Bind a versioned, task-only profile; credentials never enter local records."""
        if settings.get('local_only'):
            raise ValueError('Local-only inference blocks Hinoki assessment workers.')
        model = settings.get('model')
        if not isinstance(model, str) or not model.strip() or any(ord(char) < 32 for char in model):
            raise ValueError('Select an exact Hinoki model ID in AI connections before scanning.')
        model = model.strip()
        base = str(settings.get('api_base_url') or HINOKI_BASE_URL).strip().rstrip('/')
        try:
            url = urlsplit(base)
            if (not url.hostname or url.username or url.password or url.query or url.fragment
                    or (url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1'}))):
                raise ValueError()
            _ = url.port
        except ValueError as exc:
            raise ValueError('Hinoki requires an HTTPS API base URL without credentials or query parameters; HTTP is allowed on loopback.') from exc
        try:
            key = (keyring.get_password('BugHunterClaudex', 'hinoki') or '').strip()
        except Exception as exc:
            raise ValueError('Could not read the Hinoki key from the OS credential store.') from exc
        if not key or len(key) > 16384 or any(char.isspace() for char in key):
            raise ValueError('Save a valid Hinoki API key in AI connections before scanning.')
        # Include the credential in the digest so rotation cannot edit a running task's profile.
        digest = hashlib.sha256(json.dumps([str(self.store.root), base, model, key]).encode()).hexdigest()[:24]
        name = 'BugHunter Hinoki ' + digest
        expected = {'name': name, 'format': 'openai', 'base_url': base, 'model': model,
                    'pool_exclude': True, 'streaming': False}
        # Read-back metadata is part of the pinned DTO. Never reuse a profile
        # repurposed as a global default or redirected through a different proxy.
        metadata = {**expected, 'is_default': False, 'proxy_set': False,
                    'api_key_hint': '…' + key[-4:] if len(key) >= 4 else ''}
        matches = [item for item in rows(self._request('GET', '/api/llm/profiles', config=config), 'profiles')
                   if item.get('name') == name]
        if len(matches) > 1 or (matches and any(matches[0].get(k, '' if k == 'api_key_hint' else None) != v
                                              for k, v in metadata.items())):
            raise ValueError('The managed Hinoki profile was changed or duplicated in ARTEX. Review its model profiles before scanning.')
        if matches:
            profile_id = identifier(matches[0].get('id'))
        else:
            saved = self._request('POST', '/api/llm/profiles', config=config,
                                  data={**expected, 'api_key': key, 'is_default': False})
            profile_id = identifier(saved.get('id') if isinstance(saved, dict) else None)
        # ARTEX resolves agent-specific models before task profiles. Check the
        # actual precedence rather than reporting a task binding as worker use.
        agents = {item.get('key'): item for item in
                  rows(self._request('GET', '/api/agents', config=config), 'agents')}
        roles = ('goals', 'planner', 'worker', 'mainagent')
        if any(role not in agents or 'llm_profile_id' not in agents[role] for role in roles):
            raise ValueError('ARTEX did not return the expected agent model bindings; check the pinned service version.')
        overrides = [role for role in roles if agents[role]['llm_profile_id'] is not None
                     and identifier(agents[role]['llm_profile_id']) != profile_id]
        if overrides:
            raise ValueError('ARTEX agent model overrides would bypass Hinoki for: ' + ', '.join(overrides) +
                             '. Set those agents to follow task profiles in ARTEX settings, or select explicit ARTEX profiles.')
        return {'provider': 'hinoki', 'model': model, 'profile_id': profile_id}

    def tasks(self, project_id=None) -> list[dict]:
        origin = self.config()["origin"]
        links = {item["task_id"]: item for item in self.store.list("artex_task") if item["origin"] == origin}
        result = []
        for item in rows(self._request("GET", "/api/tasks"), "tasks"):
            task_id = identifier(item.get("id"))
            link = links.get(task_id)
            if project_id and (not link or link["project_id"] != project_id):
                continue
            result.append({**redact(item), "link_id": link["id"] if link else None,
                           "project_id": link["project_id"] if link else None})
        return result

    def _project(self, project_id: str) -> dict:
        project = self.store.get("project", project_id)
        if not project or not project.get("scope") or not project.get("authorization"):
            raise ValueError("Choose a project with recorded scope and permission before using ARTEX.")
        return project

    def _link(self, link_id: str, project_id=None) -> dict:
        link = self.store.get("artex_task", link_id)
        if not link or (project_id is not None and link["project_id"] != project_id):
            raise ValueError("Unknown ARTEX task for this project.")
        if link["origin"] != self.config()["origin"]:
            raise ValueError("ARTEX instance changed. Restore the original URL to manage this task.")
        self._project(link["project_id"])
        return link

    def launch(self, project_id: str, goal: str, request_id: str, profile_ids=None,
               rotate=False, timeout_seconds=1800, target_url=None) -> dict:
        self.store.require_desktop_owner()
        with self._lock:
            if self.store.setting("emergency_stop", False):
                raise ValueError("Tasks are stopped. Resume tasks before launching ARTEX.")
            generation = self.store.setting("stop_generation", 0)
            project = self._project(project_id)
            if not isinstance(goal, str) or not goal.strip() or len(goal) > 12000:
                raise ValueError("Enter an ARTEX goal of up to 12,000 characters.")
            if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", request_id):
                raise ValueError("A unique request_id is required to launch ARTEX.")
            ids = [int(identifier(value)) for value in (profile_ids or [])]
            if len(ids) > 8 or len(ids) != len(set(ids)):
                raise ValueError("Select up to eight distinct ARTEX model profiles.")
            if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or not 60 <= timeout_seconds <= 86400:
                raise ValueError("ARTEX task timeout must be 60–86400 seconds.")
            targets = [canonical_url(url) for url in project["scope"]]
            if target_url:
                target_url = canonical_url(target_url)
                validate_scope(project, target_url, resolve=False)
                targets = [target_url]
            config = self.config()
            if not self._token(config["origin"]):
                raise ValueError("Connect ARTEX before launching a task.")
            fingerprint = hashlib.sha256(json.dumps([project_id, goal, ids, rotate, timeout_seconds, targets,
                                                      config["origin"], project.get("exclusions", [])]).encode()).hexdigest()
            receipt_id = "artex_request_" + request_id
            prior = self.store.get("artex_request", receipt_id)
            if prior:
                if prior["fingerprint"] != fingerprint:
                    raise ValueError("This ARTEX request_id belongs to another request.")
                if prior.get("link_id"):
                    return self._link(prior["link_id"], project_id)
                raise ValueError("ARTEX submission is unconfirmed. Inspect task history and link the task before submitting again.")
            inference = None
            settings = self.store.setting('settings', {})
            if not ids and settings.get('provider') == 'hinoki':
                inference = self._hinoki_profile(settings, config)
                ids = [int(inference['profile_id'])]
            if self.store.setting('emergency_stop', False) or self.store.setting('stop_generation', 0) != generation:
                raise ValueError('Tasks were stopped while preparing ARTEX. No assessment was submitted.')
            exclusions = project.get("exclusions") or []
            description = ("BugHunter project: " + project.get("name", project_id) +
                           "\nExact URL scope:\n" + "\n".join(targets) +
                           "\nExclusions:\n" + "\n".join(exclusions) +
                           "\nStay within these URL prefixes. Preserve evidence and report coverage gaps.")
            payload = {"name": project.get("name", "BugHunter task"), "description": description,
                       "goal": (goal.strip() + '\n\nExact assessment targets:\n' + '\n'.join(targets) +
                                '\nSuccess means a reproducible, evidence-backed result for these targets, with coverage gaps and uncertainty recorded.'),
                       "timeout_seconds": timeout_seconds,
                       "llm_profile_ids": ids, "llm_rotate": bool(rotate), "target_gate": True,
                       "seed_first_intent": False, "coverage_enabled": True,
                       "intercept_rules": [{"enabled": True, "action": "block", "kind": "fuzzy_url",
                                            "pattern": value, "note": "BugHunter project exclusion"} for value in exclusions]}
            receipt = self.store.put("artex_request", {"id": receipt_id, "project_id": project_id,
                                     "fingerprint": fingerprint, "origin": config["origin"], "status": "submitting"})
            try:
                task = self._request("POST", "/api/tasks", data=payload, config=config)
                task_id = identifier(task.get("id") if isinstance(task, dict) else None)
            except ValueError:
                self.store.put("artex_request", {**receipt, "status": "unconfirmed"}, id=receipt_id)
                raise ValueError("ARTEX submission is unconfirmed. Inspect ARTEX task history before retrying.") from None
            link = self.store.put("artex_task", {"id": new_id("artex_task"), "project_id": project_id,
                                  "origin": config["origin"], "task_id": task_id, "targets": targets,
                                  "goal": goal.strip(), "status": task.get("status", "created"), "managed": True,
                                  "profile_ids": ids, "inference": inference})
            self.store.put("artex_request", {**receipt, "status": "accepted", "link_id": link["id"]}, id=receipt_id)
            self.store.event("artex.task_launched", {"project_id": project_id, "task_id": task_id})
            if self.store.setting("emergency_stop", False) or self.store.setting("stop_generation", 0) != generation:
                try:
                    return self.control(link["id"], "pause")
                except ValueError as exc:
                    return self.store.put("artex_task", {**link, "last_error": str(exc)}, id=link["id"])
            return link

    def attach(self, project_id: str, task_id) -> dict:
        self.store.require_desktop_owner()
        self._project(project_id)
        task_id = identifier(task_id)
        with self._lock:
            origin = self.config()["origin"]
            for link in self.store.list("artex_task"):
                if link["origin"] == origin and link["task_id"] == task_id:
                    if link["project_id"] != project_id:
                        raise ValueError("This ARTEX task is already linked to another project.")
                    return link
            task = self._request("GET", "/api/tasks/" + task_id)
            if not isinstance(task, dict) or str(task.get("id")) != task_id:
                raise ValueError("Unexpected ARTEX task response.")
            return self.store.put("artex_task", {"project_id": project_id, "task_id": task_id,
                                  "origin": origin, "status": task.get("status"), "managed": True, "targets": []})

    def task(self, link_id: str, project_id=None) -> dict:
        link = self._link(link_id, project_id)
        task = self._request("GET", "/api/tasks/" + link["task_id"])
        if not isinstance(task, dict) or str(task.get("id")) != link["task_id"]:
            raise ValueError("Unexpected ARTEX task response.")
        link = self.store.put("artex_task", {**link, "status": task.get("status")}, id=link_id)
        return {"link": link, "task": redact(task)}

    def control(self, link_id: str, action: str) -> dict:
        self.store.require_desktop_owner()
        link = self._link(link_id)
        if action not in {"pause", "resume"}:
            raise ValueError("ARTEX task action must be pause or resume.")
        if action == "resume" and self.store.setting("emergency_stop", False):
            raise ValueError("Tasks are stopped. Resume tasks first.")
        generation = self.store.setting("stop_generation", 0)
        result = self._request("POST", "/api/tasks/" + link["task_id"] + "/control", data={"action": action})
        if not isinstance(result, dict):
            raise ValueError("Unexpected ARTEX control response.")
        status = result.get("status") or ("paused" if action == "pause" else "running")
        link = self.store.put("artex_task", {**link, "status": status, "last_error": None}, id=link_id)
        if action == "resume" and (self.store.setting("emergency_stop", False) or generation != self.store.setting("stop_generation", 0)):
            return self.control(link_id, "pause")
        return link

    def resource(self, link_id: str, resource: str, page=0) -> dict | list:
        link = self._link(link_id)
        if isinstance(page, bool) or not isinstance(page, int) or not 0 <= page <= 10000:
            raise ValueError("Invalid ARTEX page.")
        task_id = link["task_id"]
        endpoints = {"findings": ("/api/exploration/findings", {"task": task_id}),
                     "activity": ("/api/exploration/activity", {"task": task_id, "limit": 300}),
                     "graph": ("/api/exploration/graph", {"task": task_id}),
                     "coverage": (f"/api/tasks/{task_id}/coverage", {}),
                     "assets": (f"/api/tasks/{task_id}/coverage-graph", {}),
                     "scope": (f"/api/tasks/{task_id}/scope", {}),
                     "approvals": (f"/api/intercept/task/{task_id}", {"page": page + 1, "size": 50}),
                     "outcome": (f"/api/tasks/{task_id}/outcome", {})}
        if resource not in endpoints:
            raise ValueError("Unknown ARTEX resource.")
        path, params = endpoints[resource]
        result = self._request("GET", path, params=params)
        if not isinstance(result, (dict, list)):
            raise ValueError("Unexpected ARTEX resource response.")
        return redact(result)

    def pending(self, link_id: str) -> list[dict]:
        link = self._link(link_id)
        return redact([item for item in rows(self._request("GET", "/api/intercept/pending"), "pending")
                       if str(item.get("task_id")) == link["task_id"]])

    def decide(self, link_id: str, approval_id, decision: str) -> dict:
        self.store.require_desktop_owner()
        self._link(link_id)
        approval_id = identifier(approval_id)
        if decision not in {"allowed", "denied"}:
            raise ValueError("Choose allowed or denied.")
        if decision == "allowed" and self.store.setting("emergency_stop", False):
            raise ValueError("Tasks are stopped. Resume tasks before allowing ARTEX actions.")
        if not any(str(item.get("id")) == approval_id for item in self.pending(link_id)):
            raise ValueError("This ARTEX approval is no longer pending for this task.")
        return self._request("POST", f"/api/intercept/pending/{approval_id}/decide", data={"decision": decision})

    def finding(self, link_id: str, finding_id) -> dict:
        link = self._link(link_id)
        result = self._request("GET", "/api/exploration/findings/" + identifier(finding_id),
                               params={"context_task": link["task_id"]})
        if not isinstance(result, dict):
            raise ValueError("Unexpected ARTEX finding response.")
        return redact(result)

    def traffic(self, link_id: str, host: str, page=0) -> dict:
        link = self._link(link_id)
        project = self._project(link['project_id'])
        hosts = {urlsplit(url).netloc for url in project['scope']}
        if host not in hosts:
            raise ValueError('Choose a host from the linked project scope.')
        if isinstance(page, bool) or not isinstance(page, int) or not 0 <= page <= 10000:
            raise ValueError('Invalid ARTEX traffic page.')
        result = self._request('GET', '/api/traffic', params={'host': host, 'page': page, 'size': 50})
        rows(result, 'exchanges')
        return redact(result)

    def exchange(self, link_id: str, exchange_id: str) -> dict:
        link = self._link(link_id)
        if not isinstance(exchange_id, str) or not exchange_id or len(exchange_id) > 240:
            raise ValueError('Invalid ARTEX exchange identifier.')
        result = self._request('GET', '/api/traffic/exchange', params={'id': exchange_id})
        if not isinstance(result, dict) or not isinstance(result.get('req'), str):
            raise ValueError('Unexpected ARTEX exchange response.')
        # ARTEX returns raw HTTP text, not structured Request/Response objects.
        lines = result['req'].splitlines()
        request_line = lines[0].split() if lines else []
        if len(request_line) != 3:
            raise ValueError('ARTEX exchange has an invalid HTTP request line.')
        url = request_line[1]
        project = self._project(link['project_id'])
        if url.startswith('/') and not url.startswith('//'):
            host = next((line.split(':', 1)[1].strip() for line in lines[1:] if line.lower().startswith('host:')), '')
            origin = next((urlsplit(scope) for scope in project['scope'] if urlsplit(scope).netloc.lower() == host.lower()), None)
            if origin is None:
                raise ValueError('ARTEX exchange host is outside the project scope.')
            url = origin.scheme + '://' + origin.netloc + url
        validate_scope(project, url, resolve=False)
        return redact(result)

    def import_finding(self, link_id: str, finding_id) -> dict:
        self.store.require_desktop_owner()
        link = self._link(link_id)
        finding = self.finding(link_id, finding_id)
        ref = "artex_" + hashlib.sha256((link["origin"] + ":" + identifier(finding_id) + ":" + link["project_id"]).encode()).hexdigest()[:32]
        with self._lock:
            existing = self.store.get("finding", ref)
            if existing:
                return existing
            observation = self.store.put("observation", {"id": ref + "_evidence", "project_id": link["project_id"],
                "kind": "external_artex", "provenance": "imported", "trusted": False,
                "origin": link["origin"], "task_id": link["task_id"], "finding_id": str(finding_id),
                "captured_at": now(), "record": finding})
            return self.store.put("finding", {"id": ref, "project_id": link["project_id"],
                "title": finding.get("name") or finding.get("vulnclass") or "ARTEX finding",
                "severity": finding.get("severity", "info"), "status": "hypothesis",
                "summary": finding.get("summary", ""), "confirmation": "Imported from ARTEX; local review pending.",
                "controls": finding.get("counterevidence", ""), "evidence_ids": [observation["id"]], "citations": [],
                "external_source": {"engine": "artex", "origin": link["origin"], "task_id": link["task_id"],
                                    "finding_id": str(finding_id), "verification_status": finding.get("verification_status")}})

    def export(self, link_id: str) -> dict:
        link = self._link(link_id)
        content = self._request("GET", "/api/report", params={"task": link["task_id"]}, markdown=True)
        return {"filename": "artex-task-" + link["task_id"] + ".md", "content": content}

    def api(self, method: str, path: str, params=None, body=None):
        """Direct passthrough to the full ARTEX REST API so the agent can drive every
        part of the engine (agents, profiles, skills, tools, MCP, settings, templates,
        archives, intercept, traffic hooks, retests, companies, triggers, notify, reads).
        Two carve-outs are kept: aiming the engine at a target stays on the scoped launcher
        so it inherits project scope and exclusions, and ARTEX credential routes are not
        driven by the model. The request still flows through _request (auth, TLS, 12 MiB
        cap, redaction)."""
        if not isinstance(method, str) or method.upper() not in API_METHODS:
            raise ValueError("ARTEX method must be GET, POST, PUT, PATCH or DELETE.")
        method = method.upper()
        if not isinstance(path, str) or not path.startswith("/api/") or len(path) > 1024:
            raise ValueError("ARTEX path must be an /api/... route of the connected engine.")
        if (any(ch.isspace() for ch in path) or ".." in path or "://" in path
                or "?" in path or "#" in path or any(ord(ch) < 32 for ch in path)):
            raise ValueError("ARTEX path must be a clean /api/ route without a query string, fragment or traversal.")
        if params is not None and not isinstance(params, dict):
            raise ValueError("ARTEX params must be an object of query values.")
        if body is not None and not isinstance(body, dict):
            raise ValueError("ARTEX body must be a JSON object.")
        if method == "POST" and path.rstrip("/") == "/api/tasks":
            raise ValueError("Create ARTEX tasks through the scoped scan so they inherit this project's scope and exclusions.")
        if path.startswith("/api/auth/") and method != "GET":
            raise ValueError("ARTEX credentials are managed in the connection panel, not through the engine API tool.")
        if method != "GET":
            self.store.require_desktop_owner()
        result = self._request(method, path, params=params, data=body)
        return redact(result) if isinstance(result, (dict, list)) else result

    def pause_all(self, project_id=None) -> list[dict]:
        errors = []
        for link in self.store.list("artex_task"):
            if (project_id is None or link["project_id"] == project_id) and link.get("managed"):
                try:
                    # Console-side resume/goal changes can invalidate cached states.
                    current = self.task(link['id'])['link']
                    if current.get('status') not in {'done', 'failed', 'paused'}:
                        self.control(link["id"], "pause")
                except Exception as exc:  # noqa: BLE001 - continue cancellation for every owned task.
                    errors.append({"task": "ARTEX task " + link["task_id"], "error": str(exc)[:220]})
        return errors

    def dispatch(self, method: str, p: dict):
        commands = {"artex.status": self.status, "artex.connect": self.connect,
                    "artex.disconnect": self.disconnect, "artex.probe": self.probe,
                    "artex.profiles": self.profiles, "artex.tasks": self.tasks,
                    "artex.launch": self.launch, "artex.attach": self.attach, "artex.task": self.task,
                    "artex.control": self.control, "artex.resource": self.resource,
                    "artex.pending": self.pending, "artex.decide": self.decide,
                    "artex.finding": self.finding, "artex.import_finding": self.import_finding,
                    "artex.export": self.export, "artex.traffic": self.traffic, "artex.exchange": self.exchange,
                    "artex.api": self.api}
        if method not in commands:
            raise ValueError("Unknown ARTEX operation.")
        return commands[method](**p)
