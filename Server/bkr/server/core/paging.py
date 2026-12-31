# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Callable, Mapping

from pydantic import MISSING
from sqlalchemy import Row, Select
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql import func, select

from bkr.server.core.schemas import ListQuery, Page
from bkr.server.database import AnySession
from bkr.server.search_utility import lucene_to_sqlalchemy

MAX_PAGE_SIZE = 500


def paginate[Columns: tuple, Entry](
    session: AnySession,
    statement: Select[Columns],
    columns: Mapping[str, InstrumentedAttribute],
    query: ListQuery,
    to_entry: Callable[[Row[Columns]], Entry],
) -> Page[Entry]:
    """Return one page of the rows, filtered and sorted by the query parameters."""
    if query.q:
        statement = statement.where(
            lucene_to_sqlalchemy(
                query.q, search_columns=columns, default_columns=set(columns.values())
            )
        )
    count = session.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    if query.sort_by is not MISSING:
        column = columns[query.sort_by]
        statement = statement.order_by(None).order_by(
            column.desc() if query.order == "desc" else column
        )
    page_size = MAX_PAGE_SIZE
    if query.page_size is not MISSING:
        page_size = min(query.page_size, MAX_PAGE_SIZE)
    rows = session.execute(statement.limit(page_size).offset((query.page - 1) * page_size))
    return Page(
        entries=[to_entry(row) for row in rows],
        count=count or 0,
        page=query.page,
        page_size=page_size,
    )
