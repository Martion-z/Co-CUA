"""HTTP client for the private Co-CUA agent service.

Protocol (one task = one blocking call):

    POST {service_url}/v1/tasks
    Authorization: Bearer <COCUA_API_KEY>   (optional)
    {
      "task_id":        "task_001",
      "instruction":    "<public task instruction>",
      "controller_url": "http://<guest-ip>:5000",   # OSWorld guest controller
      "client_password": "<guest sudo password>",   # for trusted boundary ops
      "config": {                                  # opaque to the harness
        "max_iters": 500,
        "wall_clock_secs": 10800,
        ... any service-side settings ...
      }
    }

    200 OK
    {
      "status": "done" | "failed" | "timeout" | "safety_ceiling" | ...,
      "result": { ... service-reported counters, free-form ... },
      "transcript": [ ... one JSON object per turn ... ],
      "usage": { ... optional token/cost accounting ... }
    }

The service drives the guest exclusively through the official OSWorld
controller HTTP API (/execute, /run_python, /run_bash_script, /file). The
harness never forwards evaluator output to the service; scoring happens only
after this call returns.
"""

from __future__ import annotations

import os
from typing import Any

import requests


class CoCUAServiceError(RuntimeError):
    """The Co-CUA service failed or returned an invalid response."""


class CoCUAClient:
    def __init__(
        self,
        service_url: str | None = None,
        api_key: str | None = None,
        connect_timeout: float = 30.0,
    ) -> None:
        self.service_url = (
            service_url or os.environ.get("COCUA_SERVICE_URL", "")
        ).rstrip("/")
        if not self.service_url:
            raise CoCUAServiceError(
                "COCUA_SERVICE_URL is not set; point it at the private Co-CUA service"
            )
        self.api_key = api_key or os.environ.get("COCUA_API_KEY", "")
        self.connect_timeout = connect_timeout

    def run_task(
        self,
        task_id: str,
        instruction: str,
        controller_url: str,
        *,
        client_password: str = "",
        config: dict[str, Any] | None = None,
        read_timeout: float = 43200.0,
    ) -> dict[str, Any]:
        """Run one task to completion inside the private service.

        Blocks until the service finishes the whole task loop. ``read_timeout``
        must exceed the service-side wall-clock budget (default 12 h).
        """
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "task_id": task_id,
            "instruction": instruction,
            "controller_url": controller_url,
            "client_password": client_password,
            "config": config or {},
        }
        try:
            response = requests.post(
                f"{self.service_url}/v1/tasks",
                json=payload,
                headers=headers,
                timeout=(self.connect_timeout, read_timeout),
            )
        except requests.RequestException as exc:
            raise CoCUAServiceError(
                f"Co-CUA service unreachable for {task_id}: {exc}"
            ) from exc
        if response.status_code != 200:
            raise CoCUAServiceError(
                f"Co-CUA service HTTP {response.status_code} for {task_id}: "
                f"{response.text[:400]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise CoCUAServiceError(
                f"Co-CUA service returned non-JSON body for {task_id}"
            ) from exc
        if not isinstance(body, dict) or "status" not in body:
            raise CoCUAServiceError(
                f"Co-CUA service response missing 'status' for {task_id}"
            )
        return body