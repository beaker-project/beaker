# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from pydantic import MISSING

from bkr.server import metrics
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.core.errors import ConflictError, ForbiddenError, InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.groups.repository import GroupRepository
from bkr.server.jobs import submission
from bkr.server.jobs.repository import JobRepository
from bkr.server.jobs.schemas import SubmitInventoryJobRequest, SubmitJobRequest, UpdateJobRequest
from bkr.server.model import (
    DistroTree,
    EmailAddress,
    Group,
    Job,
    Product,
    RetentionTag,
    System,
    User,
)
from bkr.server.products.repository import ProductRepository
from bkr.server.retention_tags.repository import RetentionTagRepository


def get_job(session: AnySession, id: int) -> Job:
    """Return the job with the given id."""
    job = JobRepository(session).get(id)
    if job is None:
        raise NotFoundError("Job not found")
    return job


def update_job(session: AnySession, id: int, changes: UpdateJobRequest, user: User) -> Job:
    """Change the metadata of a job and return it."""
    job = get_job(session, id)
    if not job.can_edit(user):
        raise ForbiddenError("Cannot edit job %s" % job.id)
    if changes.whiteboard is not MISSING:
        job.set_whiteboard(changes.whiteboard, user, "HTTP")
    if changes.retention_tag is not MISSING or changes.product is not MISSING:
        _update_retention(session, job, changes, user)
    if changes.cc is not MISSING:
        addresses = [changes.cc] if isinstance(changes.cc, str) else changes.cc
        job.set_cc([EmailAddress(address) for address in addresses], user, "HTTP")
    session.flush()
    return job


def _update_retention(session: AnySession, job: Job, changes: UpdateJobRequest, user: User) -> None:
    retention_tag, product = job.retention_tag, job.product
    if changes.retention_tag is not MISSING:
        retention_tag = RetentionTagRepository(session).get_by_tag(changes.retention_tag)
        if retention_tag is None:
            raise InvalidError("No such retention tag %r" % changes.retention_tag)
    if changes.product is None:
        product = None
    elif changes.product is not MISSING:
        product = ProductRepository(session).get_by_name(changes.product)
        if product is None:
            raise InvalidError("No such product %r" % changes.product)
    job.set_retention(retention_tag, product, user, "HTTP")


def delete_job(session: AnySession, id: int, user: User) -> None:
    """Mark a finished job as deleted."""
    job = get_job(session, id)
    if not job.can_delete(user):
        raise ForbiddenError("Cannot delete job")
    job.delete()
    session.flush()


def submit_job(
    session: AnySession, request: SubmitJobRequest, user: User, ignore_missing_tasks: bool = False
) -> Job:
    """Submit a job.

    Tasks which are not in the task library are left out if ignore_missing_tasks is set.
    """
    job = submission.create_job(
        session,
        submitter=user,
        owner=_get_owner(request.owner) if request.owner is not None else user,
        group=_get_group(session, request.group) if request.group is not None else None,
        retention_tag=(
            _get_retention_tag(session, request.retention_tag)
            if request.retention_tag is not None
            else None
        ),
        product=_get_product(session, request.product) if request.product is not None else None,
        recipesets=[
            submission.create_recipeset(session, recipeset, ignore_missing_tasks)
            for recipeset in request.recipesets
        ],
        whiteboard=request.whiteboard,
        cc=[EmailAddress(address) for address in request.cc],
        extra_xml=request.extra_xml,
    )
    JobRepository(session).add(job)
    metrics.measure("counters.recipes_submitted", len(list(job.all_recipes)))
    return job


def _get_owner(name: str) -> User:
    owner = User.by_user_name(name)
    if owner is None:
        raise InvalidError("%s is not a valid user name" % name)
    return owner


def _get_group(session: AnySession, name: str) -> Group:
    group = GroupRepository(session).get_by_name(name)
    if group is None:
        raise InvalidError("%s is not a valid group" % name)
    return group


def _get_retention_tag(session: AnySession, name: str) -> RetentionTag:
    retention_tags = RetentionTagRepository(session)
    retention_tag = retention_tags.get_by_tag(name.lower())
    if retention_tag is None:
        raise InvalidError(
            "Invalid retention_tag attribute passed. Needs to be one of %s. You gave: %s"
            % (",".join(tag.tag for tag in retention_tags.list_all()), name)
        )
    return retention_tag


def _get_product(session: AnySession, name: str) -> Product:
    product = ProductRepository(session).get_by_name(name)
    if product is None:
        raise InvalidError("You entered an invalid product name: %s" % name)
    return product


def submit_reserve_job(
    session: AnySession,
    user: User,
    distro_trees: Sequence[DistroTree],
    options: submission.ReserveOptions,
) -> Job:
    """Submit a job which reserves one system for each distro tree."""
    job = submission.create_reserve_job(session, user, distro_trees, options)
    JobRepository(session).add(job)
    return job


def submit_inventory_job(
    session: AnySession, request: SubmitInventoryJobRequest, user: User
) -> Job:
    """Submit a job which scans the hardware of the system, or return it unsaved for a dry run."""
    system = _get_system(request.fqdn, user)
    if request.dryrun:
        job = submission.create_inventory_job(session, user, system)
        session.rollback()
        return job
    if system.find_current_hardware_scan_recipe():
        raise ConflictError("Hardware scanning already in progress")
    job = submission.create_inventory_job(session, user, system)
    system.add_hardware_scan(job)
    JobRepository(session).add(job)
    return job


def _get_system(fqdn: str, user: User) -> System:
    try:
        return System.by_fqdn(fqdn, user)
    except DatabaseLookupError:
        raise InvalidError("System not found: %s" % fqdn)
