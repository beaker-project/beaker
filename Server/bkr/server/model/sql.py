# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from sqlalchemy.sql import and_, insert, literal, select, text


def conditional_insert(table, unique_values, extra_values=()):
    """
    Return an INSERT which adds a row if it does not exist, or does nothing.

    unique_values and extra_values are dicts of (column -> scalar). The values
    in extra_values do not participate in the unique identity of the row.

    The inner SELECT is FOR UPDATE so that MySQL takes an exclusive lock
    immediately. Upgrading a shared lock later is subject to deadlocks if
    another transaction is doing the same thing.
    """
    values = dict(unique_values)
    values.update(extra_values)
    existing = (
        select(text("1"))
        .select_from(table)
        .where(and_(*[column == value for column, value in unique_values.items()]))
        .with_for_update()
    )
    row = select(*[literal(value, column.type) for column, value in values.items()])
    return insert(table).from_select(list(values), row.where(~existing.exists()))
