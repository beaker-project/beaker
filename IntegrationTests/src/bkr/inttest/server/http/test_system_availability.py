# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.http.test_system_search import SystemSearchTestCase
from bkr.inttest.server.requests_utils import login, post_json
from bkr.server.database import session
from bkr.server.model import SystemPermission, SystemStatus


class SystemAvailabilityHTTPTest(SystemSearchTestCase):

    def setUp(self):
        super(SystemAvailabilityHTTPTest, self).setUp()
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            data_setup.create_distro_tree(lab_controllers=[self.lc])

    def login_as_admin(self):
        self.s = requests.Session()
        login(self.s)

    def is_listed(self, system, path):
        return system.fqdn in self.search([('System/Name', 'is', system.fqdn)], path=path)

    def check_system_is_available(self, system):
        """
        Checks that the system can be found by searching on the Available page,
        indicating that the logged-in user has access to reserve it.
        """
        self.assertTrue(self.is_listed(system, 'available'))

    def check_system_is_not_available(self, system):
        self.assertFalse(self.is_listed(system, 'available'))

    def check_system_is_free(self, system):
        """
        Checks that the system can be found by searching on the Free page,
        indicating that the logged-in user has access to reserve it and it is
        currently not in use.
        """
        self.assertTrue(self.is_listed(system, 'free'))

    def check_system_is_not_free(self, system):
        self.assertFalse(self.is_listed(system, 'free'))

    def can_take(self, system):
        response = self.s.get(get_server_base() + 'systems/%s/' % system.fqdn,
                              headers={'Accept': 'application/json'})
        response.raise_for_status()
        return response.json()['can_take']

    def check_take(self, system):
        self.assertTrue(self.can_take(system))
        response = post_json(get_server_base() + 'systems/%s/reservations/' % system.fqdn,
                             session=self.s, data={})
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(system.user, self.user)
            self.assertEqual(system.open_reservation.type, u'manual')

    def check_cannot_take(self, system):
        self.assertFalse(self.can_take(system))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1401749
    def test_cant_take_broken_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.broken,
                                              lab_controller=self.lc)
        self.check_cannot_take(system)

    def test_own_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              owner=self.user, lab_controller=self.lc)
        self.check_system_is_available(system)

    def test_own_manual_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              owner=self.user, lab_controller=self.lc)
        self.check_take(system)

    def test_non_shared_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              lab_controller=self.lc, shared=False)
        self.check_system_is_not_available(system)
        # same thing, as admin
        self.login_as_admin()
        self.check_system_is_not_available(system)

    def test_system_in_use_by_another_user(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=True, lab_controller=self.lc)
            job = data_setup.create_job()
            data_setup.mark_job_running(job, system=system)
        self.login_as_admin()
        self.check_system_is_available(system)
        self.check_system_is_not_free(system)

    def test_system_in_use_by_another_group_member(self):
        with session.begin():
            group = data_setup.create_group()
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=False, lab_controller=self.lc)
            group.add_member(self.user)
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
            user2 = data_setup.create_user()
            group.add_member(user2)
            job = data_setup.create_job(owner=user2)
            data_setup.mark_job_running(job, system=system)
        self.check_system_is_available(system)
        self.check_system_is_not_free(system)

    def test_shared_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=True, lab_controller=self.lc)
        self.check_system_is_available(system)
        self.check_system_is_free(system)
        self.check_cannot_take(system)

    def test_shared_manual_system(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              shared=True, lab_controller=self.lc)
        self.check_take(system)

    def test_system_restricted_to_group(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=False, lab_controller=self.lc)
            group = data_setup.create_group()
            # user is not in group
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
        self.check_system_is_not_available(system)
        self.check_cannot_take(system)
        # same thing, as admin
        self.login_as_admin()
        self.check_system_is_not_available(system)

    def test_manual_system_restricted_to_group(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              shared=False, lab_controller=self.lc)
            group = data_setup.create_group()
            # user is not in group
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
        self.check_cannot_take(system)

    def test_system_restricted_to_different_group(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=False, lab_controller=self.lc)
            wrong_group = data_setup.create_group()
            # user is not in the same group as system
            wrong_group.add_member(self.user)
            group = data_setup.create_group()
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
        self.check_system_is_not_available(system)
        self.check_cannot_take(system)

    def test_system_restricted_to_users_group(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=False, lab_controller=self.lc)
            group = data_setup.create_group()
            group.add_member(self.user)
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
        self.check_system_is_available(system)
        self.check_cannot_take(system)

    def test_manual_system_restricted_to_users_group(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              shared=False, lab_controller=self.lc)
            group = data_setup.create_group()
            group.add_member(self.user)
            system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=group)
        self.check_take(system)

    def test_automated_system_loaned_to_self(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=True, lab_controller=self.lc)
        self.check_cannot_take(system)
        with session.begin():
            system.loaned = self.user
        self.check_take(system)

    def test_automated_system_loaned_to_another_user(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.automated,
                                              shared=True, lab_controller=self.lc)
            system.loaned = data_setup.create_user()
        self.check_system_is_available(system)
        self.check_system_is_not_free(system)
        self.check_cannot_take(system)

    def test_manual_system_loaned_to_another_user(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              shared=True, lab_controller=self.lc)
            system.loaned = data_setup.create_user()
        self.check_system_is_available(system)
        self.check_system_is_not_free(system)
        self.check_cannot_take(system)

    # https://bugzilla.redhat.com/show_bug.cgi?id=920018
    def test_lc_disabled(self):
        with session.begin():
            system = data_setup.create_system(status=SystemStatus.manual,
                                              shared=True, lab_controller=self.lc)
            self.lc.disabled = True
        self.login_as_admin()
        self.check_system_is_available(system)
        self.check_system_is_not_free(system)
