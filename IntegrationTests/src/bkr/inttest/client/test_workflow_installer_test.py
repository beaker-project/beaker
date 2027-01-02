# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from importlib.resources import files

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientTestCase, start_client
from bkr.server.database import session


class WorkflowInstallerTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.template_file_name = str(
            files("bkr.inttest.client").joinpath("workflow_kickstart.cfg.tmpl")
        )
        self.task = data_setup.create_task()

    def test_sanity(self):
        with session.begin():
            distro = data_setup.create_distro(tags=["STABLE"])
            distro_tree = data_setup.create_distro_tree(distro=distro)
        p = start_client(
            [
                "bkr",
                "workflow-installer-test",
                "--family",
                distro.osversion.osmajor.osmajor,
                "--arch",
                distro_tree.arch.arch,
                "--template",
                self.template_file_name,
                "--debug",
                "--task",
                self.task.name,
            ]
        )
        out, _err = p.communicate()
        self.assertEqual(p.returncode, 0)
        self.assertIn("key --skip", out)
        self.assertIn("Submitted:", out)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1078610
    def test_dryrun(self):
        with session.begin():
            distro = data_setup.create_distro(tags=["STABLE"])
            distro_tree = data_setup.create_distro_tree(distro=distro)
        p = start_client(
            [
                "bkr",
                "workflow-installer-test",
                "--family",
                distro.osversion.osmajor.osmajor,
                "--arch",
                distro_tree.arch.arch,
                "--template",
                self.template_file_name,
                "--task",
                self.task.name,
                "--dryrun",
            ]
        )
        out, _err = p.communicate()
        self.assertEqual(p.returncode, 0)
        self.assertEqual("", out)
