# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from lxml import etree

from bkr.server.database import AnySession
from bkr.server.jobs import submission
from bkr.server.jobs.repository import JobRepository
from bkr.server.model import DistroTree, Job, System, User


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
    session: AnySession,
    user: User,
    system: System,
    distro_tree: DistroTree,
    whiteboard: str | None = None,
    dryrun: bool = False,
) -> str:
    """Submit a hardware scan of the system, unless dryrun is set, and return the job XML."""
    job = submission.create_inventory_job(session, user, system, distro_tree, whiteboard)
    job_xml = etree.tostring(job.to_xml(clone=True), encoding=str)
    if dryrun:
        session.rollback()
        return job_xml
    system.add_hardware_scan(job)
    JobRepository(session).add(job)
    return job_xml
