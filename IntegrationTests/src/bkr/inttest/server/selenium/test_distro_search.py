# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import urllib.parse

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import search_systems_grid
from bkr.server.database import session


class DistroSearchTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            data_setup.create_labcontroller()
            self.osmajor = data_setup.unique_name("SearchLinux%s")
            self.released = data_setup.create_distro(
                osmajor=self.osmajor, osminor="1", tags=["STABLE", "RELEASED"]
            )
            data_setup.create_distro_tree(distro=self.released)
            self.unreleased = data_setup.create_distro(
                osmajor=self.osmajor, osminor="2", tags=["STABLE"]
            )
            data_setup.create_distro_tree(distro=self.unreleased)
        self.browser = self.get_browser()

    def check_rows(self, *distros):
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[count(tr)=%s and %s]'
            % (
                len(distros),
                " and ".join(
                    'tr[%s][td[1]/a/text()="%s" and td[2]/a/text()="%s" and td[3]/text()="%s" and '
                    'td[4]/text()="%s" and td[5]/text()]'
                    % (
                        i,
                        distro.id,
                        distro.name,
                        distro.osversion.osmajor.osmajor,
                        distro.osversion.osminor,
                    )
                    for i, distro in enumerate(distros, start=1)
                ),
            ),
        )

    def test_search(self):
        b = self.browser
        b.get(get_server_base() + "distros")
        b.find_element(By.XPATH, '//title[text()="Distros"]')
        search_systems_grid(b, "osmajor:%s tags:RELEASED" % self.osmajor)
        self.check_rows(self.released)
        b.find_element(By.XPATH, '//span[contains(text(), "Items found: 1")]')
        search_systems_grid(b, "osmajor:%s -tags:RELEASED" % self.osmajor)
        self.check_rows(self.unreleased)

    # https://bugzilla.redhat.com/show_bug.cgi?id=972397
    def test_sort(self):
        b = self.browser
        b.get(get_server_base() + "distros/?q=osmajor:%s" % self.osmajor)
        b.find_element(By.LINK_TEXT, "OS Major Version").click()
        b.find_element(By.XPATH, '//th[contains(@class, "ascending")]/a[contains(., "Major")]')
        b.find_element(By.LINK_TEXT, "OS Minor Version").click()
        self.check_rows(self.released, self.unreleased)
        b.find_element(By.LINK_TEXT, "OS Minor Version").click()
        self.check_rows(self.unreleased, self.released)

    def test_links_to_the_distro(self):
        b = self.browser
        b.get(get_server_base() + "distros/?q=name:%s" % self.released.name)
        b.find_element(By.LINK_TEXT, self.released.name).click()
        b.find_element(By.XPATH, '//h1[text()="%s"]' % self.released.name)


class DistroSearchFormLinksTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def get_query(self, params, path="distros/"):
        b = self.browser
        b.get(get_server_base() + path + "?" + urllib.parse.urlencode(params))
        self.assertEqual("Distros", b.title)
        return urllib.parse.parse_qs(urllib.parse.urlsplit(b.current_url).query)["q"][0]

    def test_search_form_links_are_translated(self):
        for table, operation, value, expected in [
            ("Name", "contains", "RHEL", "name:*RHEL*"),
            ("Name", "is not", "RHEL-6.2", "-name:RHEL-6.2"),
            ("OSMajor", "is", "  RedHatEnterpriseLinux6 ", "osmajor:RedHatEnterpriseLinux6"),
            ("OSMinor", "is", "1", "osminor:1"),
            ("Created", "before", "2020-03-01", "created_at:[* TO 2020-02-29]"),
            ("Tag", "is", "RELEASED", "tags:RELEASED"),
            ("Tag", "is not", "RELEASED", "-tags:RELEASED"),
        ]:
            self.assertEqual(
                expected,
                self.get_query(
                    {
                        "distrosearch-0.table": table,
                        "distrosearch-0.operation": operation,
                        "distrosearch-0.value": value,
                    }
                ),
            )

    def test_other_links_are_translated(self):
        self.assertEqual("name:*RHEL*", self.get_query({"simplesearch": "RHEL"}))
        self.assertEqual("name:*", self.get_query({"simplesearch": ""}))
        self.assertEqual('name:"RHEL-6*"', self.get_query({"name": "RHEL-6%"}, path="distros/name"))
