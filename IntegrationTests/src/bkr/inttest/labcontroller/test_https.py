# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

from bkr.inttest import labcontroller
from bkr.inttest.assertions import wait_for_condition

CONFIG = """
HUB_URL = "https://localhost:{port}"
AUTH_METHOD = "password"
USERNAME = "host/lab-test.example.com"
PASSWORD = "testing"
CACHEPATH = "{directory}/logs"
CONSOLE_LOGS = "{directory}/consoles"
TFTP_ROOT = "{directory}/tftpboot"
URL_DOMAIN = "localhost"
RENEW_SESSION_INTERVAL = 1
SLEEP_TIME = 1
CA_CERT = "{directory}/cert.pem"
"""


class RequestHandler(SimpleXMLRPCRequestHandler):
    rpc_paths = ("/client/",)
    server: "HTTPSHub"

    def do_POST(self):
        if self.path != "/auth/login_password":
            return super().do_POST()
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.calls.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class HTTPSHub(SimpleXMLRPCServer):
    """Fake Beaker server which records the XML-RPC methods and login requests."""

    def __init__(self, certificate, key):
        SimpleXMLRPCServer.__init__(
            self, ("localhost", 0), requestHandler=RequestHandler, allow_none=True
        )
        context = ssl.SSLContext(ssl.PROTOCOL_SSLv23)
        context.load_cert_chain(certificate, key)
        self.socket = context.wrap_socket(self.socket, server_side=True)
        self.calls = []

    def _dispatch(self, method, params):
        self.calls.append(method)
        return []


class HTTPSTest(unittest.TestCase):
    """Check that daemons in the background can use a server over HTTPS."""

    def setUp(self):
        if labcontroller.daemons_running_externally():
            raise unittest.SkipTest("lab controller daemons run externally")
        self.directory = tempfile.mkdtemp(prefix="beaker-lc-https-")
        self.addCleanup(shutil.rmtree, self.directory)
        for name in ("logs", "consoles", "tftpboot"):
            os.mkdir(os.path.join(self.directory, name))
        certificate = os.path.join(self.directory, "cert.pem")
        key = os.path.join(self.directory, "key.pem")
        subprocess.check_output(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost",
                "-keyout",
                key,
                "-out",
                certificate,
            ],
            stderr=subprocess.STDOUT,
        )
        self.hub = HTTPSHub(certificate, key)
        self.addCleanup(self.hub.server_close)
        thread = threading.Thread(target=self.hub.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.hub.shutdown)

    def check_daemon(self, script, method, calls=1):
        config = os.path.join(self.directory, "labcontroller.cfg")
        with open(config, "w") as f:
            f.write(CONFIG.format(port=self.hub.server_address[1], directory=self.directory))
        pid_file = os.path.join(self.directory, "daemon.pid")
        subprocess.check_call(
            [
                sys.executable,
                "../LabController/src/bkr/labcontroller/" + script,
                "-c",
                config,
                "-p",
                pid_file,
            ]
        )
        self.addCleanup(self.stop_daemon, pid_file)
        wait_for_condition(lambda: self.hub.calls.count(method) >= calls)

    def stop_daemon(self, pid_file):
        wait_for_condition(lambda: os.path.exists(pid_file))
        with open(pid_file) as f:
            os.kill(int(f.read()), signal.SIGTERM)
        wait_for_condition(lambda: not os.path.exists(pid_file))

    def test_proxy(self):
        for process in labcontroller.processes:
            if process.name == "beaker-proxy":
                process.stop()
                self.addCleanup(process.start)
        self.check_daemon("main.py", "/auth/login_password", calls=2)

    def test_provision(self):
        self.check_daemon("provision.py", "labcontrollers.get_queued_command_details")

    def test_watchdog(self):
        self.check_daemon("watchdog.py", "recipes.tasks.watchdogs")
