# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


import json

from selenium.common.exceptions import NoSuchElementException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.expected_conditions import staleness_of
from selenium.webdriver.support.ui import WebDriverWait

from bkr.inttest import data_setup, get_server_base

IMPLICIT_WAIT = 15


def login(browser, user=None, password=None):
    if user is None and password is None:
        user = data_setup.ADMIN_USER
        password = data_setup.ADMIN_PASSWORD
    # A lot of tests call login() before actually loading any page.
    if browser.current_url == "about:blank":
        browser.get(get_server_base())
    browser.find_element(By.LINK_TEXT, "Log in").click()
    browser.find_element(By.NAME, "user_name").click()
    browser.find_element(By.NAME, "user_name").send_keys(user)
    browser.find_element(By.NAME, "password").click()
    browser.find_element(By.NAME, "password").send_keys(password)
    login_button = browser.find_element(By.NAME, "login")
    login_button.click()
    browser.implicitly_wait(0)
    wait = WebDriverWait(browser, 30, ignored_exceptions=[WebDriverException])
    wait.until(staleness_of(login_button))
    browser.implicitly_wait(IMPLICIT_WAIT)


def logout(browser):
    browser.find_element(By.XPATH, '//body[not(div[contains(@class, "bootstrap-growl")])]')
    browser.find_element(By.XPATH, '//a[normalize-space(text())="Hello"]').click()
    browser.find_element(By.CSS_SELECTOR, ".dropdown.open").find_element(
        By.LINK_TEXT, "Log out"
    ).click()
    # check we have been logged out
    wait = WebDriverWait(browser, 30)
    wait.until(lambda browser: browser.find_element(By.LINK_TEXT, "Log in"))


def is_text_present(browser, text):
    return bool(
        browser.find_elements(By.XPATH, '//*[contains(text(), "%s")]' % text.replace('"', r"\""))
    )


def wait_for_animation(browser, selector):
    """
    Waits until jQuery animations have finished for the given jQuery selector.
    """
    WebDriverWait(browser, 30).until(
        lambda browser: (
            browser.execute_script('return jQuery(%s).is(":animated")' % json.dumps(selector))
            == False
        )
    )


def wait_for_ajax_loading(browser, class_name):
    """
    Waits until the ajax loading indicator disappears.
    """
    wait = WebDriverWait(browser, 30)
    wait.until(lambda browser: len(browser.find_elements(By.CLASS_NAME, class_name)) == 0)


def _activity_row_xpath(activity):
    return (
        'tr/td[1]/a/text()="%s" and tr/td[2]/text()="%s" and '
        'tr/td[5]/text()="%s" and tr/td[6]/text()="%s" and '
        'tr/td[7]/text()="%s" and tr/td[8]/text()="%s"'
        % (
            activity.user.user_name,
            activity.service,
            activity.field_name,
            activity.action,
            activity.old_value,
            activity.new_value,
        )
    )


def check_activity_search_results(browser, present=[], absent=[]):
    for activity in absent:
        try:
            browser.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody[not(%s)]' % _activity_row_xpath(activity)
            )
        except NoSuchElementException:
            raise AssertionError(
                "Grid was missing or contained "
                "activity entry which was expected to be absent: %r" % activity
            )
    for activity in present:
        try:
            browser.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody[%s]' % _activity_row_xpath(activity)
            )
        except NoSuchElementException:
            raise AssertionError(
                "Grid was missing or did not contain activity entry: %r" % activity
            )


def check_pool_search_results(browser, present=[], absent=[]):
    for pool in absent:
        try:
            browser.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % pool.name
            )
        except NoSuchElementException:
            raise AssertionError(
                "Grid was missing or contained pool which was expected to be absent: %r" % pool
            )
    for pool in present:
        try:
            browser.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody[tr/td[1]/a/text()="%s"]' % pool.name
            )
        except NoSuchElementException:
            raise AssertionError("Grid was missing or did not contain pool: %r" % pool)


def search_systems_grid(browser, query):
    field = browser.find_element(By.CSS_SELECTOR, ".grid-filter input[type=search]")
    field.clear()
    field.send_keys(query)
    browser.find_element(By.CLASS_NAME, "grid-filter").submit()


def check_systems_grid(browser, present=[], absent=[]):
    for system in present:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[tr/td[1]/a/text()="%s"]' % system.fqdn
        )
    for system in absent:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % system.fqdn
        )


def check_job_search_results(browser, present=[], absent=[]):
    for job in absent:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % job.t_id
        )
    for job in present:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[tr/td[1]/a/text()="%s"]' % job.t_id
        )


def check_recipe_search_results(browser, present=[], absent=[]):
    for recipe in absent:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % recipe.t_id
        )
    for recipe in present:
        browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[tr/td[1]/a/text()="%s"]' % recipe.t_id
        )


def check_task_search_results(browser, present=[], absent=[]):
    for task in absent:
        browser.find_element(
            By.XPATH,
            '//table[contains(@class, "table")]/tbody[not(tr/td[1]/a/text()="%s")]' % task.name,
        )
    for task in present:
        browser.find_element(
            By.XPATH, '//table[contains(@class, "table")]/tbody[tr/td[1]/a/text()="%s"]' % task.name
        )


def check_user_search_results(browser, present=[], absent=[]):
    for user in absent:
        browser.find_element(
            By.XPATH,
            '//table[contains(@class, "table")]/tbody[not(tr/td[1]/a/text()="%s")]'
            % user.user_name,
        )
    for user in present:
        browser.find_element(
            By.XPATH,
            '//table[contains(@class, "table")]/tbody[tr/td[1]/a/text()="%s"]' % user.user_name,
        )


def check_group_search_results(browser, present=[], absent=[]):
    for group in absent:
        browser.find_element(
            By.XPATH,
            '//table[contains(@class, "table")]/tbody'
            '[not(tr/td[1]/a/text()="%s")]' % group.group_name,
        )
    for group in present:
        browser.find_element(
            By.XPATH,
            '//table[contains(@class, "table")]/tbody[tr/td[1]/a/text()="%s"]' % group.group_name,
        )


def click_menu_item(browser, menu_item, submenu_item):
    browser.find_element(By.LINK_TEXT, menu_item).click()
    browser.find_element(By.CSS_SELECTOR, ".dropdown.open").find_element(
        By.LINK_TEXT, submenu_item
    ).click()


TRANSPARENT = ("transparent", "rgba(0, 0, 0, 0)")


def check_policy_row_is_dirty(browser, row):
    pane = browser.find_element(By.ID, "access-policy")
    # Is it better to check for a class or a specific appearance?
    # Not sure, so let's do both for now.
    cell = pane.find_element(
        By.XPATH,
        './/table/tbody/tr[contains(@class, "dirty")]/td[1][normalize-space(string(.))="%s"]' % row,
    )
    assert cell.value_of_css_property("background-color") not in TRANSPARENT


def check_policy_row_is_not_dirty(browser, row):
    pane = browser.find_element(By.ID, "access-policy")
    cell = pane.find_element(
        By.XPATH,
        ".//table/tbody"
        '/tr[not(contains(@class, "dirty"))]'
        '/td[1][normalize-space(string(.))="%s"]' % row,
    )
    assert cell.value_of_css_property("background-color") in TRANSPARENT


def check_policy_row_is_absent(browser, row):
    pane = browser.find_element(By.ID, "access-policy")
    pane.find_element(
        By.XPATH, './/table[not(tbody/tr/td[1][normalize-space(string(.))="%s"])]' % row
    )


def find_policy_checkbox(browser, row, column):
    """
    Returns the <input type="checkbox"/> for the given row and column labels.
    """
    pane = browser.find_element(By.ID, "access-policy")
    cols = pane.find_elements(By.XPATH, ".//table/thead/tr[1]/th")
    col_num = [col.text for col in cols].index(column) + 1
    # using * in the xpaths below since it could be td or th
    row_elem = pane.find_element(
        By.XPATH, './/table/tbody/tr[normalize-space(string(.))="%s"]' % row
    )
    return row_elem.find_element(By.XPATH, './*[%d]/input[@type="checkbox"]' % col_num)


class BootstrapSelect:
    """
    Like selenium.webdriver.ui.support.Select but for bootstrap-select,
    which uses Bootstrap buttons and drop-downs rather than a real <select/>
    control.
    """

    def __init__(self, select_element):
        # The select will be hidden, the bootstrap-select will be its sibling.
        self.element = select_element.find_element(
            By.XPATH, 'following-sibling::div[contains(@class, "bootstrap-select")]'
        )

    def select_by_visible_text(self, text):
        self.element.find_element(By.TAG_NAME, "button").click()
        self.element.find_element(By.LINK_TEXT, text).click()

    @property
    def options(self):
        # Need to open the menu in order to grab the options -- I think this is
        # due to Webdriver hiding "invisible" elements from us
        self.element.find_element(By.TAG_NAME, "button").click()
        options = [
            span.text
            for span in self.element.find_elements(
                By.XPATH, './/ul[contains(@class, "dropdown-menu")]/li//span[@class="text"]'
            )
        ]
        self.element.find_element(By.TAG_NAME, "button").click()  # close it again
        return options

    @property
    def selected_option_text(self):
        return self.element.find_element(By.TAG_NAME, "button").text.strip()
