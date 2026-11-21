#!/usr/bin/env python3
"""Install and manage the pinned, separate ARTEX service. Requires Docker Compose."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "integrations" / "artex"
SOURCE = json.loads((INTEGRATION / "source.json").read_text())
RUNTIME = INTEGRATION / "runtime"
CHECKOUT = RUNTIME / "source"


def run(args, *, cwd=ROOT, capture=False):
    return subprocess.run(args, cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def install():
    if not shutil.which("git"):
        raise SystemExit("Install Git before setting up ARTEX.")
    RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not CHECKOUT.exists():
        run(["git", "clone", "--no-checkout", SOURCE["repository"], str(CHECKOUT)])
    if run(["git", "remote", "get-url", "origin"], cwd=CHECKOUT, capture=True).strip() != SOURCE["repository"]:
        raise SystemExit("ARTEX checkout origin differs from the pinned repository.")
    # A --no-checkout repository has an empty working tree until checkout.
    if (CHECKOUT / "go.mod").exists() and run(["git", "status", "--porcelain"], cwd=CHECKOUT, capture=True).strip():
        raise SystemExit("ARTEX source has local changes. Preserve them before running setup.")
    run(["git", "checkout", "--detach", SOURCE["commit"]], cwd=CHECKOUT)
    if run(["git", "rev-parse", "HEAD"], cwd=CHECKOUT, capture=True).strip() != SOURCE["commit"]:
        raise SystemExit("ARTEX commit verification failed.")
    env_file = CHECKOUT / ".env"
    if not env_file.exists():
        values = {
            "POSTGRES_PASSWORD": secrets.token_hex(32), "ARTEX_BIND_ADDR": "127.0.0.1",
            "ARTEX_VERSION": SOURCE["commit"][:12], "ARTEX_NOISE_PROFILE": "balanced",
            "ARTEX_TASK_BUDGET_TOKENS": "500000", "ARTEX_TASK_BUDGET_TURNS": "100",
            "ARTEX_INTENT_BUDGET_TOKENS": "100000", "ARTEX_INTENT_BUDGET_TURNS": "25",
        }
        with open(env_file, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as handle:
            handle.write("".join(key + "=" + value + "\n" for key, value in values.items()))
    print("Pinned ARTEX source is ready at " + str(CHECKOUT))
    print("Run npm run artex:up, then open http://127.0.0.1:8787/setup.")
    print("Read the one-time setup token with npm run artex:logs. Configure ARTEX model profiles in its console.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["setup", "up", "down", "status", "logs", "check"])
    args = parser.parse_args()
    if args.command == "setup":
        install()
        return
    if not CHECKOUT.joinpath("docker-compose.yml").exists():
        raise SystemExit("Run npm run artex:setup first.")
    if not shutil.which("docker"):
        raise SystemExit("Install Docker Desktop or a Docker engine with Compose v2.")
    if args.command == "check":
        run(["docker", "compose", "-f", "docker-compose.yml", "-f", str(INTEGRATION / 'limits.yml'), "config", "--quiet"], cwd=CHECKOUT)
        print("ARTEX Compose configuration is valid.")
        return
    try:
        run(["docker", "info", "--format", "{{.ServerVersion}}"], capture=True)
    except subprocess.CalledProcessError:
        raise SystemExit("Docker engine is unavailable. Start Docker Desktop, then retry.") from None
    commands = {"up": ["up", "-d", "--build"], "down": ["down"],
                "status": ["ps"], "logs": ["logs", "--tail", "100", "artex"]}
    # Fixed project name; `down` preserves volumes. No implicit upgrades or resets.
    run(["docker", "compose", "--project-name", "bughunter-artex", "-f", "docker-compose.yml",
         "-f", str(INTEGRATION / 'limits.yml'), *commands[args.command]], cwd=CHECKOUT)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit("ARTEX command failed (exit " + str(exc.returncode) + ").") from None
