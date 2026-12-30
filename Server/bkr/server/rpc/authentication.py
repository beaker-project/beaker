# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.authentication import OAUTH2_CLIENT_ID, OAUTH2_CLIENT_SECRET, OAUTH2_TOKEN_INFO_URL
from bkr.server.config import get
from bkr.server.kerberos_auth import KerberosLoginError, get_kerberos_user_name
from bkr.server.model import User
from bkr.server.rpc import expose, register


class LoginException(BX):
    pass


@register("auth")
class Auth:
    # For XMLRPC methods in this class.
    exposed = True

    @expose
    @identity.require(identity.not_anonymous())
    def who_am_i(self):
        """
        Returns an XML-RPC structure (dict) with information about the
        currently logged in user.
        Provided for testing purposes.

        .. versionadded:: 0.6.0
        .. versionchanged:: 0.6.1
           Formerly returned only the username.
        .. versionchanged:: 1.0
           Also return the email address of user.
        """
        retval = {
            "username": identity.current.user.user_name,
            "email_address": identity.current.user.email_address,
        }
        if identity.current.proxied_by_user is not None:
            retval["proxied_by_username"] = identity.current.proxied_by_user.user_name
        return retval

    @expose
    def renew_session(self, *args, **kw):
        """
        Renew session, here to support the login method
        that was migrated from kobo.
        """
        if identity.current.anonymous:
            return True
        return False

    @expose
    def login_password(self, username, password, proxy_user=None):
        """
        Authenticates the current session using the given username and password.
        The caller may act as a proxy on behalf of another user by passing the
        *proxy_user* argument. This requires that the caller has 'proxy_auth'
        permission.
        :param proxy_user: username on whose behalf the caller is proxying
        :type proxy_user: string or None
        """
        user = User.by_user_name(username)
        if user is None:
            raise LoginException("Invalid username or password")
        if not user.can_log_in():
            raise LoginException("Invalid username or password")
        if not user.check_password(password):
            raise LoginException("Invalid username or password")
        if proxy_user:
            if not user.has_permission("proxy_auth"):
                raise LoginException("%s does not have proxy_auth permission" % user.user_name)
            proxied_user = User.by_user_name(proxy_user)
            if proxied_user is None:
                raise LoginException("Proxy user %s does not exist" % proxy_user)
            identity.set_authentication(proxied_user, proxied_by=user)
        else:
            identity.set_authentication(user)
        return user.user_name

    @expose
    def login_oauth2(self, access_token, proxy_user=None):
        """
        Authenticates the current session using OAuth2.
        The caller may act as a proxy on behalf of another user by passing the
        *proxy_user* argument. This requires that the caller has 'proxy_auth'
        permission.
        :param access_token: The OAuth2 access token
        :type access_token: string
        :param proxy_user: username on whose behalf the caller is proxying
        :type proxy_user: string or None
        """
        token_info_resp = requests.post(
            OAUTH2_TOKEN_INFO_URL,
            timeout=get("identity.soldapprovider.timeout"),
            data={
                "client_id": OAUTH2_CLIENT_ID,
                "client_secret": OAUTH2_CLIENT_SECRET,
                "token": access_token,
            },
        )
        token_info_resp.raise_for_status()
        token_info = token_info_resp.json()

        if not token_info["active"]:
            raise LoginException("Invalid token")

        if "https://beaker-project.org/oidc/scope" not in token_info.get("scope", "").split(" "):
            raise LoginException("Token missing required scope")

        username = token_info.get("sub")
        if not username:
            raise LoginException("Token missing subject")

        user = User.by_user_name(username)
        if user is None:
            raise LoginException("Invalid username")
        if not user.can_log_in():
            raise LoginException("Invalid username")
        if proxy_user:
            if not user.has_permission("proxy_auth"):
                raise LoginException("%s does not have proxy_auth permission" % user.user_name)
            proxied_user = User.by_user_name(proxy_user)
            if proxied_user is None:
                raise LoginException("Proxy user %s does not exist" % proxy_user)
            identity.set_authentication(proxied_user, proxied_by=user)
        else:
            identity.set_authentication(user)
        return username

    @expose
    def login_krbV(self, krb_request, proxy_user=None):
        """
        Authenticates the current session using Kerberos.
        The caller may act as a proxy on behalf of another user by passing the
        *proxy_user* argument. This requires that the caller has 'proxy_auth'
        permission.
        :param krb_request: GSSAPI token for the Kerberos mechanism, as produced
        by :c:func:`gss_init_sec_context` without mutual authentication
        :type krb_request: base64-encoded string
        :param proxy_user: username on whose behalf the caller is proxying
        :type proxy_user: string or None
        This method is also available under the alias :meth:`auth.login_krbv`,
        for compatibility with `Kobo`_.
        """
        try:
            username = get_kerberos_user_name(krb_request)
        except KerberosLoginError as e:
            raise LoginException("Kerberos login failed: %s" % e)
        user = User.by_user_name(username)
        if user is None:
            raise LoginException("Invalid username")
        if not user.can_log_in():
            raise LoginException("Invalid username")
        if proxy_user:
            if not user.has_permission("proxy_auth"):
                raise LoginException("%s does not have proxy_auth permission" % user.user_name)
            proxied_user = User.by_user_name(proxy_user)
            if proxied_user is None:
                raise LoginException("Proxy user %s does not exist" % proxy_user)
            identity.set_authentication(proxied_user, proxied_by=user)
        else:
            identity.set_authentication(user)
        return username

    # Alias kerberos login
    login_krbv = login_krbV

    @expose
    def logout(self, *args):
        """
        Invalidates the current session.
        """
        identity.clear_authentication()
        return True
