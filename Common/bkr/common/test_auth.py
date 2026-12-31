# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import base64
import sys
import unittest
from unittest.mock import Mock, patch

import gssapi
from gssapi.exceptions import GSSError

from bkr.common.auth import AuthenticationError, get_strategy, kerberos
from bkr.common.hub import HubProxy
from bkr.common.pyconfig import ImproperlyConfigured, PyConfigParser


def create_strategy(**settings):
    conf = PyConfigParser()
    conf.load_from_dict({"HUB_URL": "https://beaker.example.com:8080/bkr", **settings})
    return get_strategy(conf)


def login(**settings):
    strategy = create_strategy(**settings)
    assert strategy is not None
    hub = Mock()
    strategy.login(hub)
    return hub.auth


class GetStrategyTest(unittest.TestCase):
    def test_no_login(self):
        for method in (None, "", "none"):
            self.assertIsNone(create_strategy(AUTH_METHOD=method))

    def test_unknown_method(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "Unknown authentication method: magic"):
            create_strategy(AUTH_METHOD="magic")

    def test_hub_logs_in_with_the_strategy(self):
        with patch("bkr.common.hub.get_strategy") as strategy:
            hub = HubProxy(conf={"HUB_URL": "https://beaker.example.invalid"})
        strategy.return_value.login.assert_called_once_with(hub._hub)


class PasswordAuthTest(unittest.TestCase):
    def test_login(self):
        auth = login(AUTH_METHOD="password", USERNAME="u", PASSWORD="p", PROXY_USER="x")
        auth.login_password.assert_called_once_with("u", "p", "x")

    def test_username_is_required(self):
        with self.assertRaisesRegex(AuthenticationError, "USERNAME is not set"):
            login(AUTH_METHOD="password")


class OAuth2AuthTest(unittest.TestCase):
    def test_login(self):
        auth = login(AUTH_METHOD="oauth2", ACCESS_TOKEN="t")
        auth.login_oauth2.assert_called_once_with("t")

    def test_token_is_required(self):
        with self.assertRaisesRegex(AuthenticationError, "ACCESS_TOKEN is not set"):
            login(AUTH_METHOD="oauth2")


class KerberosAuthTest(unittest.TestCase):
    def setUp(self):
        self.credentials = self.patch_gssapi("Credentials")
        self.context = self.patch_gssapi("SecurityContext")
        self.context.return_value.step.return_value = b"token"

    def patch_gssapi(self, name):
        patcher = patch.object(gssapi, name)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def store(self):
        return self.credentials.call_args.kwargs["store"]

    def target(self):
        return str(self.context.call_args.kwargs["name"])

    def test_login(self):
        auth = login(AUTH_METHOD="krbv", PROXY_USER="x")
        request, proxy_user = auth.login_krbv.call_args.args
        self.assertEqual(b"token", base64.b64decode(request))
        self.assertEqual("x", proxy_user)
        self.assertIsNone(self.store())
        self.assertEqual("HTTP/beaker.example.com@EXAMPLE.COM", self.target())

    def test_service_and_realm_from_config(self):
        login(AUTH_METHOD="krbv", KRB_SERVICE="bkr", KRB_REALM="TEST")
        self.assertEqual("bkr/beaker.example.com@TEST", self.target())

    def test_keytab_does_not_use_the_default_cache(self):
        login(AUTH_METHOD="krbv", KRB_KEYTAB="/keytab")
        self.assertEqual("/keytab", self.store()["client_keytab"])
        self.assertIn("krb5cc_bkr_", self.store()["ccache"])

    def test_cache_from_config(self):
        login(AUTH_METHOD="krbv", KRB_CCACHE="/ccache")
        self.assertEqual({"ccache": "/ccache"}, self.store())

    def test_errors_are_explained(self):
        for code, message in (
            (kerberos.TICKET_EXPIRED, "ticket expired"),
            (kerberos.NO_CREDENTIAL_CACHE, "No Kerberos credential cache"),
            (kerberos.EMPTY_CREDENTIAL_CACHE, "cache is empty"),
            (kerberos.SERVER_NOT_FOUND, "KRB_REALM .current value: TEST"),
        ):
            self.context.return_value.step.side_effect = GSSError(851968, code)
            with self.subTest(message), self.assertRaisesRegex(AuthenticationError, message):
                login(AUTH_METHOD="krbv", KRB_REALM="TEST")


class KerberosImportTest(unittest.TestCase):
    def block_import(self, name):
        patcher = patch.dict(sys.modules, {name: None})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop("bkr.common.auth.kerberos", None)

    def test_missing_gssapi(self):
        self.block_import("gssapi")
        with self.assertRaisesRegex(ImproperlyConfigured, r"install beaker-client\[kerberos\]"):
            create_strategy(AUTH_METHOD="krbv")

    def test_other_import_errors_are_not_hidden(self):
        self.block_import("gssapi.exceptions")
        with self.assertRaisesRegex(ModuleNotFoundError, "gssapi.exceptions"):
            create_strategy(AUTH_METHOD="krbv")

    def test_password_login_works_without_gssapi(self):
        self.block_import("gssapi")
        login(AUTH_METHOD="password", USERNAME="u").login_password.assert_called_once()
