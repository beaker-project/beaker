# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item
from bkr.server.model import session


class ReserveReportTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user()
            self.borrower = data_setup.create_user()
            self.system = data_setup.create_system(loaned=self.borrower)
            self.pool = data_setup.create_system_pool(systems=[self.system])
            data_setup.create_manual_reservation(
                self.system, datetime.datetime(2012, 10, 31, 23, 0, 0), user=self.user
            )
        self.browser = self.get_browser()

    def test_report_shows_expected_default_columns(self):
        b = self.browser
        b.get(get_server_base())
        click_menu_item(b, "Reports", "Reserve")
        b.find_element(By.XPATH, '//title[text()="Reserve Report"]')
        headers = b.find_elements(By.XPATH, '//div[@id="grid"]/table/thead/tr/th')
        self.assertEqual(
            ["Name", "Loaned To", "Pools", "Reserved", "User"], [header.text for header in headers]
        )

    def test_report_shows_reserved_system(self):
        b = self.browser
        b.get(get_server_base() + "reports/?q=fqdn:%s" % self.system.fqdn)
        b.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[count(tr)=1]/tr['
            'td[1]/a/text()="%s" and td[2]/text()="%s" and td[3]/text()="%s" and '
            'contains(td[4]/text(), "2012-") and td[5]/text()="%s"]'
            % (self.system.fqdn, self.borrower.user_name, self.pool.name, self.user.user_name),
        )
        b.find_element(By.LINK_TEXT, self.system.fqdn).click()
        b.find_element(By.XPATH, '//h1[contains(string(.), "%s")]' % self.system.fqdn)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1304927
    def test_search_works(self):
        with session.begin():
            excluded = data_setup.create_system()
            data_setup.create_manual_reservation(excluded, datetime.datetime(2012, 10, 30))
        b = self.browser
        b.get(get_server_base() + "reports/?sort_by=started_at&order=asc")
        b.find_element(By.CLASS_NAME, "search-query").send_keys("fqdn:%s" % self.system.fqdn)
        b.find_element(By.CLASS_NAME, "grid-filter").submit()
        b.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[count(tr)=1]/tr/td[1]/a[text()="%s"]' % self.system.fqdn,
        )
