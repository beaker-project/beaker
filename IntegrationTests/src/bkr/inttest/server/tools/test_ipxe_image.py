# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os
import unittest

from bkr.common import __version__
from bkr.inttest import DatabaseTestCase
from bkr.inttest.server.tools import run_command


class IpxeImageTest(DatabaseTestCase):
    def test_version(self):
        out = run_command("ipxe_image.py", "beaker-create-ipxe-image", ["--version"])
        self.assertEqual(out.strip(), __version__)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1389562
    @unittest.skipUnless(os.path.exists("/usr/share/ipxe/ipxe.lkrn"), "ipxe.lkrn is missing")
    def test_image_should_not_be_deleted_when_not_uploaded(self):
        out = run_command("ipxe_image.py", "beaker-create-ipxe-image", ["--no-upload"])
        self.assertTrue(os.path.exists(out.strip()))
        os.unlink(out.strip())
