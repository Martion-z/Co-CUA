# Co-CUA

**A Code-Driven Computer-Use Agent**

Co-CUA is an autonomous agent that operates a real computer by writing and
executing code. Given a natural-language task, it investigates the
environment, plans its steps, runs programs on the target machine, and
adapts based on the actual results. Reported by [XYDT (Beijing XingYun Digital Technology Co., Ltd.)](https://www.xydigit.com/).

The agent implementation (prompts, planning, and orchestration logic) is
proprietary and is not included in this repository. This repository
publishes the evaluation harness, the complete per-task trajectories, and
the full results of our OSWorld 2.1 run, so that every reported number can
be audited and the evaluation can be reproduced against your own Co-CUA
service endpoint.

## Core Capabilities

- **Code as policy.** Each action is a complete Python or Bash program.
  Multi-step operations, conditionals, and loops live inside one program;
  only decisions that need the model come back to it.
- **Mixed-mode operation.** GUI, CLI, file I/O, and native application
  APIs are combined freely within a single task.
- **On-demand vision.** The agent inspects the live desktop, images, or
  rendered documents when a judgment call needs visual evidence, with
  region crops and multi-image comparison.
- **Feedback-driven correction.** Program output, errors, exit codes, and
  visual evidence are used to locate problems and revise the approach.
- **Requirement-based self-checks.** Before declaring completion, the
  agent derives read-only checks from the original instruction and
  verifies the actual post-operation state.


## OSWorld 2.1 Results

### Experimental setup

| Item | Value |
|---|---|
| Benchmark | OSWorld 2.1, release `osworld-v2.1` ([xlang-ai/OSWorld-V2](https://github.com/xlang-ai/OSWorld-V2)) |
| Pinned code commit | `325ab352e2ff7410854bf8e3324c391bc60e7526` (`benchmark_releases/osworld-v2.1.json`) |
| Task set | **Offline subset, 82 tasks** (`test_v2_offline_no_internet.json`; no live-internet tasks) |
| Execution model | `qwen4-max` |
| Reasoning | Default thinking |
| Approach | GUI + terminal, screenshots only |
| Step limit | 500 |
| Safety ceiling (wall clock) | 10800 s (3 h) |
| Attempts per task | One scored attempt per task (failed infra runs were re-run; see Provenance) |
| Seed | 5400 |

### Environment

- The agent loop ran on an **Alibaba Cloud ECS server** (the runner host).
  It never ran inside the desktop machine.
- Each task ran in its own **Alibaba Cloud ECS desktop instance**
  provisioned by the official OSWorld `aliyun` provider from the pinned
  OSWorld 2.1 Ubuntu image, at 1920×1080, headless.
- The agent acted on the desktop **exclusively through the official
  OSWorld guest controller HTTP API** (`/execute`, `/run_python`,
  `/run_bash_script`, `/file`) — the same channel the official runner
  uses. Screenshots were captured in-guest and fetched back as files.
- Human-in-the-loop tasks were served by the official OSWorld user
  simulator through a local bridge (2 user queries across the whole run).

### Overall results

| Metric | Value |
|---|---|
| Tasks | 82 |
| **Binary score** (score = 1.0) | **32/82 = 39.02%** |
| **Partial score** (mean per-task score) | **70.97%** (0.7097 / 1.0) |
| Terminated normally (`done`) | 75 |
| Hit the agent safety ceiling (10800 s wall clock) | 5 (scored on the final environment state) |
| No result produced (infra failure) | 2 (`task_082`, `task_093`; **counted as 0**, kept in the denominator) |
| Iterations per task (min / avg / max) | 21 / 86.6 / 236 |
| Agent wall time per task (min / avg / max) | 290 s / 3115 s / 11298 s |

Scores are the official OSWorld evaluator outputs. Tasks that hit the
safety ceiling are scored on whatever state the environment was left in;
the two tasks whose runs failed at the infrastructure level before
producing a result are counted as 0 rather than dropped.

## Published materials

| Path | Contents |
|---|---|
| [`results/per_task.csv`](results/per_task.csv) | All 82 tasks: score, status, iterations, wall time, batch |
| [`task_trajectories/task_trajectories.tar.gz`](task_trajectories/task_trajectories.tar.gz) | Complete per-task evidence (packed): `result.json`, `transcript.json` (full conversation), and `iter_NN/` (every program, its output, and turn metadata) for all 82 tasks |
| [`cocua/`](cocua/) | Public evaluation harness: env lifecycle + official scoring; calls your Co-CUA service over HTTP |
| [`docs/SERVICE_API.md`](docs/SERVICE_API.md) | The HTTP contract between the harness and the (private) agent service |
| [`scripts/`](scripts/) | Smoke test and batch-run templates |


## Evaluation

The harness in `cocua/` owns environment lifecycle and official scoring;
the agent itself runs behind the HTTP contract in
[`docs/SERVICE_API.md`](docs/SERVICE_API.md). Point `COCUA_SERVICE_URL` at
a service implementing that contract, set `OSWORLD_ROOT` to a pinned
OSWorld-V2 checkout, then:

```bash
# 1. infra check (env boot + controller roundtrip, no agent)
bash scripts/smoke.sh

# 2. full batch
bash scripts/run_batch_example.sh
```

Scoring is sealed: `env.evaluate()` runs only after the service call
returns, and its output is never sent to the service.

