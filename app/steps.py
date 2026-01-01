import os
import secrets
import signal
import socket
import sys

from psycopg.types.json import Jsonb

from app.db import connect

HOSTNAME = socket.gethostname()
BOOT_IDS = {}


def boot_id():
    return BOOT_IDS.setdefault(os.getpid(), secrets.token_hex(8))


def claim_workflow(conn, run_id):
    return conn.execute(
        "UPDATE runs SET status = 'running', started_at = coalesce(started_at, now()), "
        "workflow_host = coalesce(workflow_host, %s), workflow_pid = coalesce(workflow_pid, %s), "
        "workflow_boot = coalesce(workflow_boot, %s) WHERE id = %s RETURNING documents",
        (HOSTNAME, os.getpid(), boot_id(), run_id),
    ).fetchone()


def begin_step(run_id, step):
    with connect() as conn, conn.transaction():
        armed = conn.execute(
            "SELECT crash_armed, crash_step, workflow_host, workflow_pid, workflow_boot FROM runs "
            "WHERE id = %s FOR UPDATE",
            (run_id,),
        ).fetchone()
        conn.execute(
            "INSERT INTO step_runs (run_id, step) VALUES (%s, %s) ON CONFLICT (run_id, step) DO NOTHING",
            (run_id, step),
        )
        if armed is None or not armed[0] or armed[1] not in (None, step):
            return None
        same_host = armed[2] == HOSTNAME
        completed = dict(conn.execute(
            "SELECT step, completions FROM step_runs WHERE run_id = %s AND completions > 0", (run_id,)
        ).fetchall())
        conn.execute("UPDATE runs SET crash_armed = false, crash_step = %s WHERE id = %s", (step, run_id))
        conn.execute(
            "INSERT INTO crash_events (run_id, step, boot_id, completed_before, workflow_boot) "
            "VALUES (%s, %s, %s, %s, %s)",
            (run_id, step, boot_id(), Jsonb(completed), armed[4] if same_host else None),
        )
    return {"workflow_pid": armed[3] if same_host and armed[3] != os.getpid() else None}


def kill_process_group(workflow_pid=None):
    if workflow_pid is not None:
        try:
            os.killpg(os.getpgid(workflow_pid), signal.SIGKILL)
        except OSError:
            pass
    try:
        os.killpg(os.getpgrp(), signal.SIGKILL)
    except OSError:
        pass
    os._exit(1)


def stop_on_crash(run_id, step):
    def run(name, body):
        result = step(name, body)
        with connect() as conn:
            crashed = conn.execute(
                "SELECT step FROM crash_events WHERE run_id = %s AND workflow_boot = %s", (run_id, boot_id())
            ).fetchone()
        if crashed:
            print(f"crash armed: run {run_id} kills the process group of its workflow", file=sys.stderr, flush=True)
            kill_process_group()
            raise RuntimeError(f"the workflow of run {run_id} still runs after the crash of step {crashed[0]}")
        return result

    return run


def complete_step(conn, run_id, step, output, crash):
    if crash:
        print(f"crash armed: run {run_id} kills its process group during step {step}", file=sys.stderr, flush=True)
        kill_process_group(crash["workflow_pid"])
        raise RuntimeError(f"step {step} still runs after the kill of its process group")
    conn.execute(
        "UPDATE step_runs SET output = %s, completions = completions + 1, completed_by_boot = %s "
        "WHERE run_id = %s AND step = %s",
        (Jsonb(output), boot_id(), run_id, step),
    )
