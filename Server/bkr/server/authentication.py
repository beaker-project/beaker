# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

import requests
from flask import request
from flask import jsonify

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import auth_required, read_json_request
from bkr.server.flask_util import Unauthorised401
from bkr.server.kerberos_auth import KerberosLoginError, get_kerberos_user_name
from bkr.server.model import User


log = logging.getLogger(__name__)

OAUTH2_TOKEN_INFO_URL = app.config.get("identity.oauth2_token_info_url")
OAUTH2_CLIENT_ID = app.config.get("identity.oauth2_client_id")
OAUTH2_CLIENT_SECRET = app.config.get("identity.oauth2_client_secret")


@app.route("/auth/login_password", methods=["POST"])
def login_password():
    """
    Authenticates the current session using the given username and password.

    The caller may act as a proxy on behalf of another user by passing the
    *proxy_user* key. This requires that the caller has 'proxy_auth'
    permission.
    The request body must be a JSON object containing username and password.
    Proxy_user is optional.

    :jsonparam string username: Username
    :jsonparam string password: Password
    :jsonparam string proxy_user: Username on whose behalf the caller is proxying

    """

    payload = read_json_request(request)
    username = payload.get("username")
    password = payload.get("password")
    proxy_user = payload.get("proxy_user")

    user = User.by_user_name(username)
    if user is None:
        raise Unauthorised401("Invalid username or password")
    if not user.can_log_in():
        raise Unauthorised401("Invalid username or password")

    if not user.check_password(password):
        raise Unauthorised401("Invalid username or password")
    if proxy_user:
        if not user.has_permission("proxy_auth"):
            raise Unauthorised401("%s does not have proxy_auth permission" % user.user_name)
        proxied_user = User.by_user_name(proxy_user)
        if proxied_user is None:
            raise Unauthorised401("Proxy user %s does not exist" % proxy_user)
        identity.set_authentication(proxied_user, proxied_by=user)
    else:
        identity.set_authentication(user)
    return jsonify({"username": user.user_name})


@app.route("/auth/login_krbv", methods=["POST"])
def login_krbv():
    """
    Authenticates the current session using Kerberos.
    The caller may act as a proxy on behalf of another user by passing the
    *proxy_user* key. This requires that the caller has 'proxy_auth'
    permission. The request body must be a JSON object containing krb_request.
    Proxy_user is optional.

    :jsonparam base64-encoded-string krb_request: GSSAPI token for the
        Kerberos mechanism, as produced by :c:func:`gss_init_sec_context`
        without mutual authentication
    :jsonparam string proxy_user: Username on whose behalf the caller is proxying
    """
    payload = read_json_request(request)
    proxy_user = payload.get("proxy_user")

    try:
        username = get_kerberos_user_name(payload.get("krb_request"))
    except KerberosLoginError as e:
        raise Unauthorised401("Kerberos login failed: %s" % e)
    user = User.by_user_name(username)
    if user is None:
        raise Unauthorised401("Invalid username")
    if not user.can_log_in():
        raise Unauthorised401("Invalid username")
    if proxy_user:
        if not user.has_permission("proxy_auth"):
            raise Unauthorised401("%s does not have proxy_auth permission" % user.user_name)
        proxied_user = User.by_user_name(proxy_user)
        if proxied_user is None:
            raise Unauthorised401("Proxy user %s does not exist" % proxy_user)
        identity.set_authentication(proxied_user, proxied_by=user)
    else:
        identity.set_authentication(user)
    return jsonify({"username": user.user_name})


@app.route("/auth/login_oauth2", methods=["POST"])
def login_oauth2():
    """
    Authenticates the current session using OAuth2.

    The caller may act as a proxy on behalf of another user by passing the
    *proxy_user* key. This requires that the caller has 'proxy_auth'
    permission.
    The request body must be a JSON object containing access_token.
    Proxy_user is optional.

    :jsonparam string access_token: The OAuth2 access token
    :jsonparam string proxy_user: Username on whose behalf the caller is proxying

    """

    payload = read_json_request(request)
    access_token = payload.get("access_token")
    proxy_user = payload.get("proxy_user")

    token_info_resp = requests.post(
        OAUTH2_TOKEN_INFO_URL,
        timeout=app.config.get("identity.soldapprovider.timeout"),
        data={
            "client_id": OAUTH2_CLIENT_ID,
            "client_secret": OAUTH2_CLIENT_SECRET,
            "token": access_token,
        },
    )
    token_info_resp.raise_for_status()
    token_info = token_info_resp.json()

    if not token_info["active"]:
        raise Unauthorised401("Invalid token")

    if not "https://beaker-project.org/oidc/scope" in token_info.get("scope", "").split(" "):
        raise Unauthorised401("Token missing required scope")

    username = token_info.get("sub")
    if not username:
        raise Unauthorised401("Token missing subject")

    user = User.by_user_name(username)
    if user is None:
        raise Unauthorised401("Invalid username")
    if not user.can_log_in():
        raise Unauthorised401("Invalid username")
    if proxy_user:
        if not user.has_permission("proxy_auth"):
            raise Unauthorised401("%s does not have proxy_auth permission" % user.user_name)
        proxied_user = User.by_user_name(proxy_user)
        if proxied_user is None:
            raise Unauthorised401("Proxy user %s does not exist" % proxy_user)
        identity.set_authentication(proxied_user, proxied_by=user)
    else:
        identity.set_authentication(user)
    return jsonify({"username": user.user_name})


@app.route("/auth/logout", methods=["POST"])
def logout():
    """
    Invalidates the current session.
    """
    identity.clear_authentication()
    return jsonify({"message": True})


@app.route("/auth/whoami", methods=["GET"])
@auth_required
def who_am_i():
    """
    Returns an JSON with information about the
    currently logged in user.
    Provided for testing purposes.

    """
    retval = {
        "username": identity.current.user.user_name,
        "email_address": identity.current.user.email_address,
    }
    if identity.current.proxied_by_user is not None:
        retval["proxied_by_username"] = identity.current.proxied_by_user.user_name
    return jsonify(retval)
