# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement
from sqlalchemy.orm import contains_eager, selectinload
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.executed_tasks.schemas import ExecutedTaskListQuery
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    Job,
    OSMajor,
    OSVersion,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
    VirtResource,
)
from bkr.server.util import url

_COLUMNS = {
    "id": RecipeTask.id,
    "t_id": RecipeTask.id,
    "recipe_id": Recipe.id,
    "whiteboard": Recipe.whiteboard,
    "name": RecipeTask.name,
    "version": RecipeTask.version,
    "distro": Distro.name,
    "osmajor": OSMajor.osmajor,
    "variant": DistroTree.variant,
    "arch": Arch.arch,
    "system": RecipeResource.fqdn,
    "started_at": RecipeTask.start_time,
    "finished_at": RecipeTask.finish_time,
    "status": RecipeTask.status,
    "result": RecipeTask.result,
}


@dataclass(frozen=True)
class Log:
    id: int
    path: str
    href: str


@dataclass(frozen=True)
class OpenStackInstance:
    id: str
    floating_ip: str
    url: str | None


@dataclass(frozen=True)
class ExecutedTask:
    id: int
    t_id: str
    recipe_id: int
    whiteboard: str | None
    name: str
    version: str | None
    task_id: int | None
    distro_tree_id: int | None
    distro: str | None
    variant: str | None
    arch: str | None
    system: str | None
    system_type: str | None
    openstack_instance: OpenStackInstance | None
    started_at: datetime | None
    finished_at: datetime | None
    kill_time: datetime | None
    logs: list[Log]
    status: str
    result: str


def _to_utc(time: datetime | None) -> datetime | None:
    return time and time.replace(microsecond=0, tzinfo=UTC)


def _to_executed_task(task: RecipeTask) -> ExecutedTask:
    recipe = task.recipe
    tree = recipe.distro_tree
    resource = recipe.resource
    instance = None
    if isinstance(resource, VirtResource):
        instance = OpenStackInstance(
            str(resource.instance_id), str(resource.floating_ip), resource.href
        )
    return ExecutedTask(
        id=task.id,
        t_id=task.t_id,
        recipe_id=recipe.id,
        whiteboard=recipe.whiteboard,
        name=task.name,
        version=task.version,
        task_id=task.task_id,
        distro_tree_id=tree and tree.id,
        distro=tree and tree.distro.name,
        variant=tree and tree.variant,
        arch=tree and tree.arch.arch,
        system=resource and resource.fqdn,
        system_type=resource and resource.type.value,
        openstack_instance=instance,
        started_at=_to_utc(task.start_time),
        finished_at=_to_utc(task.finish_time),
        kill_time=_to_utc(task.watchdog and task.watchdog.kill_time),
        logs=[Log(log.id, log.combined_path, url(log.href)) for log in task.logs],
        status=task.status.value,
        result=task.result.value,
    )


def _list(
    session: AnySession, query: ExecutedTaskListQuery, *conditions: ColumnElement[bool]
) -> Page[ExecutedTask]:
    ids = {
        Job.id: query.job_id,
        Distro.id: query.distro_id,
        DistroTree.id: query.distro_tree_id,
        RecipeTask.task_id: query.task_id,
        RecipeTask.id: query.recipe_task_id,
    }
    conditions += tuple(column.in_(values) for column, values in ids.items() if values)
    all_tasks = (
        select(RecipeTask.id)
        .join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .where(Job.deleted.is_(None))
    )
    recipe = contains_eager(RecipeTask.recipe)
    tree = recipe.contains_eager(Recipe.distro_tree)
    return paginate(
        session,
        select(RecipeTask)
        .outerjoin(RecipeTask.recipe)
        .outerjoin(Recipe.recipeset)
        .outerjoin(RecipeSet.job)
        .outerjoin(Recipe.distro_tree)
        .outerjoin(DistroTree.arch)
        .outerjoin(DistroTree.distro)
        .outerjoin(Distro.osversion)
        .outerjoin(OSVersion.osmajor)
        .outerjoin(Recipe.resource)
        .where(Job.deleted.is_(None), *conditions)
        .options(
            tree.contains_eager(DistroTree.arch),
            tree.contains_eager(DistroTree.distro),
            recipe.contains_eager(Recipe.resource),
            selectinload(RecipeTask.logs),
            selectinload(RecipeTask.watchdog),
        ),
        _COLUMNS,
        query,
        lambda row: _to_executed_task(row[0]),
        default_order=[RecipeTask.id.desc()],
        count_table=None if conditions else all_tasks.subquery(),
    )


def list_all(session: AnySession, query: ExecutedTaskListQuery) -> Page[ExecutedTask]:
    """Return one page of the tasks in all jobs, newest first."""
    return _list(session, query)


def list_of_distro(
    session: AnySession, query: ExecutedTaskListQuery, distro_id: int
) -> Page[ExecutedTask]:
    """Return one page of the tasks which ran on the distro, newest first."""
    return _list(session, query, DistroTree.distro_id == distro_id)


def list_of_distro_tree(
    session: AnySession, query: ExecutedTaskListQuery, distro_tree_id: int
) -> Page[ExecutedTask]:
    """Return one page of the tasks which ran on the distro tree, newest first."""
    return _list(session, query, Recipe.distro_tree_id == distro_tree_id)


def list_of_task(
    session: AnySession, query: ExecutedTaskListQuery, task_id: int
) -> Page[ExecutedTask]:
    """Return one page of the runs of a task from the library, newest first."""
    return _list(session, query, RecipeTask.task_id == task_id)
