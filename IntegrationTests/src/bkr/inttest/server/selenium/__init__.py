# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

from selenium import webdriver

from bkr.inttest import DatabaseTestCase
from bkr.inttest.server.webdriver_utils import IMPLICIT_WAIT

log = logging.getLogger(__name__)

# We track all browser instances launched by the test suite here,
# so that at the end we can check if any were leaked.
_spawned_browsers = []


def _start_chromium():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    driver = webdriver.Chrome(options=options)
    driver.get("about:blank")
    return driver


class WebDriverTestCase(DatabaseTestCase):
    def get_browser(self):
        """
        Returns a new WebDriver browser instance. The browser will be cleaned
        up after the test case finishes.
        """
        driver = _start_chromium()
        _spawned_browsers.append(driver)
        self.addCleanup(driver.quit)
        driver.implicitly_wait(IMPLICIT_WAIT)
        driver.set_window_position(0, 0)
        driver.set_window_size(1920, 1200)
        return driver


def teardown_package():
    browser_processes = [b.service.process for b in _spawned_browsers]
    leaked_pids = [p.pid for p in browser_processes if p and p.poll() is None]
    if leaked_pids:
        raise RuntimeError(
            "Test suite leaked browser instances: pid %s"
            % ",".join(str(pid) for pid in leaked_pids)
        )
