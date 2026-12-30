# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or

import datetime

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import check_systems_grid
from bkr.server.database import session
from bkr.server.model import Cpu, Numa

DEFAULT_HEADINGS = ["Name", "Arch", "Vendor", "Model", "Loaned To", "Status", "Type", "User"]


class SystemsGridTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.vendor = data_setup.unique_name("vendor%s")
            self.pool = data_setup.create_system_pool()
            self.first = self.create_system(1, "Automated", "Machine")
            self.first.numa = Numa(nodes=2)
            self.first.serial = "ABCDEF"
            self.first.pools.append(self.pool)
            self.second = self.create_system(2, "Manual", "Prototype")
        self.browser = self.get_browser()

    def create_system(self, number, status, type):
        system = data_setup.create_system(
            fqdn=data_setup.unique_name("grid%d-%%s.example.invalid" % number),
            vendor=self.vendor,
            model="model%d" % number,
            status=status,
            type=type,
            lab_controller=data_setup.create_labcontroller(
                fqdn=data_setup.unique_name("lc%d-%%s.example.invalid" % number)
            ),
        )
        system.cpu = Cpu(cores=number)
        data_setup.create_manual_reservation(
            system,
            datetime.datetime(2010 + number, 1, 1),
            user=data_setup.create_user(
                user_name=data_setup.unique_name("griduser%d-%%s" % number)
            ),
        )
        return system

    def go_to_grid(self):
        b = self.browser
        b.get(get_server_base() + "?q=vendor:%s" % self.vendor)
        check_systems_grid(b, present=[self.first, self.second])

    def get_headings(self):
        return [
            th.text
            for th in self.browser.find_elements(By.CSS_SELECTOR, "#grid thead th.renderable")
        ]

    def get_cells(self, heading):
        index = self.get_headings().index(heading)
        return [
            row.find_elements(By.CSS_SELECTOR, "td.renderable")[index].text
            for row in self.browser.find_elements(By.CSS_SELECTOR, "#grid tbody tr")
        ]

    def show_columns(self, *names):
        b = self.browser
        b.find_element(By.CLASS_NAME, "toggle-columns").click()
        b.find_element(By.LINK_TEXT, "Select None").click()
        for name in names:
            b.find_element(By.CSS_SELECTOR, '.system-columns input[value="%s"]' % name).click()

    def test_atom_feed_link_is_present(self):
        b = self.browser
        b.get(get_server_base())
        b.find_element(
            By.XPATH,
            '/html/head/link[@rel="feed" '
            'and @title="Atom feed" and contains(@href, "tg_format=atom")]',
        )

    def test_removed_systems(self):
        with session.begin():
            self.second.status = "Removed"
        b = self.browser
        b.get(get_server_base() + "removed/?q=vendor:%s" % self.vendor)
        b.find_element(By.XPATH, '//title[text()="Removed Systems"]')
        check_systems_grid(b, present=[self.second], absent=[self.first])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1010624
    # https://bugzilla.redhat.com/show_bug.cgi?id=704082
    def test_column_selection(self):
        b = self.browser
        self.go_to_grid()
        self.assertEqual(DEFAULT_HEADINGS, self.get_headings())
        b.find_element(By.CLASS_NAME, "toggle-columns").click()
        b.find_element(By.LINK_TEXT, "Select All").click()
        self.assertEqual(33, len(self.get_headings()))
        self.assertEqual(DEFAULT_HEADINGS[:4], self.get_headings()[:4])
        b.find_element(By.LINK_TEXT, "Select Default").click()
        self.assertEqual(DEFAULT_HEADINGS, self.get_headings())

    def test_selected_columns_are_remembered(self):
        self.go_to_grid()
        self.show_columns("fqdn", "pools", "numa_nodes", "serial", "cpu.cores")
        for _ in range(2):
            self.assertEqual(
                ["Name", "CPU Cores", "NUMA Nodes", "Pools", "Serial Number"], self.get_headings()
            )
            self.assertEqual([self.pool.name, ""], self.get_cells("Pools"))
            self.assertEqual(["2", ""], self.get_cells("NUMA Nodes"))
            self.assertEqual("ABCDEF", self.get_cells("Serial Number")[0])
            self.assertEqual(["1", "2"], self.get_cells("CPU Cores"))
            self.go_to_grid()

    # https://bugzilla.redhat.com/show_bug.cgi?id=651418
    def test_sorting(self):
        b = self.browser
        self.go_to_grid()
        self.show_columns(
            "fqdn", "model", "status", "type", "user", "reserved_at", "lab_controller", "cpu.cores"
        )
        for heading in (
            "Model",
            "Status",
            "Type",
            "User",
            "Reserved",
            "Lab Controller",
            "CPU Cores",
        ):
            header = '//div[@id="grid"]//th[a[normalize-space(text())="%s"]]' % heading
            b.find_element(By.XPATH, header + "/a").click()
            b.find_element(By.XPATH, header.replace("th[", 'th[contains(@class, "ascending") and '))
            b.find_element(
                By.XPATH,
                '//div[@id="grid"]/table/tbody/tr[1]/td[1]/a[text()="%s"]' % self.first.fqdn,
            )
            b.find_element(By.XPATH, header + "/a").click()
            b.find_element(
                By.XPATH,
                '//div[@id="grid"]/table/tbody/tr[1]/td[1]/a[text()="%s"]' % self.second.fqdn,
            )
