# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from bkr.common.auth import AuthenticationError
from bkr.common.hub import HubProxy
from bkr.common.pyconfig import ImproperlyConfigured


class HubProxyTest(unittest.TestCase):
    def create_hub(self, **conf):
        conf.setdefault("HUB_URL", "https://beaker.example.invalid")
        return HubProxy(conf=conf, auto_login=False)

    def test_missing_ca_cert_is_named_in_the_error(self):
        with self.assertRaises(ImproperlyConfigured) as error:
            self.create_hub(CA_CERT="/no/such/ca.crt")
        self.assertIn("/no/such/ca.crt", str(error.exception))

    def test_can_be_deleted_when_init_failed(self):
        HubProxy.__new__(HubProxy).__del__()

    def test_deleting_stops_retries(self):
        hub = self.create_hub()
        transport = hub._transport
        transport.retry_count = 5
        hub.__del__()
        self.assertEqual(transport.retry_count, 0)


class Hub(HTTPServer):
    """Fake hub which records the login requests."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), RequestHandler)
        self.requests = []
        self.response = (200, "{}")


class RequestHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        hub = self.server
        assert isinstance(hub, Hub)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        hub.requests.append((self.path, self.headers["Content-Type"], json.loads(body)))
        status, text = hub.response
        self.send_response(status)
        self.send_header("Set-Cookie", "beaker_auth_token=t; Path=/; HttpOnly; SameSite=Lax")
        self.end_headers()
        self.wfile.write(text.encode("utf-8"))

    def log_message(self, format, *args):
        pass


class LoginTest(unittest.TestCase):
    def setUp(self):
        self.server = Hub()
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def log_in(self):
        url = "http://127.0.0.1:%s/bkr" % self.server.server_address[1]
        return HubProxy(
            conf={"HUB_URL": url, "AUTH_METHOD": "password", "USERNAME": "u", "PASSWORD": "p"}
        )

    def test_sends_json_and_keeps_the_cookie(self):
        hub = self.log_in()
        self.assertEqual(
            [
                (
                    "/bkr/auth/login_password",
                    "application/json",
                    {"username": "u", "password": "p", "proxy_user": None},
                )
            ],
            self.server.requests,
        )
        self.assertEqual(
            [("beaker_auth_token", "t")],
            [(cookie.name, cookie.value) for cookie in hub._transport.cookiejar],
        )

    def test_shows_the_reason_of_the_server(self):
        self.server.response = (401, "Invalid username or password")
        with self.assertRaisesRegex(AuthenticationError, "^Invalid username or password$"):
            self.log_in()

    def test_other_errors(self):
        self.server.response = (503, "<html>")
        with self.assertRaisesRegex(AuthenticationError, "the server returned HTTP 503"):
            self.log_in()
        self.assertEqual(1, len(self.server.requests))

    def test_certificate_settings(self):
        for settings, expected in (({}, True), ({"SSL_VERIFY": False}, False)):
            hub = self.log_in()
            hub._conf.load_from_dict(settings)
            with self.subTest(settings), mock.patch("bkr.common.hub.get_strategy") as strategy:
                hub._login()
                session = strategy.return_value.login.call_args.args[0]
                self.assertEqual(expected, session.verify)
