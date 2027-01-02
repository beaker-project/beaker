# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from selenium.webdriver.common.by import By

from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login


class TestHelp(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_help_is_available(self):
        b = self.browser
        login(b)
        b.find_element(By.LINK_TEXT, "Help").click()
        b.find_element(
            By.XPATH,
            "//ul[@id='help-menu']//a[text()='Documentation' \
                                and @href='http://beaker-project.org/docs/']",
        )
        b.find_element(
            By.XPATH,
            "//ul[@id='help-menu']//a[text()='Report a Bug' \
                                and @href='https://github.com/beaker-project/beaker/issues/']",
        )
