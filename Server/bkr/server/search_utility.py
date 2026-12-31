# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import decimal
import re

import sqlalchemy
import sqlalchemy.types
from sqlalchemy import and_, not_, or_
from sqlalchemy.sql.expression import false, true


def _lucene_coerce_for_column(column, term):
    if isinstance(column.type, sqlalchemy.types.Boolean):
        # Solr stores boolean fields as "true"/"false" so let's follow that
        if term.lower() == "true":
            return True
        if term.lower() == "false":
            return False
        raise ValueError()
    if isinstance(column.type, sqlalchemy.types.Integer):
        return int(term)
    if isinstance(column.type, sqlalchemy.types.Numeric):
        try:
            return decimal.Decimal(term)
        except decimal.InvalidOperation:
            raise ValueError()
    elif isinstance(column.type, sqlalchemy.types.DateTime):
        return datetime.datetime.strptime(term, "%Y-%m-%d")
    else:  # treat everything else as a string
        return term


def _is_text(column):
    return isinstance(column.type, sqlalchemy.types.String) and not isinstance(
        column.type, sqlalchemy.types.Enum
    )


class _LuceneTermQuery:
    def __init__(self, text):
        self.text = text

    def apply(self, column):
        if self.text == "*":
            if _is_text(column):
                return column != ""
            return column != None
        try:
            value = _lucene_coerce_for_column(column, self.text)
        except ValueError:
            return false()
        if isinstance(column.type, sqlalchemy.types.DateTime):
            # date searches are implicitly a range across one day
            return and_(column >= value, column <= value.replace(hour=23, minute=59, second=59))
        if isinstance(column.type, sqlalchemy.types.String) and "*" in value:
            return column.like(value.replace("*", "%"))
        return column == value


class _LucenePartialQuery:
    def __init__(self, text):
        self.text = text

    def apply(self, column):
        return column.contains(self.text, autoescape=True)


class _LuceneRangeQuery:
    def __init__(self, start, end, start_inclusive, end_inclusive):
        self.start = start
        self.end = end
        self.start_inclusive = start_inclusive
        self.end_inclusive = end_inclusive

    def apply(self, column):
        if self.start == "*":
            start_clause = true()
        else:
            try:
                start_value = _lucene_coerce_for_column(column, self.start)
            except ValueError:
                start_clause = false()
            else:
                if self.start_inclusive:
                    start_clause = column >= start_value
                else:
                    start_clause = column > start_value
        if self.end == "*":
            end_clause = true()
        else:
            try:
                end_value = _lucene_coerce_for_column(column, self.end)
            except ValueError:
                end_clause = false()
            else:
                if isinstance(end_value, datetime.datetime):
                    end_value = end_value.replace(hour=23, minute=59, second=59)
                if self.end_inclusive:
                    end_clause = column <= end_value
                else:
                    end_clause = column < end_value
        return and_(start_clause, end_clause)


def _apply_lucene_query(lucene_query, chain):
    if not isinstance(chain, tuple):
        return lucene_query.apply(chain)
    if len(chain) == 1:
        return lucene_query.apply(chain[0])
    return chain[0].any(_apply_lucene_query(lucene_query, chain[1:]))


def _negate_lucene_query(lucene_query, chain):
    """Return a clause for the rows which don't match, including empty values."""
    clause = not_(_apply_lucene_query(lucene_query, chain))
    if isinstance(chain, tuple):
        return clause
    return or_(clause, chain == None)


_lucene_query_pattern = re.compile(
    r"""
    (?P<negation>-)?
    (?:(?P<field>[^'"\s]+):)?
    (?:['"](?P<quoted_term>[^'"]*)['"]
    |  (?P<range_term>[\[{] \s* (?P<range_start>[^\]}]*) \s+ TO \s+ (?P<range_end>[^\]}]*) \s* [\]}])
    |  (?P<malformed_range>[\[{] [^\]}]* [\]}])
    |  (?P<term>\S+)
    )""",
    re.VERBOSE,
)


def _match_default_columns(lucene_query, default_columns, partial_columns):
    """Return the queries and columns which match a term without a field name."""
    matches = [(lucene_query, column) for column in default_columns]
    is_term = isinstance(lucene_query, _LuceneTermQuery)
    if is_term and lucene_query.text and "*" not in lucene_query.text:
        partial_query = _LucenePartialQuery(lucene_query.text)
        matches.extend((partial_query, column) for column in partial_columns)
    return matches


def lucene_to_sqlalchemy(querystring, search_columns, default_columns, partial_columns=()):
    """
    Parses the given *querystring* using a Lucene-like syntax and converts it
    to a SQLAlchemy filter clause.

    http://lucene.apache.org/core/3_6_0/queryparsersyntax.html

    The *search_columns* parameter is a dict of field names from the query
    string mapped to column definitions. A column definition can be either:

        * A regular SQLAlchemy column or column property (or any other
          compatible construct). For example, User.user_name. This is used for
          columns which are selected directly by the query or in a one-to-one
          join which is applied to the query, for example
          System.query.join(System.user).

        * A tuple making a chain of relationships ending in a single column:
            (relationship_1, ..., relationship_N, column)
          For example, (Group.users, User.user_name). This is used for
          one-to-many relationships which must be filtered using .any() to
          produce an EXISTS clause.

    The *default_columns* parameter is a list of column definitions (as above)
    which will be used for matching terms in the query string which don't have
    an explicit field name.

    The *partial_columns* parameter is a list of text columns which match terms
    without an explicit field name when the term is any part of the value. Terms
    with a wildcard are matched only against the *default_columns*.

    Maybe one day we will be using Lucene/Solr for real...
    """
    # This only understands the subset of Lucene syntax used by the search
    # bar. In particular, grouping using parentheses is not supported.
    # We should probably use a proper parser instead of a hacky regexp.
    clauses = []
    for match in _lucene_query_pattern.finditer(querystring):
        if match.group("range_term") is not None:
            start = match.group("range_start")
            end = match.group("range_end")
            start_inclusive = match.group("range_term").startswith("[")
            end_inclusive = match.group("range_term").endswith("]")
            lucene_query = _LuceneRangeQuery(start, end, start_inclusive, end_inclusive)
        elif match.group("malformed_range") is not None:
            lucene_query = _LuceneTermQuery(match.group("malformed_range"))
        elif match.group("quoted_term") is not None:
            lucene_query = _LuceneTermQuery(match.group("quoted_term"))
        else:
            lucene_query = _LuceneTermQuery(match.group("term"))
        if match.group("field") is None:
            matches = _match_default_columns(lucene_query, default_columns, partial_columns)
            if match.group("negation"):
                clause = and_(*[_negate_lucene_query(query, column) for query, column in matches])
            else:
                clause = or_(*[_apply_lucene_query(query, column) for query, column in matches])
        elif match.group("field") in search_columns:
            column = search_columns[match.group("field")]
            if match.group("negation"):
                clause = _negate_lucene_query(lucene_query, column)
            else:
                clause = _apply_lucene_query(lucene_query, column)
        else:
            clause = true() if match.group("negation") else false()
        clauses.append(clause)
    return and_(*clauses)
