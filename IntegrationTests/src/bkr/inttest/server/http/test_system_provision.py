# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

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
