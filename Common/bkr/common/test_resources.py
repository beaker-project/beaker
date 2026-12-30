# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import unittest

from bkr.common.resources import iter_entry_points


class IterEntryPointsTest(unittest.TestCase):
    def test_iter_entry_points_returns_iterable(self):
        eps = iter_entry_points("console_scripts")
        result = list(eps)
        self.assertIsInstance(result, list)

    def test_iter_entry_points_empty_group(self):
        eps = iter_entry_points("nonexistent.group.12345")
        result = list(eps)
        self.assertEqual(result, [])
