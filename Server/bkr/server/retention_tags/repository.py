# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import DefaultRetentionTag, Job, RetentionTag


class RetentionTagRepository(Repository[RetentionTag]):
    model = RetentionTag

    def get_by_tag(self, tag: str) -> RetentionTag | None:
        """Return the retention tag with the given name, or None."""
        return self.session.scalars(
            select(RetentionTag).where(RetentionTag.tag == tag)
        ).one_or_none()

    def get_default(self) -> RetentionTag | None:
        """Return the tag which is used for jobs without a retention tag, or None."""
        return self.session.scalars(
            select(RetentionTag).join(
                DefaultRetentionTag, DefaultRetentionTag.retention_tag_id == RetentionTag.id
            )
        ).one_or_none()

    def list_all(self) -> Sequence[RetentionTag]:
        """Return all retention tags."""
        return self.session.scalars(select(RetentionTag)).all()

    def has_jobs(self, retention_tag: RetentionTag) -> bool:
        """Return True if a job uses the retention tag."""
        jobs = select(Job.id).where(Job.retention_tag == retention_tag).limit(1)
        return self.session.scalar(jobs) is not None
