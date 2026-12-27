# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Kerberos login for API clients.

Clients send a GSSAPI token for the principal in identity.krb_auth_principal.
"""

import base64
import logging

import gssapi

from bkr.common.helpers import ensure_text
from bkr.server import config

log = logging.getLogger(__name__)


class KerberosLoginError(ValueError):
    pass


def _accept_token(token, principal, keytab):
    try:
        credentials = gssapi.Credentials(
            name=gssapi.Name(principal, gssapi.NameType.kerberos_principal),
            mechs=[gssapi.MechType.kerberos],
            store={'keytab': keytab} if keytab else None,
            usage='accept')
        result = gssapi.raw.accept_sec_context(token, acceptor_creds=credentials)
        if result.more_steps:
            raise KerberosLoginError('unsupported Kerberos request, '
                                     'upgrade the client to a newer version')
        return str(gssapi.Name(result.initiator_name))
    except gssapi.raw.GSSError as e:
        raise KerberosLoginError(str(e))


def get_kerberos_user_name(krb_request):
    """Return the user name, without realm, from a Kerberos login request."""
    principal = config.get('identity.krb_auth_principal')
    if not principal:
        raise KerberosLoginError('Kerberos login is not configured on this server')
    try:
        token = base64.b64decode(krb_request)
    except (TypeError, ValueError):
        raise KerberosLoginError('Kerberos request is not valid base64')
    if not token:
        raise KerberosLoginError('Kerberos request is empty')
    client = _accept_token(token, principal,
                           config.get('identity.krb_auth_keytab'))
    log.debug('Accepted Kerberos login of %s', client)
    return ensure_text(client).split(u'@')[0]
