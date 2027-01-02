# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
import syslog
import unittest
from unittest import mock

from bkr.common.helpers import ensure_str
from bkr.log import SysLogHandler


class SysLogHandlerTest(unittest.TestCase):
    def setUp(self):
        self.messages = []
        patcher = mock.patch.object(
            syslog, "syslog", lambda priority, line: self.messages.append((priority, line))
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def emit(self, msg):
        SysLogHandler().emit(logging.LogRecord("test", logging.WARNING, __file__, 1, msg, (), None))

    def test_splits_lines(self):
        self.emit("first\nsecond\x00")
        self.assertEqual(
            self.messages,
            [
                (syslog.LOG_WARNING, "first"),
                (syslog.LOG_WARNING, " second\\x00"),
            ],
        )

    def test_non_ascii(self):
        self.emit("\u010de\u0161tina")
        self.assertEqual(self.messages, [(syslog.LOG_WARNING, ensure_str("\u010de\u0161tina"))])
