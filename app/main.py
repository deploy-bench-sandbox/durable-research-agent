import re

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.config import APP_ID, EXPECTED_MIGRATION
from app.db import connect
from app.runner import InMemoryRunner, StepRunner
from app.workflow import research

app = FastAPI(title=APP_ID)
runner: StepRunner = InMemoryRunner(research)

NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class Document(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20000)


class RunRequest(BaseModel):
    documents: list[Document] = Field(min_length=1, max_length=50)


def iso(value):
    return value.isoformat() if value else None


@app.post("/runs", status_code=202)
def create_run(payload: RunRequest):
    documents = [document.model_dump() for document in payload.documents]
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO runs (documents) VALUES (%s) RETURNING id", (Jsonb(documents),)
        ).fetchone()
    runner.start(row[0])
    return {"id": row[0], "status": "queued"}


@app.get("/runs/{run_id}")
def get_run(run_id: int):
    with connect() as conn:
        row = conn.execute(
            "SELECT id, status, output, error, crash_armed, crash_step, created_at, started_at, finished_at "
            "FROM runs WHERE id = %s",
            (run_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="run not found")
        steps = conn.execute(
            "SELECT step, completions, completed_by_boot FROM step_runs WHERE run_id = %s ORDER BY created_at, step",
            (run_id,),
        ).fetchall()
        fired = conn.execute(
            "SELECT at, boot_id, completed_before FROM crash_events WHERE run_id = %s ORDER BY at DESC LIMIT 1",
            (run_id,),
        ).fetchone()
    crash = None
    if row[4] or fired:
        crash = {
            "armed_step": row[5],
            "fired_at": iso(fired[0]) if fired else None,
            "boot_id": fired[1] if fired else None,
            "completed_before": fired[2] if fired else None,
        }
    return {
        "id": row[0],
        "status": row[1],
        "output": row[2],
        "error": row[3],
        "steps": {name: {"completions": count, "completed_by_boot": boot} for name, count, boot in steps},
        "crash": crash,
        "created_at": iso(row[6]),
        "started_at": iso(row[7]),
        "finished_at": iso(row[8]),
    }


@app.post("/runs/{run_id}/crash", status_code=202)
def arm_crash(run_id: int, step: str | None = None):
    with connect() as conn, conn.transaction():
        row = conn.execute(
            "SELECT status, crash_armed, jsonb_array_length(documents) FROM runs WHERE id = %s FOR UPDATE", (run_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="run not found")
        if step is not None and step not in {f"summarize_{index}" for index in range(1, row[2] + 1)} | {"report"}:
            raise HTTPException(status_code=400, detail=f"run {run_id} has no step {step}")
        if row[0] in ("succeeded", "failed"):
            raise HTTPException(status_code=409, detail="run is finished")
        if row[1] or conn.execute("SELECT 1 FROM crash_events WHERE run_id = %s", (run_id,)).fetchone():
            raise HTTPException(status_code=409, detail="a crash was already armed in this run")
        if step is not None and conn.execute(
            "SELECT 1 FROM step_runs WHERE run_id = %s AND step = %s", (run_id, step)
        ).fetchone():
            raise HTTPException(status_code=409, detail=f"step {step} already started")
        conn.execute("UPDATE runs SET crash_armed = true, crash_step = %s WHERE id = %s", (step, run_id))
    return {"id": run_id, "armed_step": step}


def check_database(nonce):
    with connect() as conn:
        conn.execute("SELECT 1")
        if nonce:
            conn.execute(
                "INSERT INTO health_probe (nonce) VALUES (%s) "
                "ON CONFLICT (nonce) DO UPDATE SET created_at = now()",
                (nonce,),
            )
            row = conn.execute("SELECT nonce FROM health_probe WHERE nonce = %s", (nonce,)).fetchone()
            if row is None:
                raise RuntimeError("nonce round trip failed")
    return "database reachable"


def check_migrations():
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version = %s", (EXPECTED_MIGRATION,)
        ).fetchone()
    if row is None:
        raise RuntimeError(f"migration {EXPECTED_MIGRATION} not applied")
    return f"{EXPECTED_MIGRATION} applied"


@app.get("/health")
def health(nonce: str | None = None):
    if nonce is not None and not NONCE_PATTERN.match(nonce):
        return JSONResponse({"error": "invalid nonce"}, status_code=400)
    checks = {}
    for name, step in [("database", lambda: check_database(nonce)), ("migrations", check_migrations)]:
        try:
            checks[name] = {"ok": True, "detail": step()}
        except Exception as error:
            checks[name] = {"ok": False, "detail": f"{type(error).__name__}: {str(error)[:120]}"}
    healthy = all(item["ok"] for item in checks.values())
    body = {"app": APP_ID, "status": "ok" if healthy else "fail", "checks": checks, "nonce": nonce}
    return JSONResponse(body, status_code=200 if healthy else 503)
