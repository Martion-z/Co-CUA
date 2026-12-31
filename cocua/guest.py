"""Minimal channel to the official OSWorld guest controller.

Only what the trusted pre-agent boundary needs: run one script in the
guest and read its exit code / stdout. The Co-CUA service uses its own
richer channel; this class exists so third_party/actor_boundary.py can
run its scan/quarantine scripts without any agent-side dependency.

Endpoint contract (official OSWorld controller):
    POST {controller_url}/execute
    {"command": <str>, "shell": true, "timeout": <int seconds>}
    -> {"output": <str>, "error": <str>, "returncode": <int>, "status": ...}
"""

from __future__ import annotations

import base64
import shlex
from dataclasses import dataclass
from types import SimpleNamespace

import requests


@dataclass
class ScriptTrace:
    stdout: str
    exit_code: int | None
    infra_fail: bool = False


class GuestChannel:
    def __init__(self, controller_url: str, client_password: str = "") -> None:
        self.controller_url = controller_url.rstrip("/")
        # actor_boundary reads vm.env.client_password for its sudo step.
        self.env = SimpleNamespace(client_password=client_password)

    def run_script(
        self, lang: str, code: str, timeout: int = 600, cap: int = 0
    ) -> ScriptTrace:
        if lang == "python":
            payload = base64.b64encode(code.encode("utf-8")).decode("ascii")
            command = (
                f"printf %s {shlex.quote(payload)} | base64 -d | python3 -"
            )
        elif lang == "bash":
            payload = base64.b64encode(code.encode("utf-8")).decode("ascii")
            command = (
                f"printf %s {shlex.quote(payload)} | base64 -d | bash"
            )
        else:
            raise ValueError(f"unsupported script language: {lang}")
        try:
            response = requests.post(
                f"{self.controller_url}/execute",
                json={"command": command, "shell": True, "timeout": int(timeout)},
                timeout=timeout + 30,
            )
        except requests.RequestException:
            return ScriptTrace(stdout="", exit_code=None, infra_fail=True)
        if response.status_code >= 400:
            return ScriptTrace(
                stdout=response.text[:2000], exit_code=None, infra_fail=True
            )
        body = response.json()
        if body.get("status") == "error":
            return ScriptTrace(
                stdout=str(body.get("message") or body.get("error") or ""),
                exit_code=None,
                infra_fail=True,
            )
        stdout = str(body.get("output") or "")
        stderr = str(body.get("error") or "")
        if stderr:
            stdout = (stdout + "\n[stderr] " + stderr).strip()
        return ScriptTrace(stdout=stdout, exit_code=body.get("returncode"))