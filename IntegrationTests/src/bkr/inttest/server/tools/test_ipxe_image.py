# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import unittest

from bkr.inttest import DatabaseTestCase
from bkr.inttest.server.tools import run_command


class IpxeImageTest(DatabaseTestCase):
    # https://bugzilla.redhat.com/show_bug.cgi?id=1389562
    @unittest.skipUnless(os.path.exists("/usr/share/ipxe/ipxe.lkrn"), "ipxe.lkrn is missing")
    def test_image_should_not_be_deleted_when_not_uploaded(self):
        out = run_command("ipxe_image.py", "beaker-create-ipxe-image", ["--no-upload"])
        self.assertTrue(os.path.exists(out.strip()))
        os.unlink(out.strip())
