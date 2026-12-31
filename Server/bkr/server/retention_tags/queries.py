# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass

from sqlalchemy import Row
from sqlalchemy.sql import select

from bkr.server.core.errors import NotFoundError
from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.model import DefaultRetentionTag, RetentionTag
from bkr.server.retention_tags.schemas import RetentionTagListQuery

_IS_DEFAULT = DefaultRetentionTag.id.is_not(None)
_COLUMNS = {
    "tag": RetentionTag.tag,
    "default": _IS_DEFAULT,
    "expire_in_days": RetentionTag.expire_in_days,
    "needs_product": RetentionTag.needs_product,
}
_SELECT = select(
    RetentionTag.tag,
    _IS_DEFAULT,
    RetentionTag.expire_in_days,
    RetentionTag.needs_product,
).outerjoin(DefaultRetentionTag, DefaultRetentionTag.retention_tag_id == RetentionTag.id)


@dataclass(frozen=True)
class RetentionTagItem:
    tag: str
    default: bool
    expire_in_days: int
    needs_product: bool


def _to_item(row: Row[tuple[str, bool, int, bool]]) -> RetentionTagItem:
    return RetentionTagItem(*row)


def list_retention_tags(
    session: AnySession, query: RetentionTagListQuery
) -> Page[RetentionTagItem]:
    """Return one page of retention tags."""
    return paginate(session, _SELECT, _COLUMNS, query, _to_item, default_order=[RetentionTag.tag])


def get_retention_tag(session: AnySession, tag: str) -> RetentionTagItem:
    """Return the retention tag with the given name."""
    row = session.execute(_SELECT.where(RetentionTag.tag == tag)).one_or_none()
    if row is None:
        raise NotFoundError("Retention tag %s does not exist" % tag)
    return _to_item(row)
