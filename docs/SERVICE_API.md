# Co-CUA Service API (private backend contract)

The public harness (`cocua/`) owns environment lifecycle and official
scoring. The private Co-CUA service owns the entire agent loop: planning,
program execution, visual observation, self-checks, and termination.

## Endpoint

```
POST {COCUA_SERVICE_URL}/v1/tasks
Authorization: Bearer {COCUA_API_KEY}      # optional
Content-Type: application/json
```

One request = one complete task. The call blocks until the agent loop
terminates (done / failed / budget exhausted). The harness read timeout
defaults to 12 h; keep the service-side wall-clock budget below it.

### Request

```json
{
  "task_id": "task_001",
  "instruction": "<public task instruction, credentials restored>",
  "controller_url": "http://<guest-ip>:5000",
  "client_password": "<guest sudo password>",
  "config": {
    "max_iters": 500,
    "wall_clock_secs": 10800,
    "ask_user_url": "http://<runner-ip>:<port>/ask"
  }
}
```

- `controller_url` is the **official OSWorld guest controller**. The
  service acts on the desktop exclusively through its HTTP API:
  `/execute` (shell), `/run_python`, `/run_bash_script`, `/file` (fetch).
  Screenshots are captured in-guest (e.g. `scrot` / ImageMagick `import`)
  and fetched back as files — the same channel the official runner uses.
- `config` is opaque to the harness; only the keys above are defined by
  this contract. Extra keys are service-side settings.
- `ask_user_url` is present only for human-in-the-loop tasks. Protocol:
  `POST {"question": "..."}` → `{"answer": "..."}`. The endpoint serves
  the official OSWorld user simulator running in the harness process.

### Response (200)

```json
{
  "status": "done",
  "result": { "iters": 26, "wall_secs": 1234.5, "...": "free-form counters" },
  "transcript": [ { "turn": 1, "...": "one JSON object per turn" } ],
  "usage": { "input_tokens": 0, "output_tokens": 0 }
}
```

- `status` (required): `done` | `failed` | `timeout` | `safety_ceiling` | ...
- `transcript`: the complete turn-by-turn record. The harness saves it
  verbatim as `transcript.json`; it is the artifact published for audit.
- Non-200 responses abort the attempt; the harness records `error.json`
  and still closes the environment.

## Sealed evaluation invariant

The harness calls `env.evaluate()` **only after** `/v1/tasks` returns.
Evaluator output is never sent to the service. The service must not read
task-class files in the guest: the harness quarantines mechanically
identified evaluator sources before the task call starts
(`third_party/actor_boundary.py`, fail-closed).

## Network prerequisites

- runner → service: HTTPS/HTTP reachability of `COCUA_SERVICE_URL`.
- service → guest: reachability of `controller_url` (cloud instances in
  the same VPC, or an SSH tunnel for local providers).
- service → runner: reachability of `ask_user_url` when present
  (set `COCUA_ASK_BRIDGE_ADVERTISE_HOST` to an address the service can
  reach).