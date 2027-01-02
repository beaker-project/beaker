# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base, with_transaction
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.configuration import service as configuration
from bkr.server.database import session
from bkr.server.model import Provision, SSHPubKey, SystemPermission, SystemStatus, User


class SystemProvisionHTTPTest(DatabaseTestCase):
    @with_transaction
    def setUp(self):
        self.system = data_setup.create_system(shared=True)
        self.system.custom_access_policy.add_rule(
            everybody=True, permission=SystemPermission.control_system
        )

    def test_no_permission(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = post_json(
            get_server_base() + "systems/%s/installations/" % self.system.fqdn,
            session=s,
            data={"distro_tree": {"id": -1}},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["detail"], "Insufficient permissions: Cannot provision system"
        )


class ManualProvisionHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="testing")
            lc = data_setup.create_labcontroller()
            self.distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux6", lab_controllers=[lc]
            )
            self.system = data_setup.create_system(status=SystemStatus.manual, lab_controller=lc)
            self.system.reserve_manually(service="testdata", user=self.user)

    def provision(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="testing")
        return post_json(
            get_server_base() + "systems/%s/installations/" % self.system.fqdn,
            session=s,
            data={"distro_tree": {"id": self.distro_tree.id}, "reboot": True},
        )

    def test_provision(self):
        self.provision().raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.installations[0].distro_tree, self.distro_tree)
            self.assertEqual(
                [c.action for c in self.system.command_queue],
                ["on", "off", "configure_netboot", "clear_logs"],
            )

    def test_provision_with_ssh_key(self):
        with session.begin():
            self.user.sshpubkeys.append(SSHPubKey("ssh-rsa", "AAAAvalidkeyyeah", "user@host"))
        self.provision().raise_for_status()
        with session.begin():
            session.expire_all()
            kickstart = self.system.installations[0].rendered_kickstart
            self.assertIn("ssh-rsa AAAAvalidkeyyeah user@host", kickstart.kickstart)

    def test_provision_rejected_with_expired_root_password(self):
        with session.begin():
            self.user.root_password = "MothersMaidenName"
            self.user.rootpw_changed = utcnow() - datetime.timedelta(days=35)
            configuration.set_value(
                session, "root_password_validity", 30, user=User.by_user_name(data_setup.ADMIN_USER)
            )
        response = self.provision()
        self.assertEqual(response.status_code, 403)
        self.assertIn("root password has expired", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=886875
    def test_kernel_option_with_multiple_values(self):
        with session.begin():
            self.system.provisions[self.distro_tree.arch] = Provision(
                arch=self.distro_tree.arch,
                kernel_options="key1=value1 key1=value2 key1 key2=value key3",
            )
        self.provision().raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIn(
                "key1=value1 key1=value2 key2=value key3",
                self.system.installations[0].kernel_options,
            )

    def post(self, data):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="testing")
        return s.post(get_server_base() + "systems/%s/installations/" % self.system.fqdn, json=data)

    def test_returns_the_installation(self):
        data = {
            "distro_tree": {"id": self.distro_tree.id},
            "ks_meta": "method=http",
            "koptions": "console=ttyS0",
            "koptions_post": None,
        }
        response = self.post(data)
        self.assertEqual(200, response.status_code)
        installation = response.json()
        self.assertEqual(
            {
                "id",
                "distro_tree",
                "kernel_options",
                "kickstart",
                "created",
                "rebooted",
                "install_started",
                "install_finished",
                "postinstall_finished",
                "tree_url",
                "initrd_path",
                "kernel_path",
                "image_path",
                "arch",
                "distro_name",
                "osmajor",
                "osminor",
                "variant",
                "commands",
            },
            set(installation),
        )
        self.assertEqual(self.distro_tree.id, installation["distro_tree"]["id"])
        self.assertEqual(self.distro_tree.arch.arch, installation["arch"])
        self.assertIn("console=ttyS0", installation["kernel_options"])
        self.assertIn(installation["kickstart"]["href"], installation["kernel_options"])
        self.assertIsNone(installation["rebooted"])
        self.assertEqual(
            ["clear_logs", "configure_netboot"],
            [command["action"] for command in installation["commands"]],
        )

    def test_uses_the_given_kickstart(self):
        data = {
            "distro_tree": {"id": self.distro_tree.id},
            "koptions": "ks=http://example.com/ks.cfg",
        }
        response = self.post(data)
        self.assertEqual(200, response.status_code)
        self.assertIsNone(response.json()["kickstart"])

    def test_rejects_wrong_distro_trees(self):
        for data in (
            {"distro_tree": {"id": 0}},
            {"distro_tree": {}},
            {"distro_tree": None},
        ):
            with self.subTest(data=data):
                self.assertEqual(400, self.post(data).status_code)

    def test_anonymous_cannot_provision(self):
        response = requests.post(
            get_server_base() + "systems/%s/installations/" % self.system.fqdn,
            json={"distro_tree": {"id": self.distro_tree.id}},
        )
        self.assertEqual(401, response.status_code)

    def test_unknown_system(self):
        data = {"distro_tree": {"id": self.distro_tree.id}}
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="testing")
        url = get_server_base() + "systems/notexist.invalid/installations/"
        self.assertEqual(404, s.post(url, json=data).status_code)
