# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import check_systems_grid, login, search_systems_grid
from bkr.server.database import session
from bkr.server.model import SystemStatus


class SystemAvailabilityTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.distro_tree = data_setup.create_distro_tree(lab_controllers=[self.lc])

    def test_shared_system(self):
        with session.begin():
            system = data_setup.create_system(
                status=SystemStatus.automated, shared=True, lab_controller=self.lc
            )
            user = data_setup.create_user(password="testing")
        b = self.browser
        login(b, user=user.user_name, password="testing")
        self.check_system_is_available(system)
        self.check_system_is_free(system)
        self.check_cannot_take(system)

    def test_automated_system_loaned_to_self(self):
        with session.begin():
            system = data_setup.create_system(
                status=SystemStatus.automated, shared=True, lab_controller=self.lc
            )
            user = data_setup.create_user(password="testing")
        b = self.browser
        login(b, user=user.user_name, password="testing")
        self.check_cannot_take(system)
        with session.begin():
            system.loaned = user
        self.check_take(system)

    def check_system_is_available(self, system):
        """
        Checks that the system can be found by searching on the Available page,
        indicating that the logged-in user has access to reserve it.
        """
        b = self.browser
        b.get(get_server_base() + "available")
        search_systems_grid(b, "fqdn:%s" % system.fqdn)
        check_systems_grid(b, present=[system])

    def check_system_is_free(self, system):
        """
        Checks that the system can be found by searching on the Free page,
        indicating that the logged-in user has access to reserve it and it is
        currently not in use.
        """
        b = self.browser
        b.get(get_server_base() + "free")
        search_systems_grid(b, "fqdn:%s" % system.fqdn)
        check_systems_grid(b, present=[system])

    def go_to_system_view(self, system):
        self.browser.get(get_server_base() + "view/%s" % system.fqdn)

    def check_take(self, system):
        self.go_to_system_view(system)
        b = self.browser
        b.find_element(By.LINK_TEXT, "Take").click()
        b.find_element(By.XPATH, '//span[@class="label" and text()="Reserved"]')

    def check_cannot_take(self, system):
        self.go_to_system_view(system)
        b = self.browser
        # "Take" link should be absent
        b.find_element(
            By.XPATH, '//div[contains(@class, "system-quick-info") and not(.//a/text()="Take")]'
        )
