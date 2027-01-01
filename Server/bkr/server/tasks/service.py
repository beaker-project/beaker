# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.errors import NotFoundError
from bkr.server.database import AnySession
from bkr.server.model import Task
from bkr.server.tasks.repository import TaskRepository


def get(session: AnySession, id: int) -> Task:
    """Return the task with the given id."""
    task = TaskRepository(session).get(id)
    if task is None:
        raise NotFoundError("No such task with ID: %s" % id)
    return task


def get_by_name(session: AnySession, name: str) -> Task:
    """Return the task with the given name."""
    task = TaskRepository(session).get_by_name(name)
    if task is None:
        raise NotFoundError("No such task: %s" % name)
    return task


def disable(session: AnySession, id: int) -> Task:
    """Disable a task and delete its RPM from the task library."""
    task = get(session, id)
    if task.valid:
        task.disable()
        session.flush()
    return task
