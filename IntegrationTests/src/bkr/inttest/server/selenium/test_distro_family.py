# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item, login
from bkr.server.model import session


class DistroFamily(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_menu_link_opens_distro_family_page(self):
        b = self.browser
        b.get(get_server_base())
        click_menu_item(b, "Distros", "Family")
        b.find_element(By.XPATH, '//title[text()="OS Versions"]')

    def test_admin_cannot_edit_here(self):
        with session.begin():
            data_setup.create_distro(osmajor="FamilyLinux1")
        b = self.browser
        login(b)
        b.get(get_server_base() + "distrofamily/?q=osmajor:FamilyLinux1")
        b.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[tr/td[1]/text()="FamilyLinux1" and not(.//a)]'
        )
