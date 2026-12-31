# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os
import ssl
import xmlrpc.client

import requests
from requests.adapters import HTTPAdapter

from bkr.common.auth import AuthenticationError, get_strategy
from bkr.common.pyconfig import ImproperlyConfigured, PyConfigParser
from bkr.common.xmlrpc3 import CookieTransport, SafeCookieTransport, retry_request_decorator

__all__ = ["AuthenticationError", "HubProxy"]


class SSLContextAdapter(HTTPAdapter):
    """Send requests with the given SSL context.

    The context which requests creates itself fails with RecursionError after
    gevent patches the ssl module.
    """

    def __init__(self, ssl_context: ssl.SSLContext) -> None:
        self._ssl_context = ssl_context
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, ssl_context=self._ssl_context, **kwargs)


class HubProxy:
    """
    A Hub client (thin ServerProxy wrapper).
    """

    def __init__(
        self,
        conf,
        client_type=None,
        logger=None,
        transport=None,
        auto_login=True,
        timeout=120,
        **kwargs,
    ):
        self._conf = PyConfigParser()

        # load default config
        default_config = os.path.abspath(os.path.join(os.path.dirname(__file__), "default.conf"))
        self._conf.load_from_file(default_config)

        # update config with another one
        if conf is not None:
            self._conf.load_from_conf(conf)

        # update config with kwargs
        self._conf.load_from_dict(kwargs)

        # initialize properties
        self._client_type = client_type or "client"
        self._hub_url = self._conf["HUB_URL"]
        self._logger = logger
        self._logged_in = False

        if transport is not None:
            self._transport = transport
        else:
            transport_args = {"timeout": timeout}
            if self._hub_url.startswith("https://"):
                TransportClass = retry_request_decorator(SafeCookieTransport)
                transport_args["context"] = self._create_ssl_context()
            else:
                TransportClass = retry_request_decorator(CookieTransport)
            self._transport = TransportClass(**transport_args)

        self._hub = xmlrpc.client.ServerProxy(
            "%s/%s/" % (self._hub_url, self._client_type),
            allow_none=True,
            transport=self._transport,
            verbose=bool(self._conf.get("DEBUG_XMLRPC")),
        )
        if auto_login:
            self._login()

    def __del__(self):
        transport = self.__dict__.get("_transport")
        if hasattr(transport, "retry_count"):
            transport.retry_count = 0

    def __getattr__(self, name):
        try:
            return getattr(self._hub, name)
        except Exception:
            raise AttributeError(
                "'%s' object has no attribute '%s'" % (self.__class__.__name__, name)
            )

    def _create_ssl_context(self):
        """Return the SSL context for the hub, or None to use the default one."""
        ca_cert = self._conf.get("CA_CERT")
        if ca_cert and not os.path.exists(ca_cert):
            raise ImproperlyConfigured(
                "CA_CERT configuration points to non-existing file: %s" % ca_cert
            )
        if ca_cert:
            context = ssl.create_default_context()
            context.load_verify_locations(cafile=ca_cert)
            return context
        if not self._conf.get("SSL_VERIFY", True):
            return ssl._create_unverified_context()
        return None

    def renew_ssl_context(self):
        """Replace the SSL context, needed after gevent patches the ssl module."""
        self._transport.context = self._create_ssl_context()

    def _login(self, force=False):
        """Log in to the hub.

        XML-RPC and JSON requests share the login cookie in self._transport.
        """
        strategy = get_strategy(self._conf)
        if strategy is None:
            return

        self._logger and self._logger.info("Creating new session...")
        try:
            ssl_context = self._create_ssl_context() or ssl.create_default_context()
            with requests.Session() as session:
                session.mount("https://", SSLContextAdapter(ssl_context))
                session.cookies = self._transport.cookiejar
                session.verify = self._conf.get("CA_CERT") or self._conf.get("SSL_VERIFY", True)
                strategy.login(session)
            self._logged_in = True
        except KeyboardInterrupt:
            raise
        except Exception as ex:
            self._logger and self._logger.error("Failed to create new session: %s" % ex)
            raise
        else:
            self._logger and self._logger.info("New session created.")

    def _logout(self):
        """No-op for backwards compatibility."""
