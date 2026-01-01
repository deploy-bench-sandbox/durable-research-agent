from functools import partial

from psycopg.types.json import Jsonb

from app import model
from app.db import connect
from app.steps import begin_step, claim_workflow, complete_step, stop_on_crash


def summarize_document(run_id, step, document):
    crash = begin_step(run_id, step)
    summary = model.summarize(document["title"], document["text"])
    with connect() as conn, conn.transaction():
        complete_step(conn, run_id, step, summary, crash)
    return summary


def write_report(run_id, step, summaries):
    crash = begin_step(run_id, step)
    report = model.combine(summaries)
    with connect() as conn, conn.transaction():
        conn.execute(
            "UPDATE runs SET status = 'succeeded', output = %s, finished_at = now() WHERE id = %s",
            (Jsonb(report), run_id),
        )
        complete_step(conn, run_id, step, report, crash)
    return report


def research(run_id, step):
    step = stop_on_crash(run_id, step)
    try:
        with connect() as conn:
            row = claim_workflow(conn, run_id)
        if row is None:
            return
        summaries = []
        for index, document in enumerate(row[0], start=1):
            name = f"summarize_{index}"
            summaries.append(step(name, partial(summarize_document, run_id, name, document)))
        step("report", partial(write_report, run_id, "report", summaries))
    except Exception as error:
        with connect() as conn:
            conn.execute(
                "UPDATE runs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                (f"{type(error).__name__}: {str(error)[:500]}", run_id),
            )
