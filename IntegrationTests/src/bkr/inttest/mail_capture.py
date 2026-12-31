# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
A fake SMTP server which runs in its own thread. Use this in tests to capture
e-mails sent by Beaker and assert their contents.

See bkr.server.test.selenium.test_systems for an example of how to use this.
"""

import logging
import threading
from email.message import Message

from aiosmtpd.controller import Controller

log = logging.getLogger(__name__)


def get_mail_body(message: Message) -> str:
    """Return the decoded text of a message which has only one part"""
    payload = message.get_payload(decode=True)
    assert isinstance(payload, bytes)
    return payload.decode("utf-8")


class CapturingHandler:
    def __init__(self):
        # If the fake server is "running" but not "capturing" that means it
        # will just discard any received mails.
        self.capturing = False
        self.captured_mails = []
        # This event will be set on the first mail captured after start_capturing is called.
        self.has_captured = threading.Event()

    async def handle_DATA(self, server, session, envelope):
        if self.capturing:
            data = envelope.content.decode("utf-8").replace("\r\n", "\n").removesuffix("\n")
            mail = (envelope.mail_from, envelope.rcpt_tos, data)
            log.debug("Captured mail from peer %r: %r", session.peer, mail)
            self.captured_mails.append(mail)
            self.has_captured.set()
        else:
            log.debug("Discarded mail for %r", envelope.rcpt_tos)
        return "250 OK"


# Contrary to its name, this does not subclass Thread anymore, since we need to
# be able to start it more than once in the same process.
# bkr.inttest.setup_package() gets called by the main test suite but then again
# by the beaker-server-redhat tests.
class MailCaptureThread:
    def start_capturing(self):
        if self.handler.capturing:
            raise RuntimeError("%r is already capturing, missing a call to stop_capturing?")
        self.handler.has_captured.clear()
        self.handler.capturing = True

    def stop_capturing(self, wait=True):
        if wait:
            self.handler.has_captured.wait(10)
            if not self.handler.has_captured.is_set():
                raise RuntimeError("No mails captured")
        self.handler.capturing = False
        captured_mails = list(self.handler.captured_mails)
        self.handler.captured_mails[:] = []
        return captured_mails

    def clear(self):
        self.handler.capturing = False
        self.handler.captured_mails[:] = []

    def stop(self):
        self.controller.stop()

    def start(self):
        self.handler = CapturingHandler()
        self.controller = Controller(self.handler, hostname="127.0.0.1", port=19999)
        self.controller.start()
