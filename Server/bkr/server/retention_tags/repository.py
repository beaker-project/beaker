# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import Job, RetentionTag


def get_by_tag(session: AnySession, tag: str) -> RetentionTag | None:
    """Return the retention tag with the given name, or None."""
    return session.scalars(select(RetentionTag).where(RetentionTag.tag == tag)).one_or_none()


def get_default(session: AnySession) -> RetentionTag | None:
    """Return the tag which is used for jobs without a retention tag, or None."""
    return session.scalars(
        select(RetentionTag).where(RetentionTag.is_default.is_(True))
    ).one_or_none()


def list_all(session: AnySession) -> Sequence[RetentionTag]:
    """Return all retention tags."""
    return session.scalars(select(RetentionTag)).all()


def has_jobs(session: AnySession, retention_tag: RetentionTag) -> bool:
    """Return True if a job uses the retention tag."""
    jobs = select(Job.id).where(Job.retention_tag == retention_tag).limit(1)
    return session.scalar(jobs) is not None


def add(session: AnySession, retention_tag: RetentionTag) -> None:
    """Save a new retention tag."""
    session.add(retention_tag)
    session.flush()


def remove(session: AnySession, retention_tag: RetentionTag) -> None:
    """Delete the retention tag."""
    session.delete(retention_tag)
    session.flush()
