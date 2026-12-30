
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from sqlalchemy.sql import Insert, crud, select, and_, not_, exists
from sqlalchemy.sql import text as sqltext
from sqlalchemy.ext import compiler
from sqlalchemy.dialects.mysql.base import MySQLDialect


class ConditionalInsert(Insert):

    inherit_cache = False

    def __init__(self, table, unique_values, extra_values=()):
        """
        An INSERT statement which will atomically insert a row with the given 
        values if one does not exist, or otherwise do nothing. extra_values are 
        values which do not participate in the unique identity of the row.

        unique_values and extra_values are dicts of (column -> scalar).
        """
        values = dict(unique_values)
        values.update(extra_values)
        super().__init__(table, values)
        self.unique_condition = and_(*[col == value
                for col, value in unique_values.items()])

@compiler.compiles(ConditionalInsert)
def visit_conditional_insert(element, compiler, **kwargs):
    # magic copied from sqlalchemy.sql.compiler.SQLCompiler.visit_insert
    compiler.isinsert = True
    compile_state = element._compile_state_factory(element, compiler)
    if not compiler.compile_state:
        compiler.compile_state = compile_state
    if not compiler.dml_compile_state:
        compiler.dml_compile_state = compile_state
    colparams = crud._get_crud_params(compiler, element, compile_state)
    text = 'INSERT INTO %s' % compiler.process(element.table, asfrom=True)
    text += ' (%s)\n' % ', '.join(compiler.preparer.format_column(c[0])
            for c in colparams)
    # Each crud param is a (column, expr, value) tuple.
    text += 'SELECT %s\n' % ', '.join(c[-1] for c in colparams)
    text += compiler.default_from()
    # default_from() returns '' for MySQL but that's wrong, MySQL requires
    # FROM DUAL if there is a following WHERE clause.
    if isinstance(compiler.dialect, MySQLDialect):
        text += 'FROM DUAL\n'
    # We need FOR UPDATE in the inner SELECT for MySQL, to ensure we acquire an
    # exclusive lock immediately, instead of acquiring a shared lock and then
    # subsequently upgrading it to an exclusive lock, which is subject to
    # deadlocks if another transaction is doing the same thing.
    inner_select = select(sqltext('1')).select_from(element.table)\
            .where(element.unique_condition).with_for_update()
    nonexistence_clause = not_(exists(inner_select))
    text += 'WHERE ' + compiler.process(nonexistence_clause)
    return text
