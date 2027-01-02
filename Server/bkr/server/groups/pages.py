# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import redirect as flask_redirect
from flask import render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import NotFound404, auth_required, convert_internal_errors, html_page
from bkr.server.groups.api import get_group_by_name, to_list_response, to_response
from bkr.server.groups.repository import GroupRepository
from bkr.server.groups.schemas import GroupListQuery
from bkr.server.model import Group
from bkr.server.util import absolute_url


@html_page(app, "get_groups")
@pages.validate()
def groups_page(query: GroupListQuery):
    """Return the page with the list of groups."""
    user = identity.current.user
    query = query.with_default_page_size(20)
    page = GroupRepository(session).list(query)
    if user:
        grid_add_view_type = "GroupCreateModal"
        grid_add_view_options = {
            "can_create_ldap": Group.can_create_ldap(user),
        }
    else:
        grid_add_view_type = "null"
        grid_add_view_options = {}
    return render_template(
        "backgrid.html",
        title="Groups",
        grid_collection_type="Groups",
        grid_collection_data=to_list_response(page, query, user).model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="GroupsView",
        grid_add_label="Create",
        grid_add_view_type=grid_add_view_type,
        grid_add_view_options=grid_add_view_options,
    )


@html_page(app, "get_group")
def group_page(group_name):
    """Return the page of one group."""
    group = get_group_by_name(group_name)
    return render_template(
        "group.html",
        title=group.group_name,
        group=group,
        group_data=to_response(group, identity.current.user).model_dump(mode="json"),
    )


@app.route("/groups/mine", methods=["GET"])
@auth_required
def groups_mine():
    """
    Redirect for compatibility.
    """
    return flask_redirect(
        absolute_url("/groups/", q="member.user_name:%s" % identity.current.user.user_name)
    )


# To support the old urls that look like groups/edit?group_id=13 or
# groups/edit?group_name=abc
@app.route("/groups/edit", methods=["GET"])
def get_group_by_id_or_name():
    """
    Created for backwards compatibility. Will redirect to /groups/<group_name>.

    :queryparam group_id: Group's id.
    :queryparam group_name: Group's name.
    """
    if "group_id" in request.args:
        with convert_internal_errors():
            group = Group.by_id(request.args["group_id"])
    elif "group_name" in request.args:
        group = get_group_by_name(request.args["group_name"])
    else:
        raise NotFound404
    return flask_redirect(absolute_url(group.href))
