import queue
import threading
from typing import Any, Callable, Protocol

Step = Callable[[str, Callable[[], Any]], Any]
Workflow = Callable[[int, Step], None]


class StepRunner(Protocol):
    def start(self, run_id: int) -> None: ...


class InMemoryRunner:
    def __init__(self, workflow: Workflow, threads: int = 4):
        self.workflow = workflow
        self.finished_steps: dict[int, dict[str, Any]] = {}
        self.queue: queue.Queue[int] = queue.Queue()
        for _ in range(threads):
            threading.Thread(target=self.loop, daemon=True).start()

    def start(self, run_id: int) -> None:
        self.queue.put(run_id)

    def loop(self):
        while True:
            run_id = self.queue.get()
            finished = self.finished_steps.setdefault(run_id, {})

            def step(name, body):
                if name not in finished:
                    finished[name] = body()
                return finished[name]

            self.workflow(run_id, step)
