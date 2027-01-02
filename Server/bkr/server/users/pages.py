# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import redirect as flask_redirect
from flask import render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.configuration import queries as configuration_queries
from bkr.server.configuration import service as configuration
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import NotFound404, auth_required, html_page
from bkr.server.model import User
from bkr.server.users.api import get_user_by_name, to_details_response, to_list_response
from bkr.server.users.repository import UserRepository
from bkr.server.users.schemas import UserListQuery
from bkr.server.util import absolute_url


@html_page(app, "get_users")
@auth_required
@pages.validate()
def users_page(query: UserListQuery):
    query = query.with_default_page_size(20)
    page = UserRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Users",
        grid_collection_type="Users",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="UsersView",
        grid_add_label="Create",
        grid_add_view_type="UserCreateModal" if identity.current.user.is_admin() else "null",
    )


@html_page(app, "get_user")
@auth_required
def user_page(username):
    user = get_user_by_name(username)
    return render_template(
        "user_edit_form.html",
        attributes=to_details_response(user, identity.current.user).model_dump(mode="json"),
        user_url=user.href,
    )


# For backwards compatibility with old TurboGears URLs.
@app.route("/users/edit", methods=["GET"])
def user_by_id():
    if "id" in request.args:
        user = User.by_id(request.args["id"])
        if user is not None:
            return flask_redirect(absolute_url(user.href))
    raise NotFound404


@app.route("/prefs/", methods=["GET"])
@auth_required
def prefs():
    user = identity.current.user
    attributes = to_details_response(user, user).model_dump(mode="json")
    # Show all future root passwords, and the previous five
    rootpw_values = configuration_queries.list_recent_values(session, "root_password", previous=5)
    return render_template(
        "prefs.html",
        user=user,
        attributes=attributes,
        default_root_password=configuration.get_current_value(session, "root_password"),
        default_root_passwords=[
            {"value": item.value, "valid_from": item.valid_from} for item in rootpw_values
        ],
    )
