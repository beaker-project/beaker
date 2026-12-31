# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
Redirects from links made by the search form to the same search in the search box.
"""

import datetime
import re

from flask import redirect, request

from bkr.server.util import absolute_url, strip_webpath


def _move_date(value, days):
    try:
        date = datetime.datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return value
    return (date + datetime.timedelta(days=days)).strftime("%Y-%m-%d")


def _quote(value):
    if re.match(r"[\w*./@-]+$", value, re.UNICODE):
        return value
    return '"%s"' % re.sub(r'[\'"]', "*", value)


def search_term(field, operation, value):
    """Return the search term which matches the same as a row of the search form."""
    value = value.strip()
    if not value:
        return ("%s:*" if operation in ("is not", "contains") else "-%s:*") % field
    if operation == "is":
        return "%s:%s" % (field, _quote(value))
    if operation == "is not":
        return "-%s:%s" % (field, _quote(value))
    if operation == "contains":
        return "%s:%s" % (field, _quote("*%s*" % value))
    if operation == "less than":
        return "%s:[* TO %s}" % (field, value)
    if operation == "greater than":
        return "%s:{%s TO *]" % (field, value)
    if operation == "before":
        return "%s:[* TO %s]" % (field, _move_date(value, -1))
    if operation == "after":
        return "%s:[%s TO *]" % (field, _move_date(value, 1))
    return None


def indexed_searches(args, prefix):
    """Return the rows of the search form, sent as arguments like prefix-0.table."""
    searches = {}
    for key, value in args.items():
        match = re.fullmatch(r"%s-(\d+)\.(\w+)" % re.escape(prefix), key)
        if match:
            searches.setdefault(int(match.group(1)), {})[match.group(2)] = value
    return [search for _, search in sorted(searches.items())]


def redirect_to_search(terms, **params):
    """Redirect to the current page with the given search terms."""
    return redirect(
        absolute_url(
            strip_webpath(request.path), q=" ".join(term for term in terms if term), **params
        )
    )
