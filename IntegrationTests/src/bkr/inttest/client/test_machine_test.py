# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.inttest import data_setup, with_transaction
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.database import session
from bkr.server.model import Arch, ExcludeOSMajor, Job, OSMajor, SystemStatus


class MachineTestTest(ClientTestCase):
    @with_transaction
    def setUp(self):
        self.system = data_setup.create_system(arch="i386")
        self.distro = data_setup.create_distro(tags=["STABLE"])
        data_setup.create_distro_tree(distro=self.distro)

    def test_machine_test(self):
        out = run_client(
            [
                "bkr",
                "machine-test",
                "--inventory",
                "--machine",
                self.system.fqdn,
                "--arch",
                "i386",
                "--family",
                self.distro.osversion.osmajor.osmajor,
            ]
        )
        self.assertTrue(out.startswith("Submitted:"), out)

        with session.begin():
            new_job = Job.query.order_by(Job.id.desc()).limit(1).one()
            self.assertEqual(new_job.whiteboard, "Test " + self.system.fqdn)
            tasks = new_job.recipesets[0].recipes[0].tasks
            self.assertEqual(len(tasks), 2)
            self.assertEqual(tasks[0].name, "/distribution/check-install")
            self.assertEqual(tasks[1].name, "/distribution/inventory")

        # https://bugzilla.redhat.com/show_bug.cgi?id=893878
        try:
            out = run_client(
                ["bkr", "machine-test", "--machine", self.system.fqdn, "--tag", "aTAG"]
            )
        except ClientError as ex:
            self.assertEqual(
                ex.stderr_output.rstrip("\n"),
                "Could not find an appropriate distro to provision system with.",
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=876752
    def test_filters_out_excluded_families(self):
        with session.begin():
            rhel3_i386 = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux3", arch="i386", distro_tags=["STABLE"]
            )
            rhel3_x86_64 = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux3", arch="x86_64", distro_tags=["STABLE"]
            )
            rhel4_i386 = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux4", arch="i386", distro_tags=["STABLE"]
            )
            rhel4_x86_64 = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux4", arch="x86_64", distro_tags=["STABLE"]
            )
            # system with RHEL4 i386 and RHEL3 x86_64 excluded
            system = data_setup.create_system(arch="i386")
            system.arch.append(Arch.by_name("x86_64"))
            system.excluded_osmajor.extend(
                [
                    ExcludeOSMajor(
                        arch=Arch.by_name("i386"), osmajor=OSMajor.by_name("RedHatEnterpriseLinux4")
                    ),
                    ExcludeOSMajor(
                        arch=Arch.by_name("x86_64"),
                        osmajor=OSMajor.by_name("RedHatEnterpriseLinux3"),
                    ),
                ]
            )
        out = run_client(["bkr", "machine-test", "--machine", system.fqdn])
        self.assertTrue(out.startswith("Submitted:"), out)
        with session.begin():
            new_job = Job.query.order_by(Job.id.desc()).limit(1).one()
            distro_trees = [recipe.distro_tree for recipe in new_job.all_recipes]
            self.assertTrue(rhel3_i386 in distro_trees, distro_trees)
            self.assertTrue(rhel3_x86_64 not in distro_trees, distro_trees)
            self.assertTrue(rhel4_i386 not in distro_trees, distro_trees)
            self.assertTrue(rhel4_x86_64 in distro_trees, distro_trees)

    def test_ignore_system_status(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            system = data_setup.create_system(lab_controller=lc, status=SystemStatus.broken)
            distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux6", lab_controllers=[lc], distro_tags=["STABLE"]
            )
        out = run_client(
            [
                "bkr",
                "machine-test",
                "--inventory",
                "--debug",
                "--machine",
                system.fqdn,
                "--arch",
                "i386",
                "--ignore-system-status",
                "--family",
                distro_tree.distro.osversion.osmajor.osmajor,
            ]
        )
        self.assertIn('<hostRequires force="%s"/>' % system.fqdn, out)

    def test_include_named_task(self):
        with session.begin():
            task = data_setup.create_task()
        out = run_client(
            [
                "bkr",
                "machine-test",
                "--inventory",
                "--machine",
                self.system.fqdn,
                "--task",
                str(task.name),
            ]
        )
        self.assertIn("Submitted:", out)
        with session.begin():
            new_job = Job.query.order_by(Job.id.desc()).limit(1).one()
            self.assertEqual(new_job.whiteboard, "Test " + self.system.fqdn)
            # It produces one recipe set per family
            for recipeset in new_job.recipesets:
                tasks = recipeset.recipes[0].tasks
                self.assertEqual(len(tasks), 3)
                # First task will be /distribution/check-install
                self.assertIn(tasks[0].name, "/distribution/check-install")
                self.assertEqual(tasks[1].name, str(task.name))
                self.assertEqual(tasks[2].name, "/distribution/inventory")

    def test_no_requested_tasks(self):
        # If you don't request any tasks (by passing the --task or --inventory
        # options) each recipe should contain only the install checking task
        # and nothing more.
        with session.begin():
            data_setup.create_distro_tree(osmajor="Fedorarawhide")
            data_setup.create_distro_tree(osmajor="RedHatEnterpriseLinux7")
        out = run_client(
            [
                "bkr",
                "machine-test",
                "--machine",
                self.system.fqdn,
                "--arch",
                "i386",
                "--family",
                "Fedorarawhide",
                "--family",
                "RedHatEnterpriseLinux7",
            ]
        )
        self.assertIn("Submitted:", out)
        with session.begin():
            new_job = Job.query.order_by(Job.id.desc()).limit(1).one()
            rawhide_recipe = new_job.recipesets[0].recipes[0]
            self.assertEqual(rawhide_recipe.installation.osmajor, "Fedorarawhide")
            self.assertEqual(len(rawhide_recipe.tasks), 1)
            self.assertEqual(rawhide_recipe.tasks[0].name, "/distribution/check-install")
            rhel7_recipe = new_job.recipesets[1].recipes[0]
            self.assertEqual(rhel7_recipe.installation.osmajor, "RedHatEnterpriseLinux7")
            self.assertEqual(len(rhel7_recipe.tasks), 1)
            self.assertEqual(rhel7_recipe.tasks[0].name, "/distribution/check-install")
