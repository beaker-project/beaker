# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json
import os
import subprocess
import sys
from importlib.resources import files

from bkr.common.helpers import ensure_text
from bkr.inttest import Process
from bkr.inttest.labcontroller import LabControllerTestCase
from bkr.server.database import session
from bkr.server.model import Distro, OSMajor

_compose_test_dir = str(files("bkr.inttest.labcontroller").joinpath("compose_layout"))
_command = [sys.executable, "-m", "bkr.labcontroller.distro_import.cli"]


class TreeImportError(Exception):
    def __init__(self, command, status, stderr_output):
        Exception.__init__(
            self,
            "Distro import failed: %r with exit status %s:\n%s" % (command, status, stderr_output),
        )
        self.status = status
        self.stderr_output = stderr_output


class DistroImportTest(LabControllerTestCase):
    @classmethod
    def setUpClass(cls):
        cls.distro_server = Process(
            "http_server.py",
            [
                sys.executable,
                str(files("bkr.inttest").joinpath("http_server.py")),
                "--base",
                _compose_test_dir,
            ],
            listen_port=19998,
        )
        cls.distro_server.start()
        cls.tree_url = "http://localhost:19998/CentOS-Stream/10-stream/BaseOS/x86_64/os/"

    @classmethod
    def tearDownClass(cls):
        cls.distro_server.stop()

    def _run_import(self, import_args):
        p = subprocess.Popen(
            import_args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(list(os.environ.items()) + [("PYTHONUNBUFFERED", "1")]),
        )
        stdout, stderr = p.communicate()
        stderr = ensure_text(stderr, errors="replace")
        if p.returncode:
            raise TreeImportError(import_args, p.returncode, stderr)
        json_trees = stdout.splitlines()
        trees = [json.loads(t) for t in json_trees]
        return trees, stderr

    def import_trees(self, additional_import_args):
        trees, stderr = self._run_import([*_command, "--debug", "--json"] + additional_import_args)
        # check logging is working correctly
        self.assertIn("Attempting to import: ", stderr)
        # return dumped JSON tree info
        return trees

    def test_import_tree(self):
        self.import_trees([self.tree_url])
        with session.begin():
            distro = Distro.query.filter_by(name="CentOS Stream 10").one()
            self.assertEqual("CentOSStream10", distro.osversion.osmajor.osmajor)
            (tree,) = distro.trees
            self.assertEqual("BaseOS", tree.variant)
            self.assertEqual("x86_64", tree.arch.arch)
            self.assertEqual(
                {"images/pxeboot/vmlinuz", "images/pxeboot/initrd.img"},
                {image.path for image in tree.images},
            )
            self.assertEqual([self.tree_url], [assoc.url for assoc in tree.lab_controller_assocs])

    # https://bugzilla.redhat.com/show_bug.cgi?id=907242
    def test_cannot_import_osmajor_existing_alias(self):
        self.assertEqual(len(self.import_trees([self.tree_url])), 1)
        with session.begin():
            OSMajor.by_name("CentOSStream10").alias = "CentOS10"

        # With --family CentOS the osmajor is the same as the alias
        with self.assertRaises(TreeImportError) as raised:
            self.import_trees(["--family", "CentOS", self.tree_url])
        self.assertIn(
            "Cannot import distro as CentOS10: it is configured as an alias for CentOSStream10",
            raised.exception.stderr_output,
        )
