# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from lxml import etree
from selenium.webdriver.common.by import By

from bkr.inttest import get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.server import config


class TestMOTD(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_motd(self):
        f = open(config.get("beaker.motd"), "rb")
        parser = etree.XMLParser(recover=True)
        tree = etree.parse(f, parser)
        the_motd = etree.tostring(tree, method="text", encoding=str)
        f.close()
        b = self.browser
        b.get(get_server_base())
        self.assertEqual(b.find_element(By.CSS_SELECTOR, ".motd span").text, the_motd)
