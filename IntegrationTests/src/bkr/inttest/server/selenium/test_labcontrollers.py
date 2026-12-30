# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import re

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login
from bkr.server.database import session
from bkr.server.model import LabController, SystemStatus, TaskStatus


class LabControllerCreateTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()
        login(self.browser)

    def _add_lc(self, lc_name, lc_email=None, lc_username=None):
        lc_email = lc_email or data_setup.unique_name("me@my%s.com")
        lc_username = lc_username or data_setup.unique_name("host/myname%s")
        b = self.browser
        b.get(get_server_base() + "labcontrollers")
        b.find_element(By.CLASS_NAME, "labcontroller-add").click()
        b.find_element(By.NAME, "fqdn").send_keys(lc_name)
        b.find_element(By.NAME, "email_address").send_keys(lc_email)
        b.find_element(By.NAME, "user_name").send_keys(lc_username)
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()

    def test_lab_controller_add(self):
        b = self.browser
        lc_name = data_setup.unique_name("lc%s.com")
        lc_email = data_setup.unique_name("me@my%s.com")
        lc_username = data_setup.unique_name("operator%s")
        self._add_lc(lc_name, lc_email, lc_username)
        b.find_element(By.XPATH, '//li[contains(., "%s")]' % lc_name)

        # check activity
        with session.begin():
            lc = LabController.by_name(lc_name)
            self.assertEqual(lc.activity[0].field_name, "Disabled")
            self.assertEqual(lc.activity[0].action, "Changed")
            self.assertEqual(lc.activity[0].new_value, "False")
            self.assertEqual(lc.activity[1].field_name, "User")
            self.assertEqual(lc.activity[1].action, "Changed")
            self.assertEqual(lc.activity[1].new_value, lc_username)
            self.assertEqual(lc.activity[2].field_name, "FQDN")
            self.assertEqual(lc.activity[2].action, "Changed")
            self.assertEqual(lc.activity[2].new_value, lc_name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=998374
    def test_cannot_add_duplicate_lc(self):
        with session.begin():
            existing_lc = data_setup.create_labcontroller()
        self._add_lc(existing_lc.fqdn, existing_lc.user.email_address)
        b = self.browser
        self.assertEqual(
            b.find_element(By.CLASS_NAME, "alert-error").text,
            "CONFLICT: Lab Controller %s already exists" % existing_lc.fqdn,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1064710
    def test_cannot_add_lc_with_used_username(self):
        with session.begin():
            existing_lc = data_setup.create_labcontroller()
        self._add_lc(
            data_setup.unique_name("lc.dummy.%s.com"), lc_username=existing_lc.user.user_name
        )
        b = self.browser
        expected = re.compile(
            r"User %s is already associated with lab controller %s"
            % (existing_lc.user.user_name, existing_lc.fqdn)
        )
        self.assertRegex(b.find_element(By.CLASS_NAME, "alert-error").text, expected)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1290266
    def test_can_edit_labcontroller_after_adding(self):
        b = self.browser
        lc_name = data_setup.unique_name("lc%s.com")
        lc_email = data_setup.unique_name("me@my%s.com")
        lc_username = data_setup.unique_name("operator%s")
        self._add_lc(lc_name, lc_email, lc_username)

        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % lc_name
        ).click()
        b.find_element(By.NAME, "fqdn").send_keys("test")
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()

        # should be successful, therefore no modal being present
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal-backdrop")])]')


class LabControllerViewTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
        self.browser = self.get_browser()
        login(self.browser)

    # https://bugzilla.redhat.com/show_bug.cgi?id=998374
    def test_cannot_change_fqdn_to_duplicate(self):
        with session.begin():
            other_lc = data_setup.create_labcontroller()
        b = self.browser
        b.get(get_server_base() + "labcontrollers")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % self.lc.fqdn
        ).click()
        b.find_element(By.NAME, "fqdn").clear()
        b.find_element(By.NAME, "fqdn").send_keys(other_lc.fqdn)
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()
        self.assertEqual(
            b.find_element(By.CLASS_NAME, "alert-error").text,
            "BAD REQUEST: FQDN %s already in use" % other_lc.fqdn,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1064710
    def test_cannot_change_username_to_duplicate(self):
        # Changing an LC's username to an existing user account is okay, but
        # you can't change it to a user account that is already being used by
        # another LC.
        with session.begin():
            other_lc = data_setup.create_labcontroller()
        b = self.browser
        b.get(get_server_base() + "labcontrollers")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % self.lc.fqdn
        ).click()
        b.find_element(By.NAME, "user_name").clear()
        b.find_element(By.NAME, "user_name").send_keys(other_lc.user.user_name)
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()
        expected = re.compile(
            r"User %s is already associated with lab controller %s"
            % (other_lc.user.user_name, other_lc.fqdn)
        )
        self.assertRegex(b.find_element(By.CLASS_NAME, "alert-error").text, expected)

    def test_lab_controller_remove(self):
        b = self.browser
        with session.begin():
            # When an LC is removed, we de-associate all systems, set them to
            # broken, cancel all running recipes, and remove all distro tree
            # associations. So this test creates a system, job, and distro tree
            # in the lab to cover all those cases.
            sys = data_setup.create_system(lab_controller=self.lc)
            sys.action_power(action="clear_logs")
            sys.action_power(action="configure_netboot")
            sys.action_power(action="reboot")

            job = data_setup.create_running_job(lab_controller=self.lc)
            distro_tree = data_setup.create_distro_tree(lab_controllers=[self.lc])

        b.get(get_server_base() + "labcontrollers")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Remove")]' % self.lc.fqdn
        ).click()
        b.find_element(By.XPATH, '//button[@type="button" and .//text()="OK"]').click()
        # Wait for the 'remove' request to finish by waiting for the 'Restore' button to appear
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Restore")]' % self.lc.fqdn
        )
        with session.begin():
            session.expire_all()
            # system set to broken?
            self.assertEqual(sys.status, SystemStatus.broken)

            # check lc activity
            self.assertEqual(self.lc.activity[0].field_name, "Removed")
            self.assertEqual(self.lc.activity[0].action, "Changed")
            self.assertEqual(self.lc.activity[0].new_value, "True")
            self.assertEqual(self.lc.activity[1].field_name, "Disabled")
            self.assertEqual(self.lc.activity[1].action, "Changed")
            self.assertEqual(self.lc.activity[1].new_value, "True")

            # check system activity
            self.assertEqual(sys.activity[0].field_name, "Lab Controller")
            self.assertEqual(sys.activity[0].action, "Changed")
            self.assertEqual(sys.activity[0].new_value, None)

            # Check that queued commands are aborted when lab controller removed
            # https://bugzilla.redhat.com/show_bug.cgi?id=1362371
            self.assertEqual(sys.activity[1].field_name, "Power")
            self.assertEqual(sys.activity[1].action, "clear_logs")
            self.assertEqual(
                sys.activity[1].new_value, "Aborted: System disassociated from lab controller"
            )

            self.assertEqual(sys.activity[2].field_name, "Power")
            self.assertEqual(sys.activity[2].action, "configure_netboot")
            self.assertEqual(
                sys.activity[2].new_value, "Aborted: System disassociated from lab controller"
            )

            self.assertEqual(sys.activity[3].field_name, "Power")
            self.assertEqual(sys.activity[3].action, "off")
            self.assertEqual(
                sys.activity[3].new_value, "Aborted: System disassociated from lab controller"
            )

            self.assertEqual(sys.activity[4].field_name, "Power")
            self.assertEqual(sys.activity[4].action, "on")
            self.assertEqual(
                sys.activity[4].new_value, "Aborted: System disassociated from lab controller"
            )

            self.assertEqual(sys.activity[5].field_name, "Status")
            self.assertEqual(sys.activity[5].action, "Changed")
            self.assertEqual(sys.activity[5].new_value, "Broken")

            # check that the status duration reflects the new system status
            self.assertEqual(sys.status_durations[0].status, SystemStatus.broken)
            # check job status
            job.update_status()
            self.assertEqual(job.status, TaskStatus.cancelled)
            # check distro tree activity
            self.assertEqual(distro_tree.activity[0].field_name, "lab_controller_assocs")
            self.assertEqual(distro_tree.activity[0].action, "Removed")

    def test_remove_and_restore(self):
        with session.begin():
            system = data_setup.create_system()
            system.lab_controller = self.lc
            distro_tree = data_setup.create_distro_tree(lab_controllers=[self.lc])
            self.assertTrue(
                any(lca.lab_controller == self.lc for lca in distro_tree.lab_controller_assocs)
            )

        # Remove and wait until the request has finished by waiting for the
        # 'Restore' button to appear
        b = self.browser
        b.get(get_server_base() + "labcontrollers/")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Remove")]' % self.lc.fqdn
        ).click()
        b.find_element(By.XPATH, '//button[@type="button" and .//text()="OK"]').click()
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Restore")]' % self.lc.fqdn
        )
        with session.begin():
            session.refresh(self.lc)
            self.assertTrue(self.lc.removed)
            session.refresh(system)
            self.assertTrue(system.lab_controller is None)
            session.refresh(distro_tree)
            self.assertTrue(
                not any(lca.lab_controller == self.lc for lca in distro_tree.lab_controller_assocs)
            )

        # Restore
        b.get(get_server_base() + "labcontrollers/")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Restore")]' % self.lc.fqdn
        ).click()
        # Lab Controller is restored identified by Edit and 'Remove' buttons
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Remove")]' % self.lc.fqdn
        )
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % self.lc.fqdn
        )

    def test_shows_list_when_permissions_insufficient(self):
        with session.begin():
            self.user = data_setup.create_user(password="asdf")

        b = self.get_browser()
        login(b, user=self.user.user_name, password="asdf")
        b.get(get_server_base() + "labcontrollers")
        b.find_element(
            By.XPATH,
            '//body[not(.//li[contains(., "%s")]//button[contains(., "Remove")])]' % self.lc.fqdn,
        )

    def test_updates_labcontroller(self):
        new_values = dict(
            fqdn=data_setup.unique_name("lc.foo.%s.com"),
            user_name=data_setup.unique_name("user1%s"),
            password="asdf",
            email_address="new_user_test@beaker-project.org",
        )
        b = self.browser
        b.get(get_server_base() + "labcontrollers/")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % self.lc.fqdn
        ).click()
        b.find_element(By.NAME, "fqdn").clear()
        b.find_element(By.NAME, "fqdn").send_keys(new_values["fqdn"])
        b.find_element(By.NAME, "user_name").clear()
        b.find_element(By.NAME, "user_name").send_keys(new_values["user_name"])
        b.find_element(By.NAME, "email_address").clear()
        b.find_element(By.NAME, "email_address").send_keys(new_values["email_address"])
        b.find_element(By.NAME, "password").send_keys(new_values["password"])
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % new_values["fqdn"]
        )

        with session.begin():
            session.refresh(self.lc)
            self.assertEqual(self.lc.fqdn, new_values["fqdn"])
            self.assertEqual(self.lc.user.user_name, new_values["user_name"])
            self.assertEqual(self.lc.user.email_address, new_values["email_address"])
            self.assertFalse(self.lc.removed)
            self.assertFalse(self.lc.disabled)

    def test_disables_labcontroller(self):
        b = self.browser
        b.get(get_server_base() + "labcontrollers/")
        b.find_element(
            By.XPATH, '//li[contains(., "%s")]//button[contains(., "Edit")]' % self.lc.fqdn
        ).click()
        b.find_element(By.NAME, "disabled").click()
        b.find_element(By.CLASS_NAME, "edit-labcontroller").submit()
        b.find_element(By.XPATH, '//li[contains(., "%s")]//small[text()="Disabled"]' % self.lc.fqdn)

        with session.begin():
            session.refresh(self.lc)
            self.assertTrue(self.lc.disabled)
