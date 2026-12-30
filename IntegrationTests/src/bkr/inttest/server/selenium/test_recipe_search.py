# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    check_recipe_search_results,
    login,
    search_systems_grid,
)
from bkr.server.database import session


class SearchRecipes(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.running_job = data_setup.create_job()
            self.queued_job = data_setup.create_job()
            self.completed_job = data_setup.create_completed_job()
            data_setup.mark_job_queued(self.queued_job)
            data_setup.mark_job_running(self.running_job)
            self.running_recipe = self.running_job.recipesets[0].recipes[0]
            self.queued_recipe = self.queued_job.recipesets[0].recipes[0]
            self.completed_recipe = self.completed_job.recipesets[0].recipes[0]
        self.browser = self.get_browser()

    def test_quick_search(self):
        b = self.browser
        b.get(get_server_base() + "recipes/")
        # Test Queued and only Queued recipe is shown
        b.find_element(By.XPATH, "//button[text()='Queued']").click()
        check_recipe_search_results(
            b, present=[self.queued_recipe], absent=[self.running_recipe, self.completed_recipe]
        )

        # Test Running and only Running recipe is shown
        b.find_element(By.XPATH, "//button[text()='Running']").click()
        check_recipe_search_results(
            b, present=[self.running_recipe], absent=[self.queued_recipe, self.completed_recipe]
        )

        # Test Completed and only Completed recipe is shown
        b.find_element(By.XPATH, "//button[text()='Completed']").click()
        check_recipe_search_results(
            b, present=[self.completed_recipe], absent=[self.running_recipe, self.queued_recipe]
        )

    def test_number_finds_the_recipe_with_that_id(self):
        b = self.browser
        b.get(get_server_base() + "recipes/")
        search_systems_grid(b, str(self.queued_recipe.id))
        check_recipe_search_results(
            b, present=[self.queued_recipe], absent=[self.running_recipe, self.completed_recipe]
        )

    def check_redirect(self, path, query):
        b = self.browser
        b.get(get_server_base() + path)
        field = b.find_element(By.CSS_SELECTOR, ".grid-filter input[type=search]")
        self.assertEqual(field.get_attribute("value"), query)
        check_recipe_search_results(
            b, present=[self.queued_recipe], absent=[self.running_recipe, self.completed_recipe]
        )

    def test_old_search_links(self):
        recipe_id = self.queued_recipe.id
        self.check_redirect("recipes/?simplesearch=%s" % recipe_id, "id:%s" % recipe_id)
        self.check_redirect("recipes/?recipesearch.quick_search=Status-is-Queued", "status:Queued")
        self.check_redirect(
            "recipes/?recipesearch-0.table=Status"
            "&recipesearch-0.operation=is&recipesearch-0.value=Queued"
            "&recipesearch-1.table=Id&recipesearch-1.operation=is"
            "&recipesearch-1.value=%s" % recipe_id,
            "status:Queued id:%s" % recipe_id,
        )

    def test_shows_message_for_invalid_recipe_once(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        b = self.browser
        login(b, user=user.user_name, password="password")
        b.get(get_server_base() + "recipes/0")
        b.find_element(
            By.XPATH, '//div[contains(@class, "flash") and contains(., "Invalid recipe id 0")]'
        )
        b.refresh()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "flash")])]')


class RecipeGridTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def cell(self, recipe, column):
        return self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr[td[1]/a/text()="%s"]/td[%d]' % (recipe.t_id, column),
        )

    def go_to_recipe(self, recipe):
        self.browser.get(get_server_base() + "recipes/?q=id:%s" % recipe.id)

    def test_columns(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            recipe = data_setup.create_recipe(whiteboard="some <b>whiteboard</b>")
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_complete(recipe, system=system)
            job._mark_clean()
            recipe.ttasks, recipe.ntasks, recipe.ptasks = 3, 0, 1
            recipe.wtasks, recipe.ftasks, recipe.ktasks = 0, 1, 0
        base = get_server_base()
        self.go_to_recipe(recipe)
        headers = self.browser.find_elements(By.XPATH, '//div[@id="grid"]/table/thead//th')
        self.assertEqual(
            [th.text for th in headers],
            [
                "ID",
                "Whiteboard",
                "Arch",
                "System",
                "Distro Tree",
                "Progress",
                "Status",
                "Result",
                "Action",
            ],
        )
        self.assertEqual(self.cell(recipe, 2).text, "some <b>whiteboard</b>")
        self.assertEqual(self.cell(recipe, 3).text, recipe.arch.arch)
        for column, text, path in [
            (1, recipe.t_id, "recipes/%s" % recipe.id),
            (4, system.fqdn, "view/%s" % system.fqdn),
            (5, str(recipe.distro_tree), "distrotrees/%s" % recipe.distro_tree.id),
            (9, "Clone RecipeSet", "jobs/clone?recipeset_id=%s" % recipe.recipeset.id),
        ]:
            link = self.cell(recipe, column).find_element(By.TAG_NAME, "a")
            self.assertEqual(link.text, text)
            self.assertEqual(link.get_attribute("href"), base + path)
        progress = self.cell(recipe, 6)
        self.assertEqual(progress.text, "66%")
        for bar in ["success", "danger"]:
            style = progress.find_element(By.CLASS_NAME, "bar-" + bar).get_attribute("style")
            self.assertIn("33.333%", style)
        self.cell(recipe, 7).find_element(By.CLASS_NAME, "statusCompleted")
        self.cell(recipe, 8).find_element(By.CLASS_NAME, "resultPass")

    def test_dirty_job(self):
        with session.begin():
            recipe = data_setup.create_job().recipesets[0].recipes[0]
            recipe.recipeset.job._mark_dirty()
        self.go_to_recipe(recipe)
        self.assertEqual(self.cell(recipe, 7).text, "Updating\u2026")

    def test_openstack_instance(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe, virt=True)
        self.go_to_recipe(recipe)
        self.assertIn(
            "(OpenStack instance %s)" % recipe.resource.instance_id, self.cell(recipe, 4).text
        )

    def test_shows_50_recipes_per_page(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            data_setup.create_job_for_recipes(
                [data_setup.create_recipe() for _ in range(51)], owner=user
            )
        b = self.browser
        login(b, user=user.user_name, password="password")
        b.get(get_server_base() + "recipes/mine")
        rows = '//div[@id="grid"]/table/tbody[count(tr)=%d]'
        b.find_element(By.XPATH, rows % 50)
        b.find_element(By.XPATH, '//div[contains(@class, "pagination")]//a[text()="2"]').click()
        b.find_element(By.XPATH, rows % 1)

    def test_my_recipes_asks_for_login(self):
        b = self.browser
        b.get(get_server_base() + "recipes/mine")
        b.find_element(By.XPATH, '//h1[text()="Login"]')
