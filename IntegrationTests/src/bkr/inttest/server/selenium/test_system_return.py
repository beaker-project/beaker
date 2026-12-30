# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login
from bkr.server.database import session
from bkr.server.model import SystemStatus


class SystemReturnTestWD(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_cannot_return_running_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe)
            system = recipe.resource.system
        b = self.browser
        login(b)
        b.get(get_server_base() + "view/%s" % system.fqdn)
        # "Return" button should be absent
        b.find_element(
            By.XPATH, '//div[contains(@class, "system-quick-usage") and not(.//a[text()="Return"])]'
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1007789
    def test_can_return_manual_reservation_when_automated(self):

        with session.begin():
            user = data_setup.create_user(password="foobar")
            system = data_setup.create_system(owner=user, status=SystemStatus.manual)

        b = self.browser
        login(b, user=user.user_name, password="foobar")

        # Take
        b.get(get_server_base() + "view/%s" % system.fqdn)
        b.find_element(By.LINK_TEXT, "Take").click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "system-quick-usage")]'
            '//span[@class="label" and text()="Reserved"]',
        )

        # toggle status to Automated
        with session.begin():
            system.lab_controller = data_setup.create_labcontroller()
            system.status = SystemStatus.automated

        # Attempt to return
        b.get(get_server_base() + "view/%s" % system.fqdn)
        b.find_element(By.LINK_TEXT, "Return").click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "system-quick-usage")]//span[@class="label" and text()="Idle"]',
        )

    def test_return_with_no_lc(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            system = data_setup.create_system(
                shared=True, status=SystemStatus.manual, lab_controller=lc
            )
            user = data_setup.create_user(password="password")
        b = self.browser
        login(b, user.user_name, "password")
        b.get(get_server_base() + "view/%s" % system.fqdn)
        b.find_element(By.LINK_TEXT, "Take").click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "system-quick-usage")]'
            '//span[@class="label" and text()="Reserved"]',
        )

        # Let's remove the LC
        with session.begin():
            system.lc = None

        b.get(get_server_base() + "view/%s" % system.fqdn)
        b.find_element(By.LINK_TEXT, "Return").click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "system-quick-usage")]//span[@class="label" and text()="Idle"]',
        )
