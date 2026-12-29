"""In-memory task service exposed to the agent as tools."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Task:
    """One task stored in memory."""

    id: int
    title: str
    done: bool = False

    def as_dict(self) -> dict[str, object]:
        return {"id": self.id, "title": self.title, "done": self.done}


class TaskStore:
    """In-memory task store, one instance per application."""

    def __init__(self) -> None:
        self._tasks: dict[int, Task] = {}
        self._next_id = 1

    def seed(self) -> None:
        """Populate initial demo tasks."""
        self.add("Write the release notes")
        self.add("Review the pull request")
        self.add("Plan the sprint")

    def add(self, title: str) -> Task:
        task = Task(id=self._next_id, title=title)
        self._tasks[task.id] = task
        self._next_id += 1
        return task

    def get(self, task_id: int) -> Task | None:
        return self._tasks.get(task_id)

    def all(self) -> list[Task]:
        return [self._tasks[key] for key in sorted(self._tasks)]

    def delete(self, task_id: int) -> None:
        self._tasks.pop(task_id)


class TaskService:
    """Task operations. Every public method becomes an agent tool.

    ``complete_task`` and ``delete_task`` require human approval through the
    ``approval_required_func`` predicate in :mod:`web_agent`. pydantic-ai's
    built-in web UI renders the approval request and resumes the run with the
    user's decision.
    """

    def __init__(self, store: TaskStore) -> None:
        self._store = store

    def list_tasks(self) -> list[dict[str, object]]:
        """List every task with its id, title and completion status."""
        return [task.as_dict() for task in self._store.all()]

    def create_task(self, title: str) -> str:
        """Create a new task with the given title."""
        task = self._store.add(title)
        return f"Created task {task.id}: {task.title}"

    def complete_task(self, task_id: int) -> str:
        """Mark an existing task as completed. Requires human approval."""
        task = self._store.get(task_id)
        if task is None:
            return f"Task {task_id} not found."
        task.done = True
        return f"Completed task {task.id}: {task.title}"

    def delete_task(self, task_id: int) -> str:
        """Delete a task permanently. Requires human approval."""
        task = self._store.get(task_id)
        if task is None:
            return f"Task {task_id} not found."
        self._store.delete(task_id)
        return f"Deleted task {task.id}: {task.title}"
