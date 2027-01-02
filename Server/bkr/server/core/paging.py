# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Callable, Collection, Mapping, Sequence

from pydantic import MISSING
from sqlalchemy import ColumnElement, FromClause, Row, Select
from sqlalchemy.orm import InstrumentedAttribute, QueryableAttribute
from sqlalchemy.sql import func, select

from bkr.server.core.schemas import ListQuery, Page
from bkr.server.database import AnySession
from bkr.server.search_utility import lucene_to_sqlalchemy

MAX_PAGE_SIZE = 500

type SortableColumn = InstrumentedAttribute | ColumnElement
type RelatedColumn = tuple[QueryableAttribute, InstrumentedAttribute]


def paginate[Columns: tuple, Entry](
    session: AnySession,
    statement: Select[Columns],
    columns: Mapping[str, SortableColumn],
    query: ListQuery,
    to_entry: Callable[[Row[Columns]], Entry],
    *,
    default_order: Sequence[SortableColumn],
    related_columns: Mapping[str, RelatedColumn] | None = None,
    partial_columns: Collection[InstrumentedAttribute] = (),
    count_table: FromClause | None = None,
) -> Page[Entry]:
    """Return one page of the rows, filtered and sorted by the query parameters.

    The default order must be unique. It also sorts the rows which are equal in
    the column of sort_by, so that no row is missing or repeated between pages.

    The related columns are a relationship to many rows and its column. They can
    be filtered, but not sorted. Words without a field name match any part of the
    partial columns.
    """
    if query.q:
        search_columns = {**columns, **(related_columns or {})}
        statement = statement.where(
            lucene_to_sqlalchemy(
                query.q,
                search_columns=search_columns,
                default_columns=set(search_columns.values()),
                partial_columns=partial_columns,
            )
        )
    counted = statement.subquery() if query.q or count_table is None else count_table
    count = session.scalar(select(func.count()).select_from(counted))
    if query.sort_by is not MISSING:
        column = columns[query.sort_by]
        statement = statement.order_by(column.desc() if query.order == "desc" else column)
    statement = statement.order_by(*default_order)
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
