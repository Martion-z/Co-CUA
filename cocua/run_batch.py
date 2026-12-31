#!/usr/bin/env python3
"""Batch scheduler: run a task list against the Co-CUA service concurrently.

Each task runs as an independent `python -m cocua.run_task` subprocess with
its own output directory and log, mirroring one-attempt-per-task evaluation.
The scheduler contains no agent logic; it only plans, launches, and collects.

Task list JSON formats (both accepted):
    ["task_001", "task_002", ...]
    {"tasks": ["task_001", ...]}          # extra keys are recorded, not used

Outputs under --out:
    plan.json                 resolved plan (tasks, provider, budgets)
    status.json               per-task return codes and result paths
    summary/results.json      [{task_id, score, status}, ...] for scored tasks
    <task_id>/                per-task transcript / result.txt / logs
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_tasks(path: Path) -> list[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("tasks")
    if not isinstance(data, list) or not all(isinstance(t, str) for t in data):
        raise SystemExit(f"unrecognized task list format: {path}")
    seen: set[str] = set()
    tasks = []
    for task in data:
        if task not in seen:
            seen.add(task)
            tasks.append(task)
    return tasks


def collect_summary(out_dir: Path, tasks: list[str]) -> list[dict]:
    rows = []
    for task in tasks:
        task_dir = out_dir / task
        result_txt = task_dir / "result.txt"
        summary = task_dir / "summary.json"
        row: dict = {"task_id": task, "score": None, "status": "unscored"}
        if result_txt.is_file():
            try:
                row["score"] = float(result_txt.read_text().strip())
            except ValueError:
                pass
        if summary.is_file():
            try:
                row["status"] = json.loads(summary.read_text()).get("status", row["status"])
            except (ValueError, OSError):
                pass
        rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tasks-file", required=True, help="JSON task list")
    ap.add_argument("--out", required=True, help="batch output directory (must not exist)")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--provider", default=os.environ.get("COCUA_PROVIDER", "aliyun"))
    ap.add_argument("--max-iters", type=int, default=None)
    ap.add_argument("--wall-clock-secs", type=float, default=None)
    ap.add_argument("--service-config", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if args.concurrency < 1:
        ap.error("--concurrency must be positive")

    tasks = load_tasks(Path(args.tasks_file))
    out_dir = Path(args.out).resolve()
    if out_dir.exists():
        raise SystemExit(f"use a new batch directory; already exists: {out_dir}")

    plan = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "tasks_file": str(Path(args.tasks_file).resolve()),
        "tasks": tasks,
        "provider": args.provider,
        "concurrency": args.concurrency,
        "max_iters": args.max_iters,
        "wall_clock_secs": args.wall_clock_secs,
        "service_config": args.service_config,
        "osworld_root": os.environ.get("OSWORLD_ROOT", ""),
    }
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    out_dir.mkdir(parents=True)
    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    def run_one(task: str) -> dict:
        task_dir = out_dir / task
        task_dir.mkdir()
        command = [
            sys.executable, "-u", "-m", "cocua.run_task", task,
            "--out", str(task_dir),
            "--provider", args.provider,
            "--cache-dir", str(task_dir / "cache"),
        ]
        if args.max_iters is not None:
            command += ["--max-iters", str(args.max_iters)]
        if args.wall_clock_secs is not None:
            command += ["--wall-clock-secs", str(args.wall_clock_secs)]
        if args.service_config:
            command += ["--service-config", args.service_config]
        log_path = task_dir / "run.log"
        try:
            with log_path.open("w", encoding="utf-8") as stream:
                code = subprocess.run(
                    command, cwd=ROOT, env=dict(os.environ),
                    stdout=stream, stderr=subprocess.STDOUT, check=False,
                ).returncode
        except OSError as exc:
            log_path.write_text(str(exc) + "\n", encoding="utf-8")
            code = 1
        result = {"task": task, "returncode": code, "dir": str(task_dir)}
        print(f"{task}: {'ok' if code == 0 else f'exit {code}'}", flush=True)
        return result

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(run_one, tasks))

    (out_dir / "status.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )
    summary_dir = out_dir / "summary"
    summary_dir.mkdir()
    rows = collect_summary(out_dir, tasks)
    (summary_dir / "results.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    scored = [r for r in rows if r["score"] is not None]
    if scored:
        mean = sum(r["score"] for r in scored) / len(scored)
        binary = sum(1 for r in scored if r["score"] == 1.0)
        print(f"\nscored {len(scored)}/{len(tasks)} | average {mean:.4f} | "
              f"binary {binary}/{len(scored)} ({binary / len(scored):.2%})")
    return int(any(r["returncode"] != 0 for r in results))


if __name__ == "__main__":
    raise SystemExit(main())