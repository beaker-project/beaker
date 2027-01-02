# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.common.auth.base import AuthenticationError, AuthStrategy
from bkr.common.auth.oauth2 import OAuth2Auth
from bkr.common.auth.password import PasswordAuth
from bkr.common.pyconfig import ImproperlyConfigured, PyConfigParser

__all__ = ["AuthStrategy", "AuthenticationError", "get_strategy"]


def get_strategy(conf: PyConfigParser) -> AuthStrategy | None:
    """Return the strategy for AUTH_METHOD, or None when no login is wanted."""
    match conf["AUTH_METHOD"]:
        case None | "" | "none":
            return None
        case "password":
            return PasswordAuth(conf)
        case "oauth2":
            return OAuth2Auth(conf)
        case "krbv":
            return _create_kerberos_auth(conf)
        case unknown:
            raise ImproperlyConfigured(f"Unknown authentication method: {unknown}")


def _create_kerberos_auth(conf: PyConfigParser) -> AuthStrategy:
    try:
        from bkr.common.auth.kerberos import KerberosAuth
    except ModuleNotFoundError as e:
        if e.name != "gssapi":
            raise
        raise ImproperlyConfigured(
            "Kerberos login needs gssapi, install beaker-client[kerberos] or python3-gssapi"
        ) from e
    return KerberosAuth(conf)
