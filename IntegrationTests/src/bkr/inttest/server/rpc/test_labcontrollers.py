# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import xmlrpc.client
from threading import Event, Thread

import pytest

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup
from bkr.inttest.assertions import assert_datetime_within
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.labcontroller.distro_tree import ImportedTree
from bkr.server import identity
from bkr.server.app import app
from bkr.server.database import get_engine, session
from bkr.server.model import (
    Arch,
    Command,
    CommandStatus,
    Distro,
    DistroTree,
    ImageType,
    Installation,
    KernelType,
    OSMajor,
    OSVersion,
    System,
    SystemStatus,
    TaskStatus,
    User,
)
from bkr.server.model.distrolibrary import distro_tag_map
from bkr.server.rpc.labcontroller import LabControllers


class AddDistroTreeXmlRpcTest(XmlRpcTestCase):
    distro_data: ImportedTree = dict(
        name="RHEL-6-U1",
        arches=["i386", "x86_64"],
        arch="x86_64",
        osmajor="RedHatEnterpriseLinux6",
        osminor="1",
        variant="Workstation",
        tree_build_time=1305067998.6483951,
        urls=[
            "nfs://example.invalid:/RHEL-6-Workstation/U1/x86_64/os/",
            "http://example.invalid/RHEL-6-Workstation/U1/x86_64/os/",
        ],
        repos=[
            dict(repoid="Workstation", type="os", path=""),
            dict(repoid="ScalableFileSystem", type="addon", path="ScalableFileSystem/"),
            dict(repoid="optional", type="addon", path="../../optional/x86_64/os/"),
            dict(repoid="debuginfo", type="debug", path="../debug/"),
        ],
        images=[
            dict(type="kernel", path="images/pxeboot/vmlinuz"),
            dict(type="initrd", path="images/pxeboot/initrd.img"),
        ],
        tags=["RELEASED"],
    )

    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.lc.user.password = "logmein"
            self.lc2 = data_setup.create_labcontroller()
            self.lc2.user.password = "logmein"
        self.server = self.get_server()

    def test_add_distro_tree(self):
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        self.server.labcontrollers.add_distro_tree(self.distro_data)
        with session.begin():
            distro = Distro.query.filter_by(name="RHEL-6-U1").one()
            self.assertEqual(distro.osversion.osmajor.osmajor, "RedHatEnterpriseLinux6")
            self.assertEqual(distro.osversion.osminor, "1")
            self.assertEqual(
                distro.osversion.arches, [Arch.by_name("i386"), Arch.by_name("x86_64")]
            )
            self.assertEqual(distro.date_created, datetime.datetime(2011, 5, 10, 22, 53, 18))
            distro_tree = DistroTree.query.filter_by(
                distro=distro, variant="Workstation", arch=Arch.by_name("x86_64")
            ).one()
            self.assertEqual(distro_tree.date_created, datetime.datetime(2011, 5, 10, 22, 53, 18))
            self.assertEqual(
                distro_tree.url_in_lab(self.lc, scheme="nfs"),
                "nfs://example.invalid:/RHEL-6-Workstation/U1/x86_64/os/",
            )
            self.assertEqual(distro_tree.repo_by_id("Workstation").path, "")
            self.assertEqual(
                distro_tree.repo_by_id("ScalableFileSystem").path, "ScalableFileSystem/"
            )
            self.assertEqual(distro_tree.repo_by_id("optional").path, "../../optional/x86_64/os/")
            self.assertEqual(distro_tree.repo_by_id("debuginfo").path, "../debug/")
            self.assertEqual(
                distro_tree.image_by_type(ImageType.kernel, KernelType.by_name("default")).path,
                "images/pxeboot/vmlinuz",
            )
            self.assertEqual(
                distro_tree.image_by_type(ImageType.initrd, KernelType.by_name("default")).path,
                "images/pxeboot/initrd.img",
            )
            self.assertEqual(distro_tree.activity[0].field_name, "lab_controller_assocs")
            self.assertEqual(distro_tree.activity[0].action, "Added")
            self.assertTrue(
                self.lc.fqdn in distro_tree.activity[0].new_value, distro_tree.activity[0].new_value
            )
            del distro, distro_tree

        # another lab controller adds the same distro tree
        self.server.auth.login_password(self.lc2.user.user_name, "logmein")
        self.server.labcontrollers.add_distro_tree(self.distro_data)
        with session.begin():
            distro = Distro.query.filter_by(name="RHEL-6-U1").one()
            distro_tree = DistroTree.query.filter_by(
                distro=distro, variant="Workstation", arch=Arch.by_name("x86_64")
            ).one()
            self.assertEqual(
                distro_tree.url_in_lab(self.lc2, scheme="nfs"),
                "nfs://example.invalid:/RHEL-6-Workstation/U1/x86_64/os/",
            )
            self.assertEqual(distro_tree.activity[0].field_name, "lab_controller_assocs")
            self.assertEqual(distro_tree.activity[0].action, "Added")
            self.assertTrue(
                self.lc2.fqdn in distro_tree.activity[0].new_value,
                distro_tree.activity[0].new_value,
            )
            del distro, distro_tree

    def test_change_url(self):
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        self.server.labcontrollers.add_distro_tree(self.distro_data)

        # add it again, but with different urls
        new_distro_data = self.distro_data.copy()
        new_distro_data["urls"] = [
            # nfs:// is not included here, so it shouldn't change
            "nfs+iso://example.invalid:/RHEL-6-Workstation/U1/x86_64/iso/",
            "http://moved/",
        ]
        self.server.labcontrollers.add_distro_tree(new_distro_data)
        with session.begin():
            distro = Distro.query.filter_by(name="RHEL-6-U1").one()
            distro_tree = DistroTree.query.filter_by(
                distro=distro, variant="Workstation", arch=Arch.by_name("x86_64")
            ).one()
            self.assertEqual(
                distro_tree.url_in_lab(self.lc, scheme="nfs"),
                "nfs://example.invalid:/RHEL-6-Workstation/U1/x86_64/os/",
            )
            self.assertEqual(
                distro_tree.url_in_lab(self.lc, scheme="nfs+iso"),
                "nfs+iso://example.invalid:/RHEL-6-Workstation/U1/x86_64/iso/",
            )
            self.assertEqual(distro_tree.url_in_lab(self.lc, scheme="http"), "http://moved/")
            del distro, distro_tree

    # https://bugzilla.redhat.com/show_bug.cgi?id=825913
    def test_existing_distro_row_with_incorrect_osversion(self):
        # We want to add 'RHEL6-bz825913' with osversion
        # 'RedHatEnterpriseLinux6.1'. But that distro already exists
        # with osversion 'RedHatEnterpriseLinux6.0'.
        name = "RHEL6-bz825913"
        with session.begin():
            data_setup.create_distro(name=name, osmajor="RedHatEnterpriseLinux6", osminor="0")
        distro_data = self.distro_data.copy()
        distro_data.update(
            {
                "name": name,
                "osmajor": "RedHatEnterpriseLinux6",
                "osminor": "1",
            }
        )
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        self.server.labcontrollers.add_distro_tree(distro_data)
        with session.begin():
            session.expire_all()
            distro = Distro.query.filter_by(name=name).one()
            self.assertEqual(distro.osversion.osmajor.osmajor, "RedHatEnterpriseLinux6")
            self.assertEqual(distro.osversion.osminor, "1")

    def add_distro_trees_concurrently(self, distro_data1, distro_data2):
        # This doesn't actually call through XML-RPC, it calls the
        # controller directly in two separate threads, in order to simulate two
        # lab controllers importing the same distro tree at the same instant.
        controller = LabControllers()

        class DistroImportThread(Thread):
            def __init__(self, lc_user_name=None, distro_data=None, **kwargs):
                super(DistroImportThread, self).__init__(**kwargs)
                self.lc_user_name = lc_user_name
                self.distro_data = distro_data
                self.ready_evt = Event()
                self.start_evt = Event()
                self.commit_evt = Event()
                self.success = False

            def run(self):
                with app.test_request_context("/RPC2"):
                    session.begin()
                    self.ready_evt.set()
                    self.start_evt.wait()
                    lc_user = User.by_user_name(self.lc_user_name)
                    identity.set_authentication(lc_user)
                    controller.add_distro_tree(self.distro_data)
                    self.commit_evt.wait()
                    session.commit()
                self.success = True

        thread1 = DistroImportThread(
            name="add_distro_trees_thread1",
            lc_user_name=self.lc.user.user_name,
            distro_data=distro_data1,
        )
        thread2 = DistroImportThread(
            name="add_distro_trees_thread2",
            lc_user_name=self.lc2.user.user_name,
            distro_data=distro_data2,
        )
        thread1.start()
        thread2.start()
        thread1.ready_evt.wait()
        thread2.ready_evt.wait()
        # If you're debugging this test, uncommenting these prints and sleeps,
        # and enabling logging for sqlalchemy.engine, will help.
        # print '\n\n\n*********** THREAD 1 GO'
        thread1.start_evt.set()
        # time.sleep(1)
        # print '\n\n\n*********** THREAD 2 GO'
        thread2.start_evt.set()
        # time.sleep(1)
        # print '\n\n*********** THREAD 1 COMMIT'
        thread1.commit_evt.set()
        # time.sleep(1)
        # print '\n\n*********** THREAD 2 COMMIT'
        thread2.commit_evt.set()
        thread1.join()
        thread2.join()
        self.assertTrue(thread1.success)
        self.assertTrue(thread2.success)

    # https://bugzilla.redhat.com/show_bug.cgi?id=874386
    @pytest.mark.real_commits
    def test_tag_which_another_import_adds_after_the_transaction_started(self):
        distro_data = dict(self.distro_data, name="concurrent-tag", tags=["CONCURRENT"])
        with session.begin():
            distro = data_setup.create_distro(name="concurrent-tag")
            distro_tag = data_setup.create_distro_tag("CONCURRENT")
        with app.test_request_context("/RPC2"), session.begin():
            identity.set_authentication(User.by_user_name(self.lc.user.user_name))
            with get_engine().begin() as other_import:
                other_import.execute(
                    distro_tag_map.insert().values(distro_id=distro.id, distro_tag_id=distro_tag.id)
                )
            LabControllers().add_distro_tree(distro_data)
        with session.begin():
            distro = session.get_one(Distro, distro.id)
            self.assertEqual(["CONCURRENT"], distro.tags)

    # https://bugzilla.redhat.com/show_bug.cgi?id=874386
    @pytest.mark.real_commits
    def test_concurrent_different_trees(self):
        distro_data = self.distro_data.copy()
        # ensure osmajor, osversion, and distro already exist
        with session.begin():
            osmajor = OSMajor.lazy_create(osmajor=distro_data["osmajor"])
            osversion = OSVersion.lazy_create(osmajor=osmajor, osminor=distro_data["osminor"])
            osversion.arches = [Arch.lazy_create(arch=arch) for arch in distro_data["arches"]]
            Distro.lazy_create(name=distro_data["name"], osversion=osversion)
        # ensure two different trees
        distro_data["variant"] = "Workstation"
        distro_data2 = distro_data.copy()
        distro_data2["variant"] = "Server"
        self.add_distro_trees_concurrently(distro_data, distro_data2)

    @pytest.mark.real_commits
    def test_concurrent_same_tree(self):
        distro_data = self.distro_data.copy()
        # ensure osmajor, osversion, and distro already exist
        with session.begin():
            osmajor = OSMajor.lazy_create(osmajor=distro_data["osmajor"])
            osversion = OSVersion.lazy_create(osmajor=osmajor, osminor=distro_data["osminor"])
            osversion.arches = [Arch.lazy_create(arch=arch) for arch in distro_data["arches"]]
            Distro.lazy_create(name=distro_data["name"], osversion=osversion)
        self.add_distro_trees_concurrently(distro_data, distro_data)

    @pytest.mark.real_commits
    def test_concurrent_new_distro(self):
        distro_data = self.distro_data.copy()
        # ensure osmajor and osversion already exist
        with session.begin():
            osmajor = OSMajor.lazy_create(osmajor=distro_data["osmajor"])
            osversion = OSVersion.lazy_create(osmajor=osmajor, osminor=distro_data["osminor"])
            osversion.arches = [Arch.lazy_create(arch=arch) for arch in distro_data["arches"]]
        # ... but distro is new
        distro_data["name"] = "concurrent-new-distro"
        self.add_distro_trees_concurrently(distro_data, distro_data)

    @pytest.mark.real_commits
    def test_concurrent_new_osversion(self):
        distro_data = self.distro_data.copy()
        # ensure osmajor already exists
        with session.begin():
            osmajor = OSMajor.lazy_create(osmajor=distro_data["osmajor"])
        # ... but osversion is new
        distro_data["osminor"] = "6969"
        self.add_distro_trees_concurrently(distro_data, distro_data)

    @pytest.mark.real_commits
    def test_concurrent_new_osmajor(self):
        distro_data = self.distro_data.copy()
        # ensure osmajor is new
        distro_data["osmajor"] = "ConcurrentEnterpriseLinux6"
        self.add_distro_trees_concurrently(distro_data, distro_data)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173368
    def test_empty_osmajor_is_invalid(self):
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        distro_data = self.distro_data.copy()
        # set osmajor empty
        distro_data["osmajor"] = ""
        try:
            self.server.labcontrollers.add_distro_tree(distro_data)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("OSMajor cannot be empty", e.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173368
    def test_empty_name_is_invalid(self):
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        distro_data = self.distro_data.copy()
        # set distro name empty
        distro_data["name"] = ""
        try:
            self.server.labcontrollers.add_distro_tree(distro_data)
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertIn("Distro name cannot be empty", e.faultString)


class GetDistroTreesXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.lc.user.password = "logmein"
            self.other_lc = data_setup.create_labcontroller()
        self.server = self.get_server()

    def test_get_all_distro_trees(self):
        with session.begin():
            # one distro which is in the lab
            dt_in = data_setup.create_distro_tree(lab_controllers=[self.other_lc, self.lc])
            # ... and another which is not
            dt_out = data_setup.create_distro_tree(lab_controllers=[self.other_lc])
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        result = self.server.labcontrollers.get_distro_trees()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["distro_tree_id"], dt_in.id)
        for lc, url in result[0]["available"]:
            self.assertEqual(lc, self.lc.fqdn)

    def test_filter_by_arch(self):
        with session.begin():
            # one distro which has the desired arch
            dt_in = data_setup.create_distro_tree(
                arch="i386", lab_controllers=[self.other_lc, self.lc]
            )
            # ... and another which does not
            dt_out = data_setup.create_distro_tree(
                arch="ppc64", lab_controllers=[self.other_lc, self.lc]
            )
        self.server.auth.login_password(self.lc.user.user_name, "logmein")
        result = self.server.labcontrollers.get_distro_trees({"arch": ["i386", "x86_64"]})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["distro_tree_id"], dt_in.id)


class CommandQueueXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.lc.user.password = "logmein"
        self.server = self.get_server()
        self.server.auth.login_password(self.lc.user.user_name, "logmein")

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_queued_commands_with_user_defined_metadata(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            installation = Installation(
                tree_url="ftp://dummylab.example.com/distros/MyAwesomeLinux1/",
                initrd_path="pxeboot/initrd",
                kernel_path="pxeboot/vmlinuz",
                arch=Arch.by_name("i386"),
                system=system,
                kernel_options="anwesha",
            )
            system.configure_netboot(installation=installation, service="testdata")
        queued_commands = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(queued_commands[1]["action"], "configure_netboot")
        self.assertEqual(queued_commands[1]["fqdn"], system.fqdn)
        self.assertEqual(queued_commands[1]["netboot"]["arch"], "i386")
        self.assertEqual(queued_commands[1]["netboot"]["distro_tree_id"], None)
        self.assertEqual(
            queued_commands[1]["netboot"]["kernel_url"],
            "ftp://dummylab.example.com/distros/MyAwesomeLinux1/pxeboot/vmlinuz",
        )
        self.assertEqual(
            queued_commands[1]["netboot"]["initrd_url"],
            "ftp://dummylab.example.com/distros/MyAwesomeLinux1/pxeboot/initrd",
        )
        self.assertEqual(queued_commands[1]["netboot"]["kernel_options"], "anwesha")

    def setup_system_with_queued_commands(self):
        with session.begin():
            system = data_setup.create_system(
                arch=["i386", "x86_64"],
                lab_controller=self.lc,
                status=SystemStatus.automated,
                shared=True,
            )
            distro_tree = data_setup.create_distro_tree(osmajor="Fedora20")
            installation = Installation(distro_tree=distro_tree, system=system, kernel_options="")
            system.configure_netboot(installation=installation, service="testdata")
            system.action_power(action="reboot", installation=installation, service="testdata")
            session.flush()
            self.assertEqual(4, len(system.command_queue))
        return system

    def test_obeys_max_running_commands_limit(self):
        with session.begin():
            for _ in range(15):
                system = data_setup.create_system(lab_controller=self.lc)
                system.action_power(action="on", service="testdata")
        commands = self.server.labcontrollers.get_queued_command_details()
        # 10 is the configured limit in server-test.cfg
        self.assertEqual(len(commands), 10, commands)

    def test_clear_running_commands(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            command = Command(
                user=None, service="testdata", action="on", status=CommandStatus.running
            )
            system.command_queue.append(command)
            other_system = data_setup.create_system()
            other_command = Command(
                user=None, service="testdata", action="on", status=CommandStatus.running
            )
            other_system.command_queue.append(other_command)
        self.server.labcontrollers.clear_running_commands("Staleness")
        with session.begin():
            session.refresh(command)
            self.assertEqual(command.status, CommandStatus.aborted)
            self.assertIsNone(command.start_time)
            self.assertIsNone(command.finish_time)
            self.assertEqual(other_command.status, CommandStatus.running)

    def test_stale_running_command_in_own_lab_aborts_its_recipe(self):
        with session.begin():
            job = data_setup.create_job()
            recipe = job.recipesets[0].recipes[0]
            system = data_setup.create_system(lab_controller=self.lc)
            data_setup.mark_recipe_waiting(recipe, system=system)
            command = Command(
                user=None, service="testdata", action="on", status=CommandStatus.running
            )
            command.installation = recipe.installation
            command.queue_time = utcnow() - datetime.timedelta(days=1, minutes=1)
            system.command_queue.append(command)

        self.server.labcontrollers.clear_running_commands("Staleness")
        with session.begin():
            session.expire_all()
            self.assertEqual(command.status, CommandStatus.aborted)
            self.assertEqual(command.error_message, "Staleness")
            self.assertEqual(recipe.tasks[0].status, TaskStatus.aborted)

    def test_purge_stale_running_commands(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(osmajor="Fedora20")

            # Helper to build the commands
            def _make_command(lc, creation_date=None):
                job = data_setup.create_job(distro_tree=distro_tree)
                recipe = job.recipesets[0].recipes[0]
                system = data_setup.create_system(lab_controller=lc)
                data_setup.mark_recipe_waiting(recipe, system=system)
                command = Command(
                    user=None, service="testdata", action="on", status=CommandStatus.running
                )
                command.installation = recipe.installation
                if creation_date is not None:
                    command.queue_time = creation_date
                system.command_queue.append(command)
                return recipe.tasks[0], command

            # Normal command for the current LC
            recent_task, recent_command = _make_command(lc=self.lc)
            # Old command for a different LC
            other_lc = data_setup.create_labcontroller()
            backdated = utcnow()
            backdated -= datetime.timedelta(days=1, minutes=1)
            old_task, old_command = _make_command(lc=other_lc, creation_date=backdated)

        self.server.labcontrollers.clear_running_commands("Staleness")
        with session.begin():
            session.expire_all()
            # Recent commands have their callback invoked
            self.assertEqual(recent_command.status, CommandStatus.aborted)
            self.assertEqual(recent_task.status, TaskStatus.aborted)
            # Stale commands just get dropped on the floor
            self.assertEqual(old_command.status, CommandStatus.aborted)
            self.assertEqual(old_task.status, TaskStatus.waiting)

    def test_add_completed_command(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            fqdn = system.fqdn
        queued = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(len(queued), 0, queued)
        expected = "Arbitrary command!"
        self.server.labcontrollers.add_completed_command(fqdn, expected)
        queued = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(len(queued), 0, queued)
        with session.begin():
            completed = list(Command.query.join(Command.system).filter(System.fqdn == fqdn))
            self.assertEqual(len(completed), 1, completed)
            self.assertEqual(completed[0].action, expected)
            assert_datetime_within(
                completed[0].start_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow(),
            )
            assert_datetime_within(
                completed[0].finish_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow(),
            )

    def test_automated_system_marked_broken_on_power_failure(self):
        with session.begin():
            automated_system = data_setup.create_system(
                fqdn="broken1.example.org", lab_controller=self.lc, status=SystemStatus.automated
            )
            automated_system.action_power("on")
            command = automated_system.command_queue[0]
        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id, "needs moar powa")
        with session.begin():
            session.refresh(automated_system)
            self.assertEqual(automated_system.status, SystemStatus.broken)
            system_activity = automated_system.activity[0]
            self.assertEqual(system_activity.action, "on")
            self.assertTrue(system_activity.new_value.startswith("Failed"))

    # https://bugzilla.redhat.com/show_bug.cgi?id=916302
    def test_system_not_marked_broken_for_failed_interrupt_commands(self):
        """The recipe is not aborted if the action command is interrupt which is
        only supported by ipmilan power types."""
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc, status=SystemStatus.automated)
            system.action_power("interrupt")
            command = system.command_queue[0]

        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id, "needs moar powa")
        with session.begin():
            self.assertEqual(SystemStatus.automated, system.status)
            self.assertNotEqual(SystemStatus.broken, system.status)

    # https://bugzilla.redhat.com/show_bug.cgi?id=720672
    def test_manual_system_status_not_changed_on_power_failure(self):
        with session.begin():
            manual_system = data_setup.create_system(
                fqdn="broken2.example.org", lab_controller=self.lc, status=SystemStatus.manual
            )
            manual_system.action_power("on")
            command = manual_system.command_queue[0]
        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id, "needs moar powa")
        with session.begin():
            session.refresh(manual_system)
            self.assertEqual(manual_system.status, SystemStatus.manual)
            system_activity = manual_system.activity[0]
            self.assertEqual(system_activity.action, "on")
            self.assertTrue(system_activity.new_value.startswith("Failed"))

    def test_broken_power_aborts_recipe(self):
        # Start a recipe, let it be provisioned, mark the power command as failed,
        # and the recipe should be aborted.
        with session.begin():
            job = data_setup.create_job()
            recipe = job.recipesets[0].recipes[0]
            data_setup.mark_recipe_scheduled(recipe, lab_controller=self.lc)
            recipe.provision()
            recipe.waiting()
            system = recipe.resource.system
            command = system.command_queue[0]
            self.assertEqual(command.action, "on")

        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id, "needs moar powa")

        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(recipe.status, TaskStatus.aborted)

    def test_abort_commands(self):
        with session.begin():
            job = data_setup.create_job()
            recipe = job.recipesets[0].recipes[0]
            data_setup.mark_recipe_scheduled(recipe, lab_controller=self.lc)
            recipe.provision()
            system = recipe.resource.system
            self.assertEqual(4, len(system.command_queue))

        for command in system.command_queue:
            self.server.labcontrollers.mark_command_running(command.id)
        running_command_ids = self.server.labcontrollers.get_running_command_ids()
        self.assertEqual(4, len(running_command_ids))
        for id in running_command_ids:
            self.server.labcontrollers.mark_command_aborted(id, "Command orphaned, aborting")
        self.assertEqual(0, len(self.server.labcontrollers.get_running_command_ids()))

        with session.begin():
            session.expire_all()
            for command in system.command_queue:
                self.assertEqual(CommandStatus.aborted, command.status)

    def test_failure_in_configure_netboot_aborts_recipe(self):
        with session.begin():
            job = data_setup.create_job()
            recipe = job.recipesets[0].recipes[0]
            data_setup.mark_recipe_scheduled(recipe, lab_controller=self.lc)
            recipe.provision()
            recipe.waiting()
            system = recipe.resource.system
            command = system.command_queue[2]
            self.assertEqual(command.action, "configure_netboot")

        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id, "oops it borked")

        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(recipe.status, TaskStatus.aborted)

    def test_netboot_config_arch(self):
        with session.begin():
            system = data_setup.create_system(
                arch=["i386", "x86_64"],
                lab_controller=self.lc,
                status=SystemStatus.automated,
                shared=True,
            )
            distro_tree = data_setup.create_distro_tree(osmajor="Fedora20")
            installation = Installation(
                distro_tree=distro_tree, system=system, arch=Arch.by_name("i386"), kernel_options=""
            )
            system.configure_netboot(installation=installation, service="testdata")
        queued_commands = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(queued_commands[1]["action"], "configure_netboot")
        self.assertEqual(queued_commands[1]["fqdn"], system.fqdn)
        self.assertEqual(queued_commands[1]["netboot"]["arch"], "i386")
        self.assertEqual(queued_commands[1]["netboot"]["distro_tree_id"], distro_tree.id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1322235
    def test_s390_configure_netboot_commands_use_ftp_urls(self):
        with session.begin():
            system = data_setup.create_system(arch="s390x", lab_controller=self.lc)
            distro_tree = data_setup.create_distro_tree(
                osmajor="Fedora23",
                arch="s390x",
                lab_controllers=[self.lc],
                urls=[
                    "http://mylabmirror.example.invalid/Fedora23/s390x/",
                    "ftp://mylabmirror.example.invalid/Fedora23/s390x/",
                ],
            )
            installation = Installation(
                distro_tree=distro_tree,
                system=system,
                kernel_options="",
                arch=Arch.by_name("s390x"),
                initrd_path="pxeboot/initrd",
                kernel_path="pxeboot/vmlinuz",
            )
            system.configure_netboot(installation=installation, service="testdata")
        queued_commands = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(queued_commands[1]["action"], "configure_netboot")
        self.assertEqual(queued_commands[1]["fqdn"], system.fqdn)
        self.assertEqual(queued_commands[1]["netboot"]["arch"], "s390x")
        self.assertEqual(
            queued_commands[1]["netboot"]["kernel_url"],
            "ftp://mylabmirror.example.invalid/Fedora23/s390x/pxeboot/vmlinuz",
        )
        self.assertEqual(
            queued_commands[1]["netboot"]["initrd_url"],
            "ftp://mylabmirror.example.invalid/Fedora23/s390x/pxeboot/initrd",
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1568217
    def test_netboot_parameters_for_pre_beaker_25_recipes(self):
        with session.begin():
            job = data_setup.create_job(arch="s390x")
            recipe = job.recipesets[0].recipes[0]
            data_setup.mark_recipe_scheduled(recipe, lab_controller=self.lc)
            recipe.provision()
            recipe.waiting()
            # Recipes which were provisioned prior to Beaker 25 but still had
            # queued commands at the time of the upgrade, will be missing
            # values for these newer columns.
            recipe.installation.tree_url = None
            recipe.installation.initrd_path = None
            recipe.installation.kernel_path = None
            recipe.installation.distro_name = None
            recipe.installation.osmajor = None
            recipe.installation.osminor = None
            recipe.installation.variant = None
            recipe.installation.arch = None
        queued_commands = self.server.labcontrollers.get_queued_command_details()
        self.assertEqual(queued_commands[1]["action"], "configure_netboot")
        self.assertEqual(queued_commands[1]["netboot"]["arch"], "s390x")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1348018
    def test_after_reboot_watchdog_killtime_extended(self):
        with session.begin():
            job = data_setup.create_job()
            recipe = job.recipesets[0].recipes[0]
            system = data_setup.create_system(lab_controller=self.lc)
            data_setup.mark_recipe_scheduled(recipe, system=system)
            recipe.provision()
            recipe.waiting()

        def step_by_one_cmd(cmd, action):
            self.assertEqual(cmd.action, action)
            self.server.labcontrollers.mark_command_running(cmd.id)
            self.server.labcontrollers.mark_command_completed(cmd.id)

        with session.begin():
            on, off, configure_netboot, clear_logs = system.command_queue

        step_by_one_cmd(clear_logs, "clear_logs")
        with session.begin():
            session.refresh(recipe.watchdog)
            self.assertIsNone(recipe.watchdog.kill_time)

        step_by_one_cmd(configure_netboot, "configure_netboot")
        with session.begin():
            session.refresh(recipe.watchdog)
            self.assertIsNone(recipe.watchdog.kill_time)

        step_by_one_cmd(off, "off")
        with session.begin():
            session.refresh(recipe.watchdog)
            self.assertIsNone(recipe.watchdog.kill_time)

        step_by_one_cmd(on, "on")

        with session.begin():
            session.refresh(recipe.watchdog)
            self.assertIsNotNone(recipe.watchdog.kill_time)
            assert_datetime_within(
                recipe.watchdog.kill_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow() + datetime.timedelta(seconds=3000),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1366442
    def test_initial_watchdog_killtime_based_on_first_task(self):
        with session.begin():
            long_task = data_setup.create_task(avg_time=604800)
            recipe = data_setup.create_recipe(task_list=[long_task])
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe, lab_controller=self.lc)
            system = recipe.resource.system
            recipe.provision()
            recipe.waiting()
        with session.begin():
            cmd = system.command_queue[0]
        self.assertEqual(cmd.action, "on")
        self.server.labcontrollers.mark_command_running(cmd.id)
        self.server.labcontrollers.mark_command_completed(cmd.id)
        with session.begin():
            session.refresh(recipe.watchdog)
            self.assertIsNotNone(recipe.watchdog.kill_time)
            assert_datetime_within(
                recipe.watchdog.kill_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow() + datetime.timedelta(seconds=604800 + 1800),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_start_time_is_recorded(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            system.action_power("on")
            command = system.command_queue[0]
        self.server.labcontrollers.mark_command_running(command.id)
        with session.begin():
            session.refresh(command)
            self.assertEqual(command.status, CommandStatus.running)
            assert_datetime_within(
                command.start_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow(),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_finish_time_is_recorded(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            system.action_power("on")
            command = system.command_queue[0]
        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_completed(command.id)
        with session.begin():
            session.refresh(command)
            self.assertEqual(command.status, CommandStatus.completed)
            assert_datetime_within(
                command.finish_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow(),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_finish_time_is_recorded_for_failures(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lc)
            system.action_power("on")
            command = system.command_queue[0]
        self.server.labcontrollers.mark_command_running(command.id)
        self.server.labcontrollers.mark_command_failed(command.id)
        with session.begin():
            session.refresh(command)
            self.assertEqual(command.status, CommandStatus.failed)
            assert_datetime_within(
                command.finish_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow(),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_off_and_on_commands_abort_if_configure_netboot_fails(self):
        system = self.setup_system_with_queued_commands()
        with session.begin():
            on, off, configure_netboot, clear_logs = system.command_queue
        self.assertEqual("clear_logs", clear_logs.action)
        self.assertEqual("configure_netboot", configure_netboot.action)
        self.assertEqual("off", off.action)
        self.assertEqual("on", on.action)

        self.server.labcontrollers.mark_command_running(clear_logs.id)
        self.server.labcontrollers.mark_command_completed(clear_logs.id)
        self.server.labcontrollers.mark_command_running(configure_netboot.id)
        self.server.labcontrollers.mark_command_failed(configure_netboot.id)

        with session.begin():
            session.expire_all()

            # Check that on and off are marked as aborted
            self.assertEqual(CommandStatus.aborted, off.status)
            self.assertEqual(CommandStatus.aborted, on.status)

            # verify that other commands do not change to aborted
            self.assertEqual(CommandStatus.completed, clear_logs.status)
            self.assertEqual(CommandStatus.failed, configure_netboot.status)
