#!/usr/bin/env python3
"""Run one OSWorld v2 task against the private Co-CUA service.

Lifecycle (all environment/scoring code uses the official OSWorld APIs):

  1. load the public task config          (task_loader.load_task_config)
  2. create + reset the desktop env       (desktop_env.DesktopEnv)
  3. quarantine guest-visible evaluator source (third_party/actor_boundary)
  4. hand {instruction, controller_url} to the Co-CUA service and block
     until the agent loop finishes; the service acts only through the
     official guest controller HTTP API
  5. save the returned transcript, then score with env.evaluate()
     AFTER the agent has terminated (sealed evaluation)
  6. write result.txt (+ result.json for dict results) and close the env

Human-in-the-loop tasks: the official user simulator lives in this process.
While the task call is in flight, a small local endpoint serves the
simulator to the service (see cocua/ask_bridge.py).

No prompts, planning, or model logic live in this file.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from cocua.client import CoCUAClient, CoCUAServiceError
from cocua.ask_bridge import AskUserBridge

logging.basicConfig(level=logging.INFO, format="[%(levelname)s %(name)s] %(message)s")
log = logging.getLogger("cocua.task")


def _osworld_root() -> Path:
    root = os.environ.get("OSWORLD_ROOT", "")
    if not root:
        raise SystemExit("OSWORLD_ROOT must point at a pinned OSWorld-V2 checkout")
    return Path(root).resolve()


def _install_osworld_paths(root: Path) -> None:
    for path in (str(root), str(root / "scripts" / "python")):
        if path not in sys.path:
            sys.path.insert(0, path)


def _task_get(task_config: Any, key: str, default: Any = None) -> Any:
    if hasattr(task_config, "get") and callable(getattr(task_config, "get")):
        try:
            value = task_config.get(key, default)
            if value is not None:
                return value
        except Exception:
            pass
    return getattr(task_config, key, default)


def _restore_in_instruction_credentials(task_config: Any, instruction: str) -> str:
    """GitLab-backed tasks mint per-run credentials inside the instruction.

    A BaseTask attribute can shadow the authored line; restore it from the
    same task_config object env.reset() provisions the account with, so the
    agent receives exactly the input the official runner delivers. This is
    task input, never grader signal.
    """
    user_config = _task_get(task_config, "user_config", None)
    if (
        isinstance(user_config, dict)
        and user_config.get("username")
        and user_config.get("password")
        and "password is" not in instruction
    ):
        instruction = (
            f"{instruction} My GitLab account is '{user_config['username']}' "
            f"and the password is '{user_config['password']}'."
        )
    return instruction


def _persist_score(result: Any, out_dir: Path) -> float:
    """Official persistence contract: float -> result.txt; dict adds result.json."""
    if isinstance(result, dict):
        try:
            score = float(result.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        (out_dir / "result.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n",
            encoding="utf-8",
        )
    else:
        score = float(result)
    (out_dir / "result.txt").write_text(f"{score}\n", encoding="utf-8")
    return score


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("task_id", help="e.g. task_001")
    ap.add_argument("--out", required=True, help="output directory for this attempt")
    ap.add_argument("--provider", default=os.environ.get("COCUA_PROVIDER", "aliyun"),
                    help="OSWorld provider name (aliyun, docker, vmware, ...)")
    ap.add_argument("--screen-width", type=int, default=1920)
    ap.add_argument("--screen-height", type=int, default=1080)
    ap.add_argument("--client-password", default=os.environ.get("OSWORLD_CLIENT_PASSWORD", ""))
    ap.add_argument("--cache-dir", default=os.environ.get("COCUA_CACHE_DIR", "cache"))
    ap.add_argument("--headless", action="store_true", default=True)
    ap.add_argument("--max-iters", type=int, default=None,
                    help="service-side iteration budget (passed through)")
    ap.add_argument("--wall-clock-secs", type=float, default=None,
                    help="service-side wall-clock budget (passed through)")
    ap.add_argument("--service-config", default="",
                    help="JSON file of extra service config, merged into the request")
    ap.add_argument("--eval-retries", type=int, default=20,
                    help="evaluate() transport retries; the completed env is preserved")
    ap.add_argument("--eval-retry-delay", type=float, default=30.0)
    ap.add_argument("--skip-quarantine", action="store_true",
                    help="skip the pre-agent evaluator-source quarantine (not recommended)")
    ap.add_argument("--smoke", action="store_true",
                    help="infra check only: env boot + controller roundtrip, no agent")
    args = ap.parse_args(argv)

    root = _osworld_root()
    _install_osworld_paths(root)
    from task_loader import load_task_config, resolve_task_json_path  # noqa: E402
    from desktop_env.desktop_env import DesktopEnv  # noqa: E402

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    config_file = resolve_task_json_path(
        task_id=args.task_id, base_dir=str(root / "evaluation_examples"), eval_version="v2"
    )
    task_config = load_task_config(
        config_file, task_id=args.task_id,
        base_dir=str(root / "evaluation_examples"), eval_version="v2",
    )
    instruction = _restore_in_instruction_credentials(
        task_config, str(_task_get(task_config, "instruction", ""))
    )

    service_config: dict[str, Any] = {}
    if args.service_config:
        service_config.update(json.loads(Path(args.service_config).read_text()))
    if args.max_iters is not None:
        service_config["max_iters"] = args.max_iters
    if args.wall_clock_secs is not None:
        service_config["wall_clock_secs"] = args.wall_clock_secs

    client = CoCUAClient()

    env = DesktopEnv(
        provider_name=args.provider,
        action_space="pyautogui",
        os_type="Ubuntu",
        screen_size=(args.screen_width, args.screen_height),
        headless=args.headless,
        require_a11y_tree=False,
        cache_dir=args.cache_dir,
        client_password=args.client_password,
    )
    preserve_env = False
    try:
        log.info("resetting env for %s (boot + task setup; takes minutes) ...", args.task_id)
        t0 = time.time()
        env.reset(task_config=task_config)
        boot_secs = round(time.time() - t0, 1)
        log.info("env ready in %.0fs", boot_secs)
        controller_url = env.controller.http_server

        if args.smoke:
            import requests
            r = requests.post(
                f"{controller_url}/execute",
                json={"command": "echo cocua_smoke_ok && whoami", "shell": True, "timeout": 30},
                timeout=40,
            )
            ok = r.status_code == 200 and "cocua_smoke_ok" in str(r.json().get("output", ""))
            print("SMOKE", "PASS" if ok else "FAIL")
            return 0 if ok else 1

        quarantined: list[dict[str, Any]] = []
        if not args.skip_quarantine:
            from cocua.guest import GuestChannel
            from third_party.actor_boundary import quarantine_actor_visible_evaluators
            quarantined = quarantine_actor_visible_evaluators(
                GuestChannel(controller_url, client_password=args.client_password)
            )
            log.info("quarantined %d guest-visible evaluator source file(s)", len(quarantined))

        ask_user = env.user_simulator.respond if env.user_simulator is not None else None
        bridge = AskUserBridge(ask_user) if ask_user is not None else None
        if bridge is not None:
            service_config["ask_user_url"] = bridge.url_for_service()
            bridge.start()

        (out_dir / "meta.json").write_text(json.dumps({
            "task_id": args.task_id,
            "provider": args.provider,
            "screen_size": [args.screen_width, args.screen_height],
            "controller_url": controller_url,
            "boot_secs": boot_secs,
            "service_url": client.service_url,
            "service_config": service_config,
            "quarantined_evaluator_files": quarantined,
            "has_user_simulator": ask_user is not None,
        }, indent=2) + "\n", encoding="utf-8")

        try:
            log.info("handing %s to Co-CUA service ...", args.task_id)
            body = client.run_task(
                args.task_id, instruction, controller_url,
                client_password=args.client_password, config=service_config,
            )
        finally:
            if bridge is not None:
                bridge.stop()

        (out_dir / "transcript.json").write_text(
            json.dumps(body.get("transcript", []), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        agent_result = {
            "status": body.get("status"),
            "result": body.get("result", {}),
            "usage": body.get("usage", {}),
        }
        (out_dir / "agent_result.json").write_text(
            json.dumps(agent_result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        # SEALED: official scoring starts only after the agent has terminated.
        # Transport failures retry against the same completed env; the agent
        # is never re-entered and never sees evaluator output.
        preserve_env = True
        score = None
        last_error: Exception | None = None
        for attempt in range(1, args.eval_retries + 1):
            try:
                score = _persist_score(env.evaluate(), out_dir)
                last_error = None
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                log.warning("evaluate() attempt %d failed (env preserved): %s", attempt, exc)
                time.sleep(args.eval_retry_delay)
        if last_error is not None:
            (out_dir / "grading_blocked.json").write_text(json.dumps({
                "error_type": type(last_error).__name__,
                "error": str(last_error),
                "attempts": args.eval_retries,
                "env_preserved": True,
            }, indent=2) + "\n", encoding="utf-8")
            log.error("grading blocked; completed env preserved for operator recovery")
            return 75

        payload = {
            "task": args.task_id,
            "score": score,
            "status": agent_result["status"],
            "boot_secs": boot_secs,
            "result": agent_result["result"],
            "usage": agent_result["usage"],
            "official_evaluator_feedback_entered_agent": False,
        }
        (out_dir / "summary.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        preserve_env = False
        print("=== RESULT " + json.dumps({"task": args.task_id, "score": score,
                                          "status": agent_result["status"]}))
        return 0
    except CoCUAServiceError as exc:
        log.error("%s", exc)
        (out_dir / "error.json").write_text(
            json.dumps({"error": str(exc)}, indent=2) + "\n", encoding="utf-8"
        )
        return 1
    finally:
        if not preserve_env:
            try:
                env.close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    raise SystemExit(main())