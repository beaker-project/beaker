# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING

from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.default_retention_tag.repository import DefaultRetentionTagRepository
from bkr.server.model import DefaultRetentionTag, RetentionTag
from bkr.server.retention_tags.repository import RetentionTagRepository
from bkr.server.retention_tags.schemas import CreateRetentionTagRequest, UpdateRetentionTagRequest


def _get(session: AnySession, tag: str) -> RetentionTag:
    retention_tag = RetentionTagRepository(session).get_by_tag(tag)
    if retention_tag is None:
        raise NotFoundError("Retention tag %s does not exist" % tag)
    return retention_tag


def get_default(session: AnySession) -> RetentionTag:
    """Return the tag which is used for jobs without a retention tag."""
    retention_tag = RetentionTagRepository(session).get_default()
    if retention_tag is None:
        raise InvalidError("There is no default retention tag")
    return retention_tag


def set_default(session: AnySession, retention_tag: RetentionTag) -> None:
    """Make this the default tag in place of the current one."""
    defaults = DefaultRetentionTagRepository(session)
    default = defaults.get_current()
    if default is None:
        defaults.add(DefaultRetentionTag(retention_tag))
    else:
        default.change(retention_tag)
        session.flush()


def create(session: AnySession, new: CreateRetentionTagRequest) -> None:
    """Add a retention tag."""
    if RetentionTagRepository(session).get_by_tag(new.tag) is not None:
        raise InvalidError("Retention tag %s already exists" % new.tag)
    retention_tag = RetentionTag(
        tag=new.tag,
        expire_in_days=new.expire_in_days,
        needs_product=new.needs_product,
    )
    RetentionTagRepository(session).add(retention_tag)
    if new.default:
        set_default(session, retention_tag)


def update(session: AnySession, tag: str, changes: UpdateRetentionTagRequest) -> str:
    """Change a retention tag and return its name, which can be a new one."""
    retention_tag = _get(session, tag)
    if changes.tag is not MISSING:
        existing = RetentionTagRepository(session).get_by_tag(changes.tag)
        if existing not in (None, retention_tag):
            raise InvalidError("Retention tag %s already exists" % changes.tag)
        retention_tag.rename(changes.tag)
    if changes.expire_in_days is not MISSING:
        retention_tag.set_expire_in_days(changes.expire_in_days)
    if changes.needs_product is not MISSING:
        is_default = RetentionTagRepository(session).get_default() is retention_tag
        if changes.needs_product and is_default:
            raise InvalidError("Retention tag %s is the default, it cannot require a product" % tag)
        retention_tag.set_needs_product(changes.needs_product)
    if changes.default is not MISSING:
        if changes.default:
            set_default(session, retention_tag)
        elif RetentionTagRepository(session).get_default() is retention_tag:
            raise InvalidError(
                "Retention tag %s is the default, make another tag the default instead" % tag
            )
    session.flush()
    return retention_tag.tag


def delete(session: AnySession, tag: str) -> None:
    """Delete a retention tag which no job uses."""
    retention_tag = _get(session, tag)
    if RetentionTagRepository(session).get_default() is retention_tag:
        raise InvalidError("Retention tag %s is the default" % tag)
    if RetentionTagRepository(session).has_jobs(retention_tag):
        raise InvalidError("Retention tag %s is used by jobs" % tag)
    RetentionTagRepository(session).remove(retention_tag)
