# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import unittest

from bkr.server.tools import log_delete


class LogDelete(unittest.TestCase):
    """Tests the log_delete.py script"""

    def test_remove_descendants(self):
        input = [
            "http://server/a/x/",
            "http://server/a/y/",
            "http://server/a/",
            "http://server/b/",
            "http://server/b/z/",
            "http://server/c/",
        ]
        expected = [
            "http://server/a/",
            "http://server/b/",
            "http://server/c/",
        ]
        self.assertEqual(list(log_delete.remove_descendants(input)), expected)
