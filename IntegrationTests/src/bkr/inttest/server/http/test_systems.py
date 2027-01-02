# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
import threading
import uuid

import pytest
import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, assertions, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.jobs.schemas import SubmitInventoryJobRequest
from bkr.server.jobs.service import submit_inventory_job
from bkr.server.model import (
    Cpu,
    Disk,
    Hypervisor,
    PowerType,
    ReleaseAction,
    SystemPermission,
    SystemStatus,
)

_PERMISSIONS = {
    "can_change_fqdn",
    "can_add_to_pool",
    "can_change_owner",
    "can_edit_policy",
    "can_change_notify_cc",
    "can_change_status",
    "can_change_type",
    "can_change_hardware",
    "can_change_power",
    "can_change_notes",
    "can_view_power",
    "can_power",
    "can_configure_netboot",
    "can_take",
    "can_return",
    "can_borrow",
    "can_lend",
    "can_return_loan",
    "can_reserve",
}
_DETAILS = _PERMISSIONS | {
    "id",
    "fqdn",
    "lab_controller_id",
    "possible_lab_controllers",
    "possible_osmajors",
    "owner",
    "notify_cc",
    "status",
    "possible_statuses",
    "status_reason",
    "type",
    "possible_types",
    "arches",
    "possible_arches",
    "kernel_type",
    "possible_kernel_types",
    "location",
    "lender",
    "release_action",
    "possible_release_actions",
    "reprovision_distro_tree",
    "has_power",
    "has_console",
    "created_date",
    "hardware_scan_date",
    "hypervisor",
    "possible_hypervisors",
    "model",
    "vendor",
    "serial_number",
    "mac_address",
    "memory",
    "numa_nodes",
    "cpu_model_name",
    "disk_space",
    "disk_count",
    "queue_size",
    "pools",
    "disks",
    "notes",
    "in_progress_scan",
    "active_access_policy",
    "recipes_run_past_week",
    "recipes_aborted_past_week",
    "status_since",
    "current_reservation",
    "previous_reservation",
    "current_loan",
    "access_policy",
    "can_remove_from_pool",
}
_POWER = {
    "power_type",
    "power_address",
    "power_user",
    "power_password",
    "power_id",
    "power_quiescent_period",
    "possible_power_types",
}


class IpxeScriptHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller(fqdn="lab.ipxescript.httptest")

    def test_unknown_uuid(self):
        response = requests.get(get_server_base() + "systems/by-uuid/%s/ipxe-script" % uuid.uuid4())
        self.assertEqual(response.status_code, 404)

    def test_invalid_uuid(self):
        response = requests.get(get_server_base() + "systems/by-uuid/blerg/ipxe-script")
        self.assertEqual(response.status_code, 404)

    def test_recipe_not_provisioned_yet(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe, virt=True, lab_controller=self.lc)
            # VM is created but recipe.provision() hasn't been called yet
        response = requests.get(
            get_server_base() + "systems/by-uuid/%s/ipxe-script" % recipe.resource.instance_id
        )
        self.assertEqual(response.status_code, 503)

    def test_lab_incompatible_URLs(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="x86_64",
                osmajor="Fedora20",
                lab_controllers=[self.lc],
                urls=["nfs://example.nfs.test:/path/to/os"],
            )
            recipe = data_setup.create_recipe(distro_tree=distro_tree)
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_waiting(recipe, virt=True, lab_controller=self.lc)
        response = requests.get(
            get_server_base() + "systems/by-uuid/%s/ipxe-script" % recipe.resource.instance_id
        )
        self.assertEqual(response.status_code, 404)
        self.assertMultiLineEqual(
            response.json()["detail"],
            "Lab lab.ipxescript.httptest does not provide HTTP or FTP URLs for distro tree: %s"
            % distro_tree.id,
        )

    def test_recipe_provision_with_custom_distro(self):
        with session.begin():
            recipe = data_setup.create_recipe(custom_distro=True)
            self.assertIsNone(recipe.distro_tree)
            recipe.installation.tree_url = "http://mydistro.dummylab.test/os/"
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_waiting(recipe, virt=True, lab_controller=self.lc)
        response = requests.get(
            get_server_base() + "systems/by-uuid/%s/ipxe-script" % recipe.resource.instance_id
        )
        response.raise_for_status()
        self.assertMultiLineEqual(
            response.text,
            """#!ipxe
kernel http://mydistro.dummylab.test/os/pxeboot/vmlinuz console=tty0 console=ttyS0,115200n8 inst.ks=%s noverifyssl netboot_method=ipxe
initrd http://mydistro.dummylab.test/os/pxeboot/initrd
boot
"""
            % recipe.installation.rendered_kickstart.link,
        )

    def test_recipe_provision_with_custom_distro_and_incompatible_url(self):
        with session.begin():
            recipe = data_setup.create_recipe(custom_distro=True)
            self.assertIsNone(recipe.distro_tree)
            recipe.installation.tree_url = "nfs://mydistro.dummylab.test:/os/"
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_waiting(recipe, virt=True, lab_controller=self.lc)
        response = requests.get(
            get_server_base() + "systems/by-uuid/%s/ipxe-script" % recipe.resource.instance_id
        )
        self.assertEqual(response.status_code, 404)
        self.assertMultiLineEqual(
            response.json()["detail"],
            "Given tree URL nfs://mydistro.dummylab.test:/os/ incompatible with iPXE",
        )

    def test_recipe_provisioned(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="x86_64",
                osmajor="Fedora20",
                lab_controllers=[self.lc],
                urls=[
                    "nfs://example.nfs.test:/path/to/os",
                    "http://example.com/ipxe-test/F20/x86_64/os/",
                ],
            )
            recipe = data_setup.create_recipe(distro_tree=distro_tree)
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_waiting(recipe, virt=True, lab_controller=self.lc)
        response = requests.get(
            get_server_base() + "systems/by-uuid/%s/ipxe-script" % recipe.resource.instance_id
        )
        response.raise_for_status()
        self.assertEqual(
            response.text,
            """#!ipxe
kernel http://example.com/ipxe-test/F20/x86_64/os/pxeboot/vmlinuz console=tty0 console=ttyS0,115200n8 ks=%s ksdevice=bootif noverifyssl netboot_method=ipxe
initrd http://example.com/ipxe-test/F20/x86_64/os/pxeboot/initrd
boot
"""
            % recipe.installation.rendered_kickstart.link,
        )


class SystemHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for systems: /systems/<fqdn>.

    Note that other system-related HTTP APIs are tested elsewhere
    (e.g. /systems/<fqdn>/commands/ in test_system_commands.py).
    """

    maxDiff = None

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.lab_controller = data_setup.create_labcontroller()
            self.system = data_setup.create_system(
                owner=self.owner, shared=False, lab_controller=self.lab_controller
            )
            self.policy = self.system.custom_access_policy
            self.policy.add_rule(everybody=True, permission=SystemPermission.reserve)
            self.privileged_group = data_setup.create_group()
            self.policy.add_rule(
                group=self.privileged_group, permission=SystemPermission.edit_system
            )

    def test_get_system(self):
        response = requests.get(
            get_server_base() + "/systems/%s/" % self.system.fqdn,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["fqdn"], self.system.fqdn)

    def test_get_system_with_running_hardware_scan_recipe(self):
        # The bug was a circular reference from system -> recipe -> system
        # which caused JSON serialization to fail.
        with session.begin():
            data_setup.create_distro_tree(lab_controllers=[self.lab_controller])
            session.flush()
            submit_inventory_job(
                session, SubmitInventoryJobRequest(fqdn=self.system.fqdn), user=self.owner
            )
            recipe = self.system.find_current_hardware_scan_recipe()
            data_setup.mark_recipe_running(recipe, system=self.system)
        response = requests.get(
            get_server_base() + "/systems/%s/" % self.system.fqdn,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        in_progress_scan = response.json()["in_progress_scan"]
        self.assertEqual(in_progress_scan["recipe_id"], recipe.id)
        self.assertEqual(in_progress_scan["status"], "Running")
        self.assertEqual(in_progress_scan["job_id"], recipe.recipeset.job.t_id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1386074
    def test_get_system_returns_correct_id(self):
        # The bug was that Power.id was overwriting System.id.
        with session.begin():
            # The bug is not observable if the system and power rows both
            # happen to have the same id, which is likely in the test suite
            # since we always create system and power rows together. Create
            # a throwaway system row without power, to ensure the autoincrement
            # ids are not in sync.
            data_setup.create_system(with_power=False)
            system = data_setup.create_system(owner=self.owner)
            self.assertNotEqual(system.id, system.power.id)
            # The bug is only observable to users with access to view power settings.
            self.assertTrue(system.can_view_power(self.owner))
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = s.get(
            get_server_base() + "/systems/%s/" % system.fqdn, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["id"], system.id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1386074
    def test_updating_power_returns_correct_id(self):
        # The bug was that Power.id was overwriting System.id
        with session.begin():
            system = data_setup.create_system(with_power=False, owner=self.owner)
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"power_type": "ilo", "power_address": "nowhere"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["id"], system.id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1206033
    def test_system_details_includes_disks(self):
        with session.begin():
            disk = Disk(model="Seagate Old", size=1024, sector_size=512, phys_sector_size=512)
            session.add(disk)
            self.system.disks.append(disk)

        expected = [
            {
                "phys_sector_size": disk.phys_sector_size,
                "sector_size": disk.sector_size,
                "size": disk.size,
                "model": disk.model,
            }
        ]

        response = requests.get(get_server_base() + "systems/%s" % self.system.fqdn)

        self.assertIn("disks", response.json())
        self.assertEqual(expected, response.json()["disks"])

    def test_set_active_policy_from_pool(self):
        with session.begin():
            user = data_setup.create_user()
            pool = data_setup.create_system_pool()
            pool.systems.append(self.system)
            pool.access_policy.add_rule(permission=SystemPermission.edit_system, user=user)

        with session.begin():
            self.assertFalse(
                self.system.active_access_policy.grants(user, SystemPermission.edit_system)
            )

        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn,
            session=s,
            data={"active_access_policy": {"pool_name": pool.name}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(
                self.system.active_access_policy.grants(user, SystemPermission.edit_system)
            )

        # attempt to set active policy to a pool policy when the system
        # is not in the pool
        with session.begin():
            pool = data_setup.create_system_pool()
            session.expire_all()
        response = patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn,
            session=s,
            data={"active_access_policy": {"pool_name": pool.name}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "To use a pool policy, the system must be in the pool first"
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1206034
    def test_system_details_includes_cpus(self):
        with session.begin():
            cpu = Cpu(
                cores=5,
                family=6,
                model=7,
                model_name="Intel",
                flags=["beer", "frob"],
                processors=6,
                sockets=2,
                speed=24,
                stepping=2,
                vendor="Transmeta",
            )
            session.add(cpu)
            self.system.cpu = cpu

        response = requests.get(get_server_base() + "systems/%s" % self.system.fqdn)
        json = response.json()
        self.assertEqual(["beer", "frob"], json["cpu_flags"])
        self.assertEqual(5, json["cpu_cores"])
        self.assertEqual(6, json["cpu_family"])
        self.assertEqual(7, json["cpu_model"])
        self.assertEqual("Intel", json["cpu_model_name"])
        self.assertEqual(True, json["cpu_hyper"])
        self.assertEqual(6, json["cpu_processors"])
        self.assertEqual(2, json["cpu_sockets"])
        self.assertEqual(24, json["cpu_speed"])
        self.assertEqual(2, json["cpu_stepping"])
        self.assertEqual("Transmeta", json["cpu_vendor"])

    def test_set_active_policy_to_custom_policy(self):
        with session.begin():
            user1 = data_setup.create_user()
            user2 = data_setup.create_user()
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.edit_system, user=user1
            )
            pool = data_setup.create_system_pool()
            pool.access_policy.add_rule(permission=SystemPermission.edit_system, user=user2)
            self.system.active_access_policy = pool.access_policy

        with session.begin():
            self.assertFalse(
                self.system.active_access_policy.grants(user1, SystemPermission.edit_system)
            )
            self.assertTrue(
                self.system.active_access_policy.grants(user2, SystemPermission.edit_system)
            )

        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn,
            session=s,
            data={"active_access_policy": {"custom": True}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(
                self.system.active_access_policy.grants(user1, SystemPermission.edit_system)
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=980352
    def test_condition_report_length_is_enforced(self):
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn,
            session=s,
            data={"status": "Broken", "status_reason": "reallylong" * 500},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "System condition report is longer than 4000 characters"
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_can_update_active_access_policy_with_edit_policy_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system()
            system.custom_access_policy.add_rule(permission=SystemPermission.edit_policy, user=user)
            pool = data_setup.create_system_pool(systems=[system])
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"active_access_policy": {"pool_name": pool.name}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(system.active_access_policy, pool.access_policy)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_cannot_update_active_access_policy_with_edit_system_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system()
            system.custom_access_policy.add_rule(permission=SystemPermission.edit_system, user=user)
            pool = data_setup.create_system_pool(systems=[system])
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"active_access_policy": {"pool_name": pool.name}},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit system access policy", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_cannot_update_system_details_with_edit_policy_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system()
            system.custom_access_policy.add_rule(permission=SystemPermission.edit_policy, user=user)
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"fqdn": "newfqdn"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit system", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_records_activity_on_changing_access_policy(self):
        with session.begin():
            system = data_setup.create_system()
            pool = data_setup.create_system_pool()
            pool.systems.append(system)
        # change the system active access policy to pool access policy
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"active_access_policy": {"pool_name": pool.name}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(system.active_access_policy, pool.access_policy)
            self.assertEqual(system.activity[-1].field_name, "Active Access Policy")
            self.assertEqual(system.activity[-1].action, "Changed")
            self.assertEqual(system.activity[-1].old_value, "Custom access policy")
            self.assertEqual(system.activity[-1].new_value, "Pool policy: %s" % str(pool))
        # change the system active access policy back to custom access policy
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"active_access_policy": {"custom": True}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(system.active_access_policy, system.custom_access_policy)
            self.assertEqual(system.activity[-2].field_name, "Active Access Policy")
            self.assertEqual(system.activity[-2].action, "Changed")
            self.assertEqual(system.activity[-2].old_value, "Pool policy: %s" % str(pool))
            self.assertEqual(system.activity[-2].new_value, "Custom access policy")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290273
    def test_updating_access_policy_with_no_change_should_not_record_activity(self):
        with session.begin():
            system = data_setup.create_system()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"active_access_policy": {"custom": True}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(system.active_access_policy, system.custom_access_policy)
            self.assertEqual(system.activity, [])

    #  https://bugzilla.redhat.com/show_bug.cgi?id=1323885
    def test_update_lab_controller_with_lab_controller_object(self):
        with session.begin():
            system = data_setup.create_system()
            lc = data_setup.create_labcontroller()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"lab_controller": {"fqdn": lc.fqdn}},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(system.lab_controller, lc)
            self.assertEqual(system.activity[-1].field_name, "Lab Controller")
            self.assertEqual(system.activity[-1].action, "Changed")
            self.assertEqual(system.activity[-1].old_value, None)
            self.assertEqual(system.activity[-1].new_value, lc.fqdn)

    # https://bugzilla.redhat.com/show_bug.cgi?id=664482
    def test_cannot_change_lab_controller_while_system_in_use(self):
        with session.begin():
            system = data_setup.create_system(
                lab_controller=self.lab_controller, status=SystemStatus.manual
            )
            system.reserve_manually(service="testdata", user=data_setup.create_user())
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"lab_controller_id": None},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"],
            "Unable to change lab controller while system is in use (return the system first)",
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1387109
    def test_can_set_zero_quiescent_period(self):
        with session.begin():
            system = data_setup.create_system()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"power_quiescent_period": 0},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(system.power.power_quiescent_period, 0)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_give_to_deleted_user(self):
        with session.begin():
            system = data_setup.create_system()
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"owner": {"user_name": deleted_user.user_name}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot change owner to deleted user %s" % deleted_user.user_name,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1591391
    def test_system_owner_username_is_truncated(self):
        with session.begin():
            system = data_setup.create_system()
            max_new_value_length = 60
            long_username = "z" * max_new_value_length + "s"
            user_with_long_username = data_setup.create_user(user_name=long_username)
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "systems/%s/" % system.fqdn,
            session=s,
            data={"owner": {"user_name": user_with_long_username.user_name}},
        )
        self.assertEqual(response.status_code, 200)
        with session.begin():
            self.assertEqual(system.activity[0].field_name, "Owner")
            self.assertEqual(system.activity[0].action, "Changed")
            self.assertEqual(system.activity[0].new_value, "z" * max_new_value_length)

    def patch_system(self, data):
        s = requests.Session()
        requests_login(s)
        return patch_json(
            get_server_base() + "systems/%s/" % self.system.fqdn, session=s, data=data
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=747086
    def test_rename_system_no_lc(self):
        with session.begin():
            self.system.status = SystemStatus.manual
            self.system.lab_controller = None
        response = self.patch_system({"fqdn": "zx81.example.com"})
        response.raise_for_status()
        self.assertEqual(response.headers["Location"], get_server_base() + "view/zx81.example.com")
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.fqdn, "zx81.example.com")

    def test_rename_system_duplicate(self):
        with session.begin():
            existing = data_setup.create_system(fqdn="existingsystem.test-systems")
        response = self.patch_system({"fqdn": existing.fqdn})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "System %s already exists" % existing.fqdn)

    # https://bugzilla.redhat.com/show_bug.cgi?id=683003
    def test_forces_fqdn_to_lowercase(self):
        self.patch_system({"fqdn": "LooOOool"}).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.fqdn, "looooool")

    def test_update_system(self):
        orig_date_modified = datetime.datetime(2020, 1, 1)
        with session.begin():
            self.system.date_modified = orig_date_modified
        self.patch_system(
            {
                "vendor": "Sinclair",
                "model": "ZX80",
                "serial_number": "12345",
                "mac_address": "aa:bb:cc:dd:ee:ff",
                "hypervisor": "KVM",
            }
        ).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.vendor, "Sinclair")
            self.assertEqual(self.system.model, "ZX80")
            self.assertEqual(self.system.serial, "12345")
            self.assertEqual(self.system.mac_address, "aa:bb:cc:dd:ee:ff")
            self.assertEqual(self.system.hypervisor, Hypervisor.by_name("KVM"))
            self.assertGreater(self.system.date_modified, orig_date_modified)

    # https://bugzilla.redhat.com/show_bug.cgi?id=749441
    def test_mac_address_with_unicode(self):
        bad_mac_address = "aяяяяяяяяяяяяяяяяя"
        response = self.patch_system({"mac_address": bad_mac_address})
        response.raise_for_status()
        self.assertEqual(response.json()["mac_address"], bad_mac_address)
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.mac_address, bad_mac_address)

    def test_change_status(self):
        orig_date_modified = datetime.datetime(2020, 1, 1)
        with session.begin():
            self.system.date_modified = orig_date_modified
            self.system.status_durations[0].start_time = orig_date_modified
        self.patch_system({"status": "Broken"}).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.status, SystemStatus.broken)
            self.assertEqual(len(self.system.status_durations), 2)
            self.assertEqual(self.system.status_durations[0].status, SystemStatus.broken)
            assertions.assert_datetime_within(
                self.system.status_durations[0].start_time,
                tolerance=datetime.timedelta(seconds=60),
                reference=utcnow(),
            )
            self.assertIsNone(self.system.status_durations[0].finish_time)
            self.assertIsNotNone(self.system.status_durations[1].finish_time)
            assertions.assert_durations_not_overlapping(self.system.status_durations)
            self.assertGreater(self.system.date_modified, orig_date_modified)

    # https://bugzilla.redhat.com/show_bug.cgi?id=746774
    def test_change_status_with_same_timestamps(self):
        # create two SystemStatusDuration rows with the same timestamp
        # (that is, within the same second)
        with session.begin():
            self.system.status = SystemStatus.removed
            session.flush()
            self.system.status = SystemStatus.automated
        self.patch_system({"status": "Broken"}).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.status, SystemStatus.broken)

    def test_add_and_remove_arch(self):
        orig_date_modified = datetime.datetime(2020, 1, 1)
        for arches in (["i386", "s390"], ["s390"]):
            with session.begin():
                self.system.date_modified = orig_date_modified
            self.patch_system({"arches": arches}).raise_for_status()
            with session.begin():
                session.expire_all()
                self.assertEqual(sorted(a.arch for a in self.system.arch), arches)
                self.assertGreater(self.system.date_modified, orig_date_modified)

    def test_change_owner(self):
        with session.begin():
            new_owner = data_setup.create_user()
        self.patch_system({"owner": {"user_name": new_owner.user_name}}).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.owner, new_owner)

    def test_cannot_set_owner_to_invalid_user(self):
        response = self.patch_system({"owner": {"user_name": "$!7676"}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "No such user $!7676")

    def test_unprivileged_user_cannot_see_power_settings(self):
        with session.begin():
            self.system.power.power_passwd = "midnight"
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = s.get(
            get_server_base() + "systems/%s/" % self.system.fqdn,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertNotIn("midnight", response.text)

    def test_update_power(self):
        orig_date_modified = datetime.datetime(2020, 1, 1)
        with session.begin():
            self.system.date_modified = orig_date_modified
            old_address = self.system.power.power_address
        self.patch_system(
            {
                "power_address": "nowhere.example.com",
                "power_user": "asdf",
                "power_password": "meh",
                "power_quiescent_period": 66,
                "release_action": "LeaveOn",
            }
        ).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertGreater(self.system.date_modified, orig_date_modified)
            self.assertEqual(self.system.power.power_quiescent_period, 66)
            self.assertEqual(self.system.power.power_address, "nowhere.example.com")
            self.assertEqual(self.system.power.power_user, "asdf")
            self.assertEqual(self.system.power.power_passwd, "meh")
            self.assertEqual(self.system.release_action, ReleaseAction.leave_on)
            changes = {a.field_name: (a.old_value, a.new_value) for a in self.system.activity}
            self.assertEqual(
                changes,
                {
                    "power_address": (old_address, "nowhere.example.com"),
                    "power_user": ("********", "********"),
                    "power_passwd": ("********", "********"),
                    "power_quiescent_period": ("5", "66"),
                    "release_action": ("PowerOff", "LeaveOn"),
                },
            )

    def test_rejects_unknown_power_type(self):
        with session.begin():
            self.system = data_setup.create_system(lab_controller=self.lab_controller)
        response = self.patch_system({"power_type": "nosuchtype"})
        self.assertEqual(400, response.status_code)
        self.assertEqual("Power type nosuchtype does not exist", response.json()["detail"])
        with session.begin():
            session.expire_all()
            self.assertEqual("ilo", self.system.power.power_type.name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1145867
    def test_new_power_settings(self):
        with session.begin():
            self.system = data_setup.create_system(
                lab_controller=self.lab_controller, with_power=False
            )
        self.patch_system(
            {
                "power_type": "virsh",
                "power_address": "qemu+ssh:10.10.10.10",
                "power_user": "root",
                "power_password": "",
                "power_id": self.system.fqdn,
                "power_quiescent_period": 5,
            }
        ).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.system.activity), 6)
            changes = {a.field_name: a.new_value for a in self.system.activity}
            self.assertEqual(
                changes,
                {
                    "power_type": "virsh",
                    "power_address": "qemu+ssh:10.10.10.10",
                    "power_user": "********",
                    "power_passwd": "********",
                    "power_id": self.system.fqdn,
                    "power_quiescent_period": "5",
                },
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1059535
    def test_activity_is_not_logged_when_leaving_power_settings_empty(self):
        # The bug was that we were recording a change to power_user or
        # power_passwd because it changed from NULL to ''.
        with session.begin():
            self.system.power.power_type = PowerType.lazy_create(name="ilo")
            self.system.power.power_user = None
            self.system.power.power_passwd = None
            self.system.power.power_id = None
            PowerType.lazy_create(name="drac")
            self.assertEqual(len(self.system.activity), 0)
        # change power type but leave the other fields empty
        self.patch_system(
            {
                "power_type": "drac",
                "power_user": "",
                "power_password": "",
                "power_id": "",
            }
        ).raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual([a.field_name for a in self.system.activity], ["power_type"])

    def get_details(self, user=None):
        s = requests.Session()
        if user:
            requests_login(s, user=user.user_name, password="theowner")
        response = s.get(get_server_base() + "systems/%s/" % self.system.fqdn)
        self.assertEqual(200, response.status_code)
        return response.json()

    def test_details_without_a_login(self):
        details = self.get_details()
        self.assertEqual(_DETAILS, set(details))
        self.assertEqual(self.owner.user_name, details["owner"]["user_name"])
        self.assertEqual(self.lab_controller.id, details["lab_controller_id"])
        self.assertIn(
            self.lab_controller.fqdn, [lc["fqdn"] for lc in details["possible_lab_controllers"]]
        )
        self.assertEqual("Automated", details["status"])
        self.assertEqual(["i386"], details["arches"])
        self.assertEqual("default", details["kernel_type"])
        self.assertEqual("PowerOff", details["release_action"])
        self.assertEqual(
            ["Automated", "Broken", "Manual", "Removed"], sorted(details["possible_statuses"])
        )
        self.assertEqual({"type": "custom"}, details["active_access_policy"])
        self.assertEqual(self.policy.id, details["access_policy"]["id"])
        self.assertEqual(0, details["queue_size"])
        self.assertTrue(details["has_power"])
        for name in (
            "current_loan",
            "current_reservation",
            "previous_reservation",
            "in_progress_scan",
            "disk_space",
            "cpu_model_name",
            "hardware_scan_date",
            "reprovision_distro_tree",
        ):
            self.assertIsNone(details[name], name)
        for name in _PERMISSIONS:
            self.assertIs(False, details[name], name)

    def test_details_for_the_owner(self):
        with session.begin():
            pool = data_setup.create_system_pool(systems=[self.system])
            self.system.loaned = data_setup.create_user()
            self.system.loan_comment = "for a week"
            self.system.status = SystemStatus.manual
            self.system.reserve_manually(service="testdata", user=self.owner)
            self.system.reprovision_distro_tree = distro_tree = data_setup.create_distro_tree()
        details = self.get_details(self.owner)
        self.assertEqual(_DETAILS | _POWER, set(details))
        self.assertEqual("ilo", details["power_type"])
        self.assertIn("ilo", details["possible_power_types"])
        self.assertEqual([pool.name], details["pools"])
        self.assertEqual({pool.name: True}, details["can_remove_from_pool"])
        self.assertEqual("for a week", details["current_loan"]["comment"])
        self.assertEqual("manual", details["current_reservation"]["type"])
        self.assertEqual(distro_tree.id, details["reprovision_distro_tree"]["id"])
        self.assertIsNone(details["queue_size"])
        for name in _PERMISSIONS - {"can_take", "can_borrow"}:
            self.assertIs(True, details[name], name)

    def test_details_without_power_settings(self):
        with session.begin():
            self.system = data_setup.create_system(owner=self.owner, with_power=False)
        details = self.get_details(self.owner)
        self.assertFalse(details["has_power"])
        self.assertIsNone(details["power_type"])
        self.assertEqual(5, details["power_quiescent_period"])

    def test_numbers_can_be_strings(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
        response = self.patch_system(
            {
                "memory": "2048",
                "numa_nodes": "2",
                "lab_controller_id": str(self.lab_controller.id),
                "power_quiescent_period": "30",
                "reprovision_distro_tree": {"id": str(distro_tree.id)},
            }
        )
        self.assertEqual(200, response.status_code)
        details = response.json()
        self.assertEqual(2048, details["memory"])
        self.assertEqual(2, details["numa_nodes"])
        self.assertEqual(distro_tree.id, details["reprovision_distro_tree"]["id"])

    def test_zero_is_not_an_empty_value(self):
        response = self.patch_system({"memory": "0", "numa_nodes": "0"})
        self.assertEqual(200, response.status_code)
        self.assertEqual(0, response.json()["memory"])
        self.assertEqual(0, response.json()["numa_nodes"])

    def test_empty_values_are_removed(self):
        with session.begin():
            self.system.status = SystemStatus.broken
            self.system.status_reason = "smoke"
        values = {
            "location": "rack 1",
            "lender": "Acme",
            "vendor": "Sinclair",
            "model": "ZX80",
            "serial_number": "1",
            "mac_address": "aa",
            "memory": 1024,
            "numa_nodes": 1,
            "hypervisor": "KVM",
            "status_reason": "fire",
        }
        for empty in (None, ""):
            self.patch_system(values).raise_for_status()
            response = self.patch_system(dict.fromkeys(values, empty))
            self.assertEqual(200, response.status_code)
            self.assertEqual(
                dict.fromkeys(values), {name: response.json()[name] for name in values}
            )
        response = self.patch_system({"lab_controller_id": "", "arches": None})
        self.assertEqual(200, response.status_code)
        self.assertIsNone(response.json()["lab_controller_id"])
        self.assertEqual([], response.json()["arches"])

    def test_rejects_wrong_values(self):
        for data in (
            {"fqdn": ""},
            {"status": "Happy"},
            {"type": "Toaster"},
            {"arches": ["abacus"]},
            {"lab_controller_id": 0, "lab_controller": {"fqdn": "notexist.invalid"}},
            {"lab_controller_id": 99999999},
            {"power_type": None},
            {"power_address": ""},
            {"power_quiescent_period": "soon"},
            {"power_quiescent_period": -1},
            {"release_action": "Explode"},
            {"reprovision_distro_tree": {"id": 0}},
            {"kernel_type": "popcorn"},
            {"hypervisor": "notexist"},
            {"memory": "a lot"},
            {"numa_nodes": "a few"},
            {"active_access_policy": {}},
            {"active_access_policy": {"custom": False}},
        ):
            with self.subTest(data=data):
                self.assertEqual(400, self.patch_system(data).status_code)

    def test_updates_need_a_login_and_a_system(self):
        url = get_server_base() + "systems/%s/"
        data = {"location": "rack 1"}
        self.assertEqual(401, requests.patch(url % self.system.fqdn, json=data).status_code)
        s = requests.Session()
        requests_login(s)
        self.assertEqual(404, s.patch(url % "notexist.invalid", json=data).status_code)
        self.assertEqual(404, s.get(url % "notexist.invalid").status_code)
        self.assertEqual(200, s.post(url % self.system.fqdn, json=data).status_code)


class ParallelCreateSystemHTTPTest(DatabaseTestCase):
    @pytest.mark.real_commits
    def test_systems_can_be_added_in_parallel(self):
        responses = []

        def add_systems():
            s = requests.Session()
            requests_login(s)
            for _ in range(10):
                responses.append(
                    post_json(
                        get_server_base() + "systems/",
                        session=s,
                        allow_redirects=False,
                        data={"fqdn": data_setup.unique_name("parallel%s.example.com")},
                    )
                )

        threads = [threading.Thread(target=add_systems) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([r.text for r in responses if r.status_code != 302], [])
        self.assertEqual(len(responses), 80)
