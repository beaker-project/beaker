# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
Utilities to help with Flask based web interfaces
"""

import contextlib
import functools
import json
import logging
from collections.abc import Callable, Mapping, Sequence

from flask import Flask, redirect, request
from flask.typing import ResponseReturnValue
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm.exc import NoResultFound
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Response

from bkr.common.helpers import ensure_str
from bkr.server import identity
from bkr.server.bexceptions import (
    BX,
    DatabaseLookupError,
    InsufficientSystemPermissions,
    StaleTaskStatusException,
)
from bkr.server.core.errors import ConflictError, DomainError, ForbiddenError, NotFoundError
from bkr.server.database import get_error_message, is_duplicate_error, is_referenced_error, session
from bkr.server.search_utility import lucene_to_sqlalchemy
from bkr.server.util import absolute_url, strip_webpath

log = logging.getLogger(__name__)

type View = Callable[..., ResponseReturnValue]


# http://flask.pocoo.org/snippets/45/
def request_wants_json():
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return (
        best == "application/json"
        and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]
    )


def html_page(app: Flask, api_view: str) -> Callable[[View], View]:
    """Show the decorated page to browsers which open the URL of the API view."""

    def decorator(page: View) -> View:
        view = app.view_functions[api_view]

        @functools.wraps(view)
        def wrapper(*args, **kwargs) -> ResponseReturnValue:
            if request_wants_json():
                return app.ensure_sync(view)(*args, **kwargs)
            return page(*args, **kwargs)

        app.view_functions[api_view] = wrapper
        return page

    return decorator


class PaginationRequiredException(HTTPException):
    code = 302


def json_collection(
    query,
    columns=None,
    extra_sort_columns=None,
    max_page_size=500,
    default_page_size=20,
    force_paging_for_count=500,
    skip_count=False,
    partial_columns=(),
    id_query=None,
):
    """
    Helper function for Flask request handlers which want to return
    a collection of resources as JSON.

    The return value is a Python dict suitable for serialization into JSON, in
    a format corresponding to Beaker's API for "pageable JSON collections"
    (defined in documentation/server-api/http.rst). The caller can either
    return a JSON response directly by passing the return value to
    flask.jsonify(), or serialize it and embed it in an HTML response.

    Search terms without a field name must equal the whole value of one of the
    *columns*, or be any part of the value of one of the *partial_columns*.

    *id_query* returns only the ids of the rows in *query*, in the same order.
    Without a search or sort_by the page is read from it first, and then only
    the rows with those ids are loaded from *query*.
    """
    if columns is None:
        columns = {}
    if extra_sort_columns is None:
        extra_sort_columns = {}
    result = {}
    if request.args.get("q") and columns:
        query = query.filter(
            lucene_to_sqlalchemy(
                request.args["q"],
                search_columns=columns,
                default_columns=set(columns.values()),
                partial_columns=partial_columns,
            )
        )
        result["q"] = request.args["q"]
        id_query = None
    if not skip_count:
        total_count = (query if id_query is None else id_query).order_by(None).count()
        result["count"] = total_count
        force_paging = total_count > force_paging_for_count
    else:
        force_paging = True
    total_columns = columns.copy()
    total_columns.update(extra_sort_columns)
    if request.args.get("sort_by") in total_columns:
        result["sort_by"] = request.args["sort_by"]
        sort_columns = total_columns[request.args["sort_by"]]
        if not isinstance(sort_columns, tuple):
            sort_columns = (sort_columns,)
        sort_order = "desc" if request.args.get("order") == "desc" else "asc"
        result["order"] = sort_order
        query = query.order_by(None)
        id_query = None
        for sort_column in sort_columns:
            if sort_order == "desc":
                query = query.order_by(sort_column.desc())
            else:
                query = query.order_by(sort_column)
    with convert_internal_errors():
        if "page_size" in request.args:
            page_size = int(request.args["page_size"])
            page_size = min(page_size, max_page_size)
        elif not request_wants_json():
            # For the web UI, we always do paging even if the query params
            # didn't request it.
            page_size = default_page_size
        elif force_paging and request_wants_json():
            # If an API user didn't request paging but we are forcing it
            # because of the result size, then we redirect them to the URL with
            # a page_size= param added, as a way of indicating that they should
            # be using paging. There's no point doing this for the web UI though.
            if request.query_string:
                url = "%s?%s&page_size=%s" % (
                    request.path,
                    ensure_str(request.query_string),
                    default_page_size,
                )
            else:
                url = "%s?page_size=%s" % (request.path, default_page_size)
            # absolute_url() prepends webpath so strip it off first
            url = absolute_url(strip_webpath(url))
            raise PaginationRequiredException(response=redirect(url))
        elif force_paging:
            page_size = default_page_size
        else:
            page_size = None
        if page_size:
            page = int(request.args.get("page", 1))
            page_query = (query if id_query is None else id_query).limit(page_size)
            if page > 1:
                page_query = page_query.offset((page - 1) * page_size)
            if id_query is None:
                query = page_query
            else:
                id_column = id_query.column_descriptions[0]["expr"]
                query = query.filter(id_column.in_([row_id for (row_id,) in page_query]))
            result["page"] = page
            result["page_size"] = page_size
        result["entries"] = query.all()
        if page_size and len(result["entries"]) < page_size and "count" not in result:
            # Even if we're not counting rows for performance reason, we know
            # we have reached the end of the rows if we returned fewer than the
            # page size. In this case we can infer the total count and return
            # it to the client, so that they know they are at the last page.
            result["count"] = (page - 1) * page_size + len(result["entries"])
    return result


def delete_flash_cookie(response):
    response.delete_cookie("tg_flash")
    return response


class ProblemException(HTTPException):
    """An HTTP error whose description and field errors are shown to the user."""

    def __init__(
        self, description: str | None = None, errors: Sequence[Mapping[str, object]] = ()
    ) -> None:
        super().__init__(description)
        self.errors = errors

    def get_body(self, environ=None, scope=None):
        return self.description or ""

    def get_headers(self, environ=None, scope=None):
        return [("Content-Type", "text/plain; charset=UTF-8")]


def handle_http_exception(error: HTTPException) -> Response:
    """Return the error as application/problem+json (RFC 9457), except to a web browser."""
    response = error.get_response()
    accept = request.accept_mimetypes
    if error.response is not None or accept["text/html"] > accept["application/json"]:
        return response
    problem: dict[str, object] = {"title": error.name, "status": error.code}
    if error.description:
        problem["detail"] = error.description
    if isinstance(error, ProblemException) and error.errors:
        problem["errors"] = error.errors
    response.data = json.dumps(problem)
    response.content_type = "application/problem+json"
    return response


class BadRequest400(ProblemException):
    code = 400


class Unauthorised401(ProblemException):
    code = 401


class Forbidden403(ProblemException):
    code = 403

    def __init__(self, description: str) -> None:
        super().__init__("Insufficient permissions: %s" % description)


class NotFound404(ProblemException):
    code = 404


class MethodNotAllowed405(ProblemException):
    code = 405


class Conflict409(ProblemException):
    code = 409


class Gone410(ProblemException):
    code = 410


class UnsupportedMediaType415(ProblemException):
    """
    HTTP error response for when the *request* content type is not supported.
    Not the same as 406 Not Acceptable.
    """

    code = 415


class ServiceUnavailable503(ProblemException):
    code = 503


def handle_domain_error(error: DomainError) -> Response:
    """Return the HTTP error for a domain error, 400 for a broken rule."""
    session.rollback()
    if isinstance(error, ForbiddenError):
        return handle_http_exception(Forbidden403(str(error)))
    if isinstance(error, NotFoundError):
        return handle_http_exception(NotFound404(str(error)))
    if isinstance(error, ConflictError):
        return handle_http_exception(Conflict409(str(error)))
    return handle_http_exception(BadRequest400(str(error)))


def handle_integrity_error(error: IntegrityError) -> Response:
    """Return 409 for a duplicate and 400 for a deleted object which is still in use."""
    if is_referenced_error(error):
        log.exception("The database refused to delete a row which is in use")
        session.rollback()
        return handle_http_exception(BadRequest400("The object is still in use"))
    if not is_duplicate_error(error):
        raise error
    session.rollback()
    return handle_http_exception(
        Conflict409("The request conflicts with an object which already exists")
    )


def handle_data_error(error: DataError) -> Response:
    """Return 400 for a value which does not fit in its column."""
    log.exception("The database refused a value")
    session.rollback()
    return handle_http_exception(BadRequest400("Invalid value: %s" % get_error_message(error)))


@contextlib.contextmanager
def convert_internal_errors():
    """Context manager to convert Python exceptions to HTTP errors"""
    try:
        yield
    except InsufficientSystemPermissions as exc:
        raise Forbidden403(str(exc))
    except StaleTaskStatusException as exc:
        raise Conflict409(str(exc))
    except (BX, NoResultFound, ValueError, DatabaseLookupError) as exc:
        raise BadRequest400(str(exc))


def auth_required(f):
    """Decorator that reports a 401 error if the user is not logged in"""

    @functools.wraps(f)
    def wrapper(*args, **kwds):
        if not identity.current.user:
            if request.method in ["GET", "HEAD"] and not request_wants_json():
                forward_url = request.path
                if request.query_string:
                    forward_url += "?" + ensure_str(request.query_string)
                return redirect(absolute_url("/login", forward_url=forward_url))
            raise Unauthorised401("Authenticated user required")
        return f(*args, **kwds)

    return wrapper


def admin_auth_required(f):
    """Decorator that reports a 403 error if the user is not an admin"""

    @auth_required
    @functools.wraps(f)
    def wrapper(*args, **kwds):
        if not identity.current.user.is_admin():
            raise Forbidden403("You are not a member of the admin group")
        return f(*args, **kwds)

    return wrapper


def read_json_request(request):
    """Helper that throws a 400 error if the request has no JSON data"""
    data = request.json
    if not data:
        raise UnsupportedMediaType415("No JSON payload in request")
    return data


_stringbool_true_values = frozenset(["true", "t", "yes", "y", "on", "1"])
_stringbool_false_values = frozenset(["false", "f", "no", "n", "off", "0"])


def stringbool(value):
    """
    Conversion function for mapping strings like 'true' and 'false' to Python
    bools. Use this with request.args.get(). Conversion rules match the same
    ones used by the TurboGears StringBool validator.
    """
    if value.lower() in _stringbool_true_values:
        return True
    if value.lower() in _stringbool_false_values:
        return False
    raise ValueError("Value %r is not a valid boolean value" % value)
