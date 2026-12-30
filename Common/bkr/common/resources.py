# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import importlib.metadata
import sys

if sys.version_info >= (3, 10):

    def iter_entry_points(group):
        return importlib.metadata.entry_points(group=group)
else:

    def iter_entry_points(group):
        return importlib.metadata.entry_points().get(group, [])
