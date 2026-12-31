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
from bkr.common.pyconfig import ImproperlyConfigured, PyConfigParser


def create_strategy(**settings):
    conf = PyConfigParser()
    conf.load_from_dict({"HUB_URL": "https://beaker.example.com:8080/bkr", **settings})
    return get_strategy(conf)


def login(**settings):
    """Log in and return the URL and the JSON object which were sent."""
    strategy = create_strategy(**settings)
    assert strategy is not None
    session = Mock()
    session.post.return_value.status_code = 200
    strategy.login(session)
    return session.post.call_args.args[0], session.post.call_args.kwargs["json"]


class GetStrategyTest(unittest.TestCase):
    def test_no_login(self):
        for method in (None, "", "none"):
            self.assertIsNone(create_strategy(AUTH_METHOD=method))

    def test_unknown_method(self):
        with self.assertRaisesRegex(ImproperlyConfigured, "Unknown authentication method: magic"):
            create_strategy(AUTH_METHOD="magic")


class PasswordAuthTest(unittest.TestCase):
    def test_login(self):
        self.assertEqual(
            (
                "https://beaker.example.com:8080/bkr/auth/login_password",
                {"username": "u", "password": "p", "proxy_user": "x"},
            ),
            login(AUTH_METHOD="password", USERNAME="u", PASSWORD="p", PROXY_USER="x"),
        )

    def test_username_is_required(self):
        with self.assertRaisesRegex(AuthenticationError, "USERNAME is not set"):
            login(AUTH_METHOD="password")


class OAuth2AuthTest(unittest.TestCase):
    def test_login(self):
        self.assertEqual(
            ("https://beaker.example.com:8080/bkr/auth/login_oauth2", {"access_token": "t"}),
            login(AUTH_METHOD="oauth2", ACCESS_TOKEN="t"),
        )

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
        token = base64.b64encode(b"token").decode("ascii")
        self.assertEqual(
            (
                "https://beaker.example.com:8080/bkr/auth/login_krbv",
                {"krb_request": token, "proxy_user": "x"},
            ),
            login(AUTH_METHOD="krbv", PROXY_USER="x"),
        )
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
        url, _ = login(AUTH_METHOD="password", USERNAME="u")
        self.assertTrue(url.endswith("/auth/login_password"))
