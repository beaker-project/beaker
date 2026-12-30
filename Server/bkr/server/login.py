# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import re

from flask import make_response, redirect, render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.model import User
from bkr.server.util import absolute_url, url


@app.route("/login", methods=["GET", "POST"], strict_slashes=False)
def login_page():
    forward_url = request.values.get("forward_url", "")
    if not re.match("^/[a-zA-Z0-9]", forward_url):
        forward_url = url("/")
    # If the container is doing authentication for us, we might have
    # already been authenticated through REMOTE_USER.
    if not identity.current.anonymous:
        return redirect(forward_url)
    message = "Please log in."
    if request.method == "POST":
        user = User.by_user_name(request.values.get("user_name", ""))
        if (
            user is not None
            and user.can_log_in()
            and user.check_password(request.values.get("password"))
        ):
            identity.set_authentication(user)
            return redirect(forward_url)
        message = (
            "The credentials you supplied were not correct or "
            "did not grant access to this resource."
        )
    return make_response(
        render_template(
            "login.html",
            message=message,
            action="",
            forward_url=forward_url,
        ),
        403,
    )


@app.route("/logout", methods=["GET", "POST"], strict_slashes=False)
def logout_page():
    identity.clear_authentication()
    return redirect(absolute_url("/"))


@app.route("/forbidden", methods=["GET"], strict_slashes=False)
def forbidden_page():
    return make_response(
        render_template(
            "forbidden.html",
            reason=request.args.get("reason"),
        ),
        403,
    )
