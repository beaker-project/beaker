
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import six
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest import get_server_base
from bkr.server import config
from lxml import etree

class TestMOTD(WebDriverTestCase):

    def setUp(self):
        self.browser = self.get_browser()

    def test_motd(self):
        f = open(config.get('beaker.motd'), 'rb')
        parser = etree.XMLParser(recover=True)
        tree = etree.parse(f,parser)
        the_motd = etree.tostring(tree, method='text', encoding=six.text_type)
        f.close()
        b = self.browser
        b.get(get_server_base())
        self.assertEqual(
                b.find_element_by_css_selector('.motd span').text,
                the_motd)
