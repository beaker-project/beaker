# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import check_systems_grid, search_systems_grid
from bkr.server.database import session


class DevicesTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.device_class = data_setup.unique_name("CLASS%s")
            self.bus = data_setup.unique_name("bus%s")
            self.device = data_setup.create_device(
                device_class=self.device_class,
                bus=self.bus,
                description=data_setup.unique_name("device%s"),
            )
            self.other_device = data_setup.create_device(
                device_class=data_setup.unique_name("CLASS%s"),
                description=data_setup.unique_name("device%s"),
            )
            self.system = data_setup.create_system()
            self.system.devices.append(self.device)
            self.other_system = data_setup.create_system()
            self.other_system.devices.append(self.other_device)
        self.browser = self.get_browser()

    def check_only_our_device_is_shown(self):
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[count(tr)=1]/tr[td[1]/a/text()="%s" and '
            'td[2]/text()="%s" and td[3]/text()="%s"]'
            % (self.device.description, self.device_class, self.bus),
        )

    def test_search(self):
        b = self.browser
        b.get(get_server_base() + "devices")
        b.find_element(By.XPATH, '//title[text()="Devices"]')
        search_systems_grid(b, "description:%s" % self.device.description)
        self.check_only_our_device_is_shown()

    def test_links_by_class_and_bus(self):
        b = self.browser
        for path in (self.device_class, "bus/%s" % self.bus):
            b.get(get_server_base() + "devices/" + path)
            b.find_element(By.XPATH, '//title[text()="Devices"]')
            self.check_only_our_device_is_shown()

    def test_shows_systems_with_the_device(self):
        b = self.browser
        b.get(get_server_base() + "devices/" + self.device_class)
        b.find_element(By.LINK_TEXT, self.device.description).click()
        b.find_element(By.XPATH, '//title[text()="Systems"]')
        check_systems_grid(b, present=[self.system], absent=[self.other_system])
        b.get(get_server_base() + "devices/view/%s" % self.device.id)
        b.find_element(By.XPATH, '//title[text()="Systems"]')
        check_systems_grid(b, present=[self.system], absent=[self.other_system])
