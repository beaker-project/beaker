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
        date = datetime.datetime.strptime(value, '%Y-%m-%d')
    except ValueError:
        return value
    return (date + datetime.timedelta(days=days)).strftime('%Y-%m-%d')


def _quote(value):
    if re.match(r'[\w*./@-]+$', value, re.UNICODE):
        return value
    return u'"%s"' % re.sub(r'[\'"]', '*', value)


def search_term(field, operation, value):
    """Return the search term which matches the same as a row of the search form."""
    value = value.strip()
    if not value:
        return (u'%s:*' if operation in ('is not', 'contains') else u'-%s:*') % field
    if operation == 'is':
        return u'%s:%s' % (field, _quote(value))
    if operation == 'is not':
        return u'-%s:%s' % (field, _quote(value))
    if operation == 'contains':
        return u'%s:%s' % (field, _quote(u'*%s*' % value))
    if operation == 'less than':
        return u'%s:[* TO %s}' % (field, value)
    if operation == 'greater than':
        return u'%s:{%s TO *]' % (field, value)
    if operation == 'before':
        return u'%s:[* TO %s]' % (field, _move_date(value, -1))
    if operation == 'after':
        return u'%s:[%s TO *]' % (field, _move_date(value, 1))
    return None


def redirect_to_search(terms, **params):
    """Redirect to the current page with the given search terms."""
    return redirect(absolute_url(
        strip_webpath(request.path), q=u' '.join(term for term in terms if term), **params))
