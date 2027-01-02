# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import redirect, render_template, request

from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.executed_tasks import queries
from bkr.server.executed_tasks.api import to_list_response
from bkr.server.executed_tasks.schemas import ExecutedTaskListQuery
from bkr.server.flask_util import html_page
from bkr.server.model import Arch, OSMajor, System
from bkr.server.search_redirects import redirect_to_search, search_term
from bkr.server.util import absolute_url, url

_SEARCH_FORM_FIELDS = {
    "distro": ("distro", "contains"),
    "recipe_id": ("recipe_id", "is"),
    "result": ("result", "is"),
    "status": ("status", "is"),
    "system": ("system", "contains"),
    "task": ("name", "is"),
    "version": ("version", "is"),
    "whiteboard": ("whiteboard", "is"),
}
_SEARCH_FORM_LOOKUPS = {
    "arch_id": ("arch", Arch.id, Arch.arch),
    "osmajor_id": ("osmajor", OSMajor.id, OSMajor.osmajor),
    "system_id": ("system", System.id, System.fqdn),
}
_OLD_PARAMETERS = {*_SEARCH_FORM_FIELDS, *_SEARCH_FORM_LOOKUPS, "is_failed"}


def _executed_tasks_search_form_terms():
    terms = [
        search_term(field, operation, request.args[name])
        for name, (field, operation) in _SEARCH_FORM_FIELDS.items()
        if request.args.get(name)
    ]
    for name, (field, id_column, name_column) in _SEARCH_FORM_LOOKUPS.items():
        value = request.args.get(name, type=int)
        if value:
            found = session.query(name_column).filter(id_column == value).scalar()
            terms.append(search_term(field, "is", found or request.args[name]))
    if request.args.get("is_failed"):
        terms.extend(
            search_term("result", "is not", result) for result in ("New", "Pass", "None", "Skip")
        )
    return sorted(terms)


def _get_id_filters() -> dict[str, str]:
    filters = {
        name: ",".join(value for value in request.args.getlist(name) if value)
        for name in ("distro_id", "distro_tree_id", "job_id", "recipe_task_id", "task_id")
    }
    return {name: ids for name, ids in filters.items() if ids}


@html_page(app, "get_executed_tasks")
def executed_tasks_page():
    """Return the page with the list of executed tasks."""
    terms = _executed_tasks_search_form_terms()
    if terms:
        return redirect_to_search(terms, **_get_id_filters())
    if not _OLD_PARAMETERS.isdisjoint(request.args):
        others = {
            name: values
            for name, values in request.args.to_dict(flat=False).items()
            if name not in _OLD_PARAMETERS
        }
        return redirect(absolute_url("/tasks/executed", others))
    return _render_executed_tasks_page()


@pages.validate()
def _render_executed_tasks_page(query: ExecutedTaskListQuery):
    query = query.with_default_page_size(20)
    page = queries.list_all(session, query)
    return render_template(
        "backgrid.html",
        title="Executed Tasks",
        grid_collection_type="ExecutedTasks",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/tasks/executed", **_get_id_filters()),
        grid_view_type="ExecutedTasksView",
    )
