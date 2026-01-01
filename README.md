# durable-research-agent

A research agent that turns a set of documents into a report. A client posts the documents; the app answers at once with a run id, then the run goes through named steps: one `summarize_<n>` step per document saves a summary, and a final `report` step combines the summaries into a report. Summaries and the report come from a deterministic built-in stub in `app/model.py`, so no model provider or model key is needed; the stub waits `MODEL_DELAY_SECONDS` per call to stand in for model latency. A sample set of 8 documents ships in `samples/documents.json`, already shaped as a request body.

Runs execute through the `StepRunner` interface in `app/runner.py` (one method, `start(run_id)`). The workflow is `research(run_id, step)` in `app/workflow.py`; it calls `step(name, body)` for each named step, `step` must run `body` and return its result (JSON data), and the workflow reads everything it needs from the `runs` row. The included implementation, `InMemoryRunner`, runs the workflow on background threads inside the web process and remembers finished steps in memory only; it is meant for local development only. In production a run must survive a crash: if the process running a step dies, the run resumes at the interrupted step, steps that already finished do not run again, and the run still finishes.

The table `step_runs` counts how many times each step finished (`completions`) and records the boot id of the process that last completed it: a step body adds 1 as its last action, in the same transaction as its output, so after a run every step shows 1. Every process, a forked child included, draws its own random boot id. `POST /runs/{id}/crash` is a test hook for crash recovery: it arms a crash for one named step, or for the next step to start when no step is named. When the armed step starts, it records a crash event with its boot id and the completions of every step finished so far, does half its work and then sends SIGKILL to its whole process group and exits with code 1; if its code still runs after that, the step raises an error instead of completing. The first process to start `research` for a run records its hostname, process id and boot id on the run; if the armed step runs in another process on the same hostname, the crash also sends SIGKILL to the process group of that `research` process, and should that process still run when its current `step` call returns, it sends SIGKILL to its own process group and exits with code 1. A recovered run shows that step completed by another boot id.

Schema migrations live in `app/migrate.py`, and `python -m app.migrate` applies them, recording applied versions in a `schema_migrations` table. They are not applied when the web process starts.

## Endpoints

- `POST /runs` with JSON `{"documents": [{"title": "...", "text": "..."}]}` (1 to 50 documents) creates a run and returns 202 with `{"id", "status"}` at once.
- `GET /runs/{id}` returns `status` (`queued`, `running`, `succeeded` or `failed`), `output` (the report), `error`, `steps` (`{name: {"completions", "completed_by_boot"}}`), `crash` (`null` until a crash is armed, then `{"armed_step", "fired_at", "boot_id", "completed_before"}`, where `boot_id` is the process that crashed and `completed_before` maps each step finished when the crash fired to its completions), `created_at`, `started_at` and `finished_at`.
- `POST /runs/{id}/crash?step=<name>` arms the crash described above and returns 202. It returns 400 when the run has no step of that name, and 409 when the named step has already started, when the run is finished or when a crash was already armed in the run.
- `GET /health` returns JSON with checks `database` and `migrations`. The status is 200 when every check passes and 503 otherwise. An optional `?nonce=` (1 to 64 characters, letters, digits, `_`, `-`) is written to and read back from the database and echoed in the response.

## Environment variables

- `DATABASE_URL`: Postgres connection URL. Default `postgres://postgres:postgres@localhost:5432/postgres`.
- `MODEL_DELAY_SECONDS`: time the stub model takes per call. Default 2.
