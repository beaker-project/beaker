# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import base64
import tempfile
from urllib.parse import urlparse

import gssapi
import gssapi.exceptions
import requests

from bkr.common.auth.base import AuthenticationError, AuthStrategy
from bkr.common.auth.request import send_login

SERVER_NOT_FOUND = 2529638919
TICKET_EXPIRED = 2529638944
NO_CREDENTIAL_CACHE = 2529639107
EMPTY_CREDENTIAL_CACHE = 39756044

MESSAGES = {
    TICKET_EXPIRED: "Kerberos ticket expired (run kinit to obtain a new ticket)",
    NO_CREDENTIAL_CACHE: "No Kerberos credential cache file found (run kinit to create one)",
    EMPTY_CREDENTIAL_CACHE: "Kerberos credential cache is empty (run kinit to create one)",
}


class KerberosAuth(AuthStrategy):
    """Log in with a Kerberos ticket or KRB_KEYTAB, using gssapi."""

    def login(self, session: requests.Session) -> None:
        try:
            token = self._create_token()
        except gssapi.exceptions.GSSError as e:
            raise AuthenticationError(self._error_message(e)) from e
        send_login(
            session,
            f"{self._conf['HUB_URL']}/auth/login_krbv",
            {
                "krb_request": base64.b64encode(token or b"").decode("ascii"),
                "proxy_user": self._conf.get("PROXY_USER"),
            },
        )

    def _create_token(self) -> bytes | None:
        principal = self._conf.get("KRB_PRINCIPAL")
        name = gssapi.Name(principal, gssapi.NameType.kerberos_principal) if principal else None
        return gssapi.SecurityContext(
            name=gssapi.Name(self._server_principal()),
            creds=gssapi.Credentials(name=name, store=self._credential_store(), usage="initiate"),
            mech=gssapi.MechType.kerberos,
            flags=(
                gssapi.RequirementFlag.out_of_sequence_detection
                | gssapi.RequirementFlag.replay_detection
            ),
            usage="initiate",
        ).step()

    def _credential_store(self) -> dict[bytes | str, bytes | str] | None:
        """Return the keytab and cache to use, or None for the default cache.

        A keytab never uses the default cache, because that one can belong to
        another application.
        """
        keytab = self._conf.get("KRB_KEYTAB")
        ccache = self._conf.get("KRB_CCACHE")
        if keytab:
            return {
                "client_keytab": keytab,
                "ccache": ccache or tempfile.NamedTemporaryFile(prefix="krb5cc_bkr_").name,
            }
        if ccache:
            return {"ccache": ccache}
        return None

    def _server_principal(self) -> str:
        """Return the principal of the hub, with the realm guessed from its domain by default."""
        hostname = urlparse(self._conf["HUB_URL"]).netloc.split(":")[0]
        realm = self._conf.get("KRB_REALM")
        if realm is None:
            realm = ".".join(hostname.split(".")[-2:]).upper()
        service = self._conf.get("KRB_SERVICE")
        if service is None:
            service = "HTTP"
        return f"{service}/{hostname}@{realm}"

    def _error_message(self, error: gssapi.exceptions.GSSError) -> str:
        if error.min_code == SERVER_NOT_FOUND:
            realm = self._conf.get("KRB_REALM")
            return f"{error}. Make sure you correctly set KRB_REALM (current value: {realm})."
        return MESSAGES.get(error.min_code, str(error))
